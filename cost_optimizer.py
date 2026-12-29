"""AI-Powered Cloud Cost Optimizer - menu-driven CLI.

Run:  python cost_optimizer.py
"""

from __future__ import annotations

import sys
import textwrap

from pydantic import ValidationError

import pipeline
from exporter import export_report
from llm_client import GeminiLLM, LLMError
from schemas import CostReport, ProjectProfile

EXPORTS_DIR = pipeline.BASE_DIR / "exports"
LAST_RAW_RESPONSE = pipeline.OUTPUT_DIR / "last_llm_response.txt"

MENU = """
==============================================
        AI-Powered Cloud Cost Optimizer
==============================================
 1. Enter a new project description
 2. Run Complete Cost Analysis
 3. View Recommendations
 4. Export Report
 5. Exit
----------------------------------------------"""


# --------------------------------------------------------------------------- #
# Small console helpers                                                       #
# --------------------------------------------------------------------------- #
def inr(value: float) -> str:
    return f"INR {value:,.0f}"


def wrap(text: str, indent: str = "     ") -> str:
    return textwrap.fill(text, width=78, initial_indent=indent, subsequent_indent=indent)


def ask_budget() -> float:
    print("\nNo monthly budget was found in the description.")
    while True:
        raw = input("Enter the monthly budget in INR (e.g. 50000): ").strip().replace(",", "")
        try:
            value = float(raw)
            if value > 0:
                return value
        except ValueError:
            pass
        print("Please enter a positive number.")


def load_report() -> tuple[CostReport, ProjectProfile | None] | None:
    if not pipeline.REPORT_FILE.exists():
        print("\nNo report found yet. Run option 2 (Run Complete Cost Analysis) first.")
        return None
    try:
        report = CostReport.model_validate(pipeline.load_json(pipeline.REPORT_FILE))
        profile = (
            ProjectProfile.model_validate(pipeline.load_json(pipeline.PROFILE_FILE))
            if pipeline.PROFILE_FILE.exists()
            else None
        )
    except (ValueError, ValidationError) as exc:
        print(f"\nThe saved report could not be read ({exc}). Run option 2 again.")
        return None
    return report, profile


# --------------------------------------------------------------------------- #
# Menu actions                                                                #
# --------------------------------------------------------------------------- #
def enter_description() -> None:
    print("\nDescribe your project in plain English: what it does, expected users,")
    print("tech stack, cloud provider and monthly budget in INR.")
    print("Type END on a new line when you are done.\n")
    lines: list[str] = []
    while True:
        line = input()
        if line.strip().upper() == "END":
            break
        lines.append(line)

    text = "\n".join(lines).strip()
    if not text:
        print("Description was empty. Nothing saved.")
        return
    pipeline.save_description(text)
    print(f"\nSaved to {pipeline.DESCRIPTION_FILE.relative_to(pipeline.BASE_DIR)}")
    print("Choose option 2 to run the cost analysis.")


def run_analysis() -> None:
    if not pipeline.DESCRIPTION_FILE.exists():
        print("\nNo project description yet. Choose option 1 first.")
        return
    description = pipeline.DESCRIPTION_FILE.read_text(encoding="utf-8")

    try:
        llm = GeminiLLM()
        print(f"\nUsing model: {llm.model}")

        print("[1/3] Extracting project profile...")
        profile = pipeline.extract_profile(llm, description)
        if not profile.budget_inr_per_month:
            profile.budget_inr_per_month = ask_budget()
        pipeline.save_json(pipeline.PROFILE_FILE, profile.model_dump())
        print(f"      {profile.name} | budget {inr(profile.budget_inr_per_month)}/month")

        month = pipeline.billing_month()
        print(f"[2/3] Generating synthetic billing for {month}...")
        records = pipeline.generate_billing(llm, profile, month)
        pipeline.save_json(pipeline.BILLING_FILE, [r.model_dump() for r in records])
        print(f"      {len(records)} billing records generated")

        print("[3/3] Analysing costs and generating recommendations...")
        report = pipeline.analyze_costs(llm, profile, records)
        pipeline.save_json(pipeline.REPORT_FILE, report.model_dump())
    except LLMError as exc:
        print(f"\nERROR: {exc}")
        if exc.raw_response:
            pipeline.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            LAST_RAW_RESPONSE.write_text(exc.raw_response, encoding="utf-8")
            print(f"The last raw LLM response was saved to "
                  f"{LAST_RAW_RESPONSE.relative_to(pipeline.BASE_DIR)} for debugging.")
        return

    print("\nDone. Files saved in the output/ folder:")
    for path in (pipeline.DESCRIPTION_FILE, pipeline.PROFILE_FILE,
                 pipeline.BILLING_FILE, pipeline.REPORT_FILE):
        print(f"  - {path.name}")
    print_summary(report)


def print_summary(report: CostReport) -> None:
    a, s = report.analysis, report.summary
    status = "OVER budget" if a.is_over_budget else "within budget"
    print(f"\n--- Cost summary: {report.project_name} ---")
    print(f"Total monthly cost : {inr(a.total_monthly_cost)}")
    print(f"Monthly budget     : {inr(a.budget)}")
    print(f"Budget variance    : {'+' if a.budget_variance > 0 else ''}{inr(a.budget_variance)} ({status})")
    print("Cost by service    :")
    for service, cost in a.service_costs.items():
        flag = "  <- high cost" if service in a.high_cost_services else ""
        print(f"   {service:<32} {inr(cost):>14}{flag}")
    print(f"Potential savings  : {inr(s.total_potential_savings)} ({s.savings_percentage:.1f}%)")
    print(f"Recommendations    : {s.recommendations_count} "
          f"({s.high_impact_recommendations} high impact)")


def view_recommendations() -> None:
    loaded = load_report()
    if not loaded:
        return
    report, _ = loaded
    print_summary(report)
    print("\n--- Recommendations ---")
    for i, rec in enumerate(report.recommendations, start=1):
        print(f"\n{i}. {rec.title}")
        print(f"   Service: {rec.service} | Type: {rec.recommendation_type} | "
              f"Effort: {rec.implementation_effort} | Risk: {rec.risk_level}")
        print(f"   Current: {inr(rec.current_cost)} -> Savings: {inr(rec.potential_savings)}/month")
        print(f"   Providers: {', '.join(rec.cloud_providers)}")
        print(wrap(rec.description, indent="   "))
        for n, step in enumerate(rec.steps, start=1):
            print(wrap(f"{n}) {step}", indent="     "))


def export() -> None:
    loaded = load_report()
    if not loaded:
        return
    report, profile = loaded
    files = [pipeline.DESCRIPTION_FILE, pipeline.PROFILE_FILE,
             pipeline.BILLING_FILE, pipeline.REPORT_FILE]
    target = export_report(files, report, profile, EXPORTS_DIR)
    print(f"\nReport exported to: {target}")
    for path in sorted(target.iterdir()):
        print(f"  - {path.name}")
    print("Open report.html in a browser to view the formatted report.")


# --------------------------------------------------------------------------- #
# Main loop                                                                   #
# --------------------------------------------------------------------------- #
ACTIONS = {
    "1": enter_description,
    "2": run_analysis,
    "3": view_recommendations,
    "4": export,
}


def main() -> None:
    # Avoid UnicodeEncodeError on older Windows consoles.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    while True:
        print(MENU)
        choice = input("Select an option [1-5]: ").strip()
        if choice == "5":
            print("Goodbye!")
            return
        action = ACTIONS.get(choice)
        if action is None:
            print("Invalid option. Please enter a number from 1 to 5.")
            continue
        action()
        input("\nPress Enter to return to the menu...")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nExiting.")
