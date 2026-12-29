"""The three pipeline steps plus file helpers.

    project_description.txt --LLM--> project_profile.json
    project_profile.json    --LLM--> mock_billing.json
    profile + billing --Python math + LLM--> cost_optimization_report.json

All arithmetic (totals, variance, per-service costs, summary) is done in Python so
the numbers in the report always add up. The LLM only writes the recommendations.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

import prompts
from llm_client import ChatLLM, generate_validated
from schemas import (
    Analysis,
    BillingData,
    BillingRecord,
    CostReport,
    ProjectProfile,
    Recommendation,
    RecommendationList,
    Summary,
)

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
DESCRIPTION_FILE = OUTPUT_DIR / "project_description.txt"
PROFILE_FILE = OUTPUT_DIR / "project_profile.json"
BILLING_FILE = OUTPUT_DIR / "mock_billing.json"
REPORT_FILE = OUTPUT_DIR / "cost_optimization_report.json"

HIGH_COST_SHARE = 0.25  # a service is "high cost" if it is >= 25% of the total bill
HIGH_IMPACT_SHARE = 0.20  # a recommendation is "high impact" if it saves >= 20% of the bill


# --------------------------------------------------------------------------- #
# File helpers                                                                #
# --------------------------------------------------------------------------- #
def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def save_description(text: str, path: Path = DESCRIPTION_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.strip() + "\n", encoding="utf-8")


def billing_month(today: date | None = None) -> str:
    """The most recent full calendar month, as YYYY-MM."""
    today = today or date.today()
    year, month = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
    return f"{year:04d}-{month:02d}"


# --------------------------------------------------------------------------- #
# Step 1: profile extraction (LLM only)                                       #
# --------------------------------------------------------------------------- #
def extract_profile(llm: ChatLLM, description: str) -> ProjectProfile:
    system, user = prompts.profile_prompt(description)
    return generate_validated(
        llm, system, user, ProjectProfile.model_validate, step_name="Profile extraction"
    )


# --------------------------------------------------------------------------- #
# Step 2: synthetic billing (LLM)                                             #
# --------------------------------------------------------------------------- #
def generate_billing(llm: ChatLLM, profile: ProjectProfile, month: str) -> list[BillingRecord]:
    system, user = prompts.billing_prompt(profile.model_dump(), month)

    def validate(data: Any) -> list[BillingRecord]:
        if isinstance(data, list):  # accept a bare list as well as {"records": [...]}
            data = {"records": data}
        return BillingData.model_validate(data, context={"month": month}).records

    return generate_validated(llm, system, user, validate, step_name="Billing generation")


# --------------------------------------------------------------------------- #
# Step 3: analysis (Python) + recommendations (LLM)                           #
# --------------------------------------------------------------------------- #
def compute_analysis(profile: ProjectProfile, records: list[BillingRecord]) -> Analysis:
    per_service: dict[str, float] = defaultdict(float)
    for record in records:
        per_service[record.service] += record.cost_inr

    service_costs = {
        name: round(cost, 2)
        for name, cost in sorted(per_service.items(), key=lambda kv: kv[1], reverse=True)
    }
    total = round(sum(service_costs.values()), 2)
    budget = float(profile.budget_inr_per_month or 0)
    variance = round(total - budget, 2)
    high_cost = {
        name: cost for name, cost in service_costs.items() if total and cost >= HIGH_COST_SHARE * total
    }
    return Analysis(
        total_monthly_cost=total,
        budget=budget,
        budget_variance=variance,
        service_costs=service_costs,
        high_cost_services=high_cost,
        is_over_budget=variance > 0,
    )


def compute_summary(analysis: Analysis, recommendations: list[Recommendation]) -> Summary:
    """Several recommendations can target the same service (e.g. right-size EC2 *or* move
    EC2 to another provider). Those are alternatives, so their savings are not added
    together: for each service only the largest saving counts toward the total."""
    best_per_service: dict[str, float] = {}
    for rec in recommendations:
        best_per_service[rec.service] = max(best_per_service.get(rec.service, 0), rec.potential_savings)

    total_savings = round(sum(best_per_service.values()), 2)
    total_cost = analysis.total_monthly_cost
    percentage = round(total_savings / total_cost * 100, 2) if total_cost else 0.0
    high_impact = sum(
        1 for rec in recommendations if total_cost and rec.potential_savings >= HIGH_IMPACT_SHARE * total_cost
    )
    return Summary(
        total_potential_savings=total_savings,
        savings_percentage=percentage,
        recommendations_count=len(recommendations),
        high_impact_recommendations=high_impact,
    )


def analyze_costs(llm: ChatLLM, profile: ProjectProfile, records: list[BillingRecord]) -> CostReport:
    analysis = compute_analysis(profile, records)
    system, user = prompts.recommendations_prompt(
        profile.model_dump(),
        analysis.model_dump(),
        [r.model_dump() for r in records],
    )

    def validate(data: Any) -> list[Recommendation]:
        result = RecommendationList.model_validate(
            data, context={"service_costs": analysis.service_costs}
        )
        return result.recommendations

    recommendations = generate_validated(
        llm, system, user, validate, step_name="Recommendation generation"
    )
    return CostReport(
        project_name=profile.name,
        analysis=analysis,
        recommendations=recommendations,
        summary=compute_summary(analysis, recommendations),
    )
