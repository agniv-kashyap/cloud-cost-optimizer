"""Pydantic models for every JSON file the tool reads or writes.

The same models are used to:
  * validate every LLM response (structure, types, ranges, business rules), and
  * export real JSON Schema files (see ``write_json_schemas``).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field, ValidationInfo, field_validator, model_validator

Level = Literal["low", "medium", "high"]

Category = Literal["compute", "database", "storage", "networking", "monitoring", "other"]
REQUIRED_CATEGORIES = {"compute", "database", "storage", "networking", "monitoring"}

RecommendationType = Literal[
    "open_source",
    "free_tier",
    "alternative_provider",
    "right_sizing",
    "reserved_instances",
    "spot_instances",
    "storage_tiering",
    "autoscaling",
    "serverless",
    "caching",
    "optimization",
]


def _normalise_token(value):
    """'Right-Sizing' / 'right sizing' -> 'right_sizing'. Leaves non-strings alone."""
    if isinstance(value, str):
        return value.strip().lower().replace("-", "_").replace(" ", "_")
    return value


# --------------------------------------------------------------------------- #
# 1. Project profile                                                          #
# --------------------------------------------------------------------------- #
class ProjectProfile(BaseModel):
    name: str = Field(min_length=1, description="Short descriptive project name")
    budget_inr_per_month: Optional[float] = Field(
        default=None, ge=0, description="Monthly budget in INR, or null if not stated"
    )
    description: str = Field(min_length=1, description="1-2 sentence project summary")
    tech_stack: dict[str, str] = Field(
        description="Component role -> technology, e.g. {'backend': 'nodejs'}"
    )
    non_functional_requirements: list[str] = Field(default_factory=list)

    @field_validator("tech_stack", mode="before")
    @classmethod
    def _flatten_tech_stack(cls, value):
        # Small models sometimes return lists, e.g. {"database": ["postgres", "redis"]}.
        if isinstance(value, dict):
            return {
                str(k): ", ".join(map(str, v)) if isinstance(v, list) else str(v)
                for k, v in value.items()
                if v not in (None, "", [])
            }
        return value


# --------------------------------------------------------------------------- #
# 2. Synthetic billing                                                        #
# --------------------------------------------------------------------------- #
class BillingRecord(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="YYYY-MM")
    service: str = Field(min_length=1)
    category: Category
    resource_id: str = Field(min_length=1)
    region: str = Field(min_length=1)
    usage_type: str = Field(min_length=1)
    usage_quantity: float = Field(ge=0)
    unit: str = Field(min_length=1)
    cost_inr: float = Field(ge=0)
    desc: str = Field(min_length=1)

    @field_validator("category", mode="before")
    @classmethod
    def _normalise_category(cls, value):
        return _normalise_token(value)


class BillingData(BaseModel):
    """Wrapper used for validation. Saved to disk as a plain list of records."""

    records: list[BillingRecord] = Field(min_length=12, max_length=20)

    @model_validator(mode="after")
    def _check_distribution(self, info: ValidationInfo):
        categories = {r.category for r in self.records}
        missing = REQUIRED_CATEGORIES - categories
        if missing:
            raise ValueError(
                "billing must include at least one record for each category "
                f"{sorted(REQUIRED_CATEGORIES)}; missing: {sorted(missing)}"
            )

        months = {r.month for r in self.records}
        expected = (info.context or {}).get("month")
        if expected and months != {expected}:
            raise ValueError(f"every record must have month '{expected}', got {sorted(months)}")
        if len(months) != 1:
            raise ValueError(f"all records must be for a single month, got {sorted(months)}")
        return self


# --------------------------------------------------------------------------- #
# 3. Recommendations + final report                                           #
# --------------------------------------------------------------------------- #
class Recommendation(BaseModel):
    title: str = Field(min_length=1)
    service: str = Field(min_length=1, description="Must match a service in the billing data")
    current_cost: float = Field(ge=0)
    potential_savings: float = Field(ge=0)
    recommendation_type: RecommendationType
    description: str = Field(min_length=1)
    implementation_effort: Level
    risk_level: Level
    steps: list[str] = Field(min_length=2)
    cloud_providers: list[str] = Field(min_length=1)

    @field_validator("recommendation_type", "implementation_effort", "risk_level", mode="before")
    @classmethod
    def _normalise_enums(cls, value):
        return _normalise_token(value)


class RecommendationList(BaseModel):
    """What the LLM returns for step 3."""

    recommendations: list[Recommendation] = Field(min_length=6, max_length=10)

    @model_validator(mode="after")
    def _check_against_billing(self, info: ValidationInfo):
        service_costs: dict[str, float] | None = (info.context or {}).get("service_costs")
        if not service_costs:
            for rec in self.recommendations:
                if rec.potential_savings > rec.current_cost:
                    raise ValueError(f"'{rec.title}': potential_savings exceeds current_cost")
            return self

        lookup = {name.lower(): name for name in service_costs}
        for rec in self.recommendations:
            canonical = lookup.get(rec.service.strip().lower())
            if canonical is None:
                raise ValueError(
                    f"'{rec.title}': service '{rec.service}' is not in the billing data. "
                    f"Use exactly one of: {list(service_costs)}"
                )
            actual = service_costs[canonical]
            if rec.potential_savings > actual:
                raise ValueError(
                    f"'{rec.title}': potential_savings {rec.potential_savings} is more than "
                    f"the current monthly cost of {canonical} ({actual})"
                )
            # Trust the billing data, not the LLM, for the current cost.
            rec.service = canonical
            rec.current_cost = actual
        return self


class Analysis(BaseModel):
    total_monthly_cost: float
    budget: float
    budget_variance: float
    service_costs: dict[str, float]
    high_cost_services: dict[str, float]
    is_over_budget: bool


class Summary(BaseModel):
    total_potential_savings: float
    savings_percentage: float
    recommendations_count: int
    high_impact_recommendations: int


class CostReport(BaseModel):
    project_name: str
    analysis: Analysis
    recommendations: list[Recommendation]
    summary: Summary


# --------------------------------------------------------------------------- #
# JSON Schema export                                                          #
# --------------------------------------------------------------------------- #
SCHEMA_MODELS = {
    "project_profile.schema.json": ProjectProfile,
    "mock_billing.schema.json": BillingData,
    "recommendations.schema.json": RecommendationList,
    "cost_optimization_report.schema.json": CostReport,
}


def write_json_schemas(directory: Path) -> None:
    """Write one JSON Schema file per model into ``directory``."""
    directory.mkdir(parents=True, exist_ok=True)
    for filename, model in SCHEMA_MODELS.items():
        (directory / filename).write_text(
            json.dumps(model.model_json_schema(), indent=2), encoding="utf-8"
        )


if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "schemas"
    write_json_schemas(out)
    print(f"JSON schemas written to {out}")
