"""Export the generated files (plus an HTML report) into a timestamped folder."""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from schemas import CostReport, ProjectProfile

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"


def render_html(report: CostReport, profile: ProjectProfile | None = None) -> str:
    env = Environment(
        loader=FileSystemLoader(TEMPLATE_DIR),
        autoescape=select_autoescape(["html"]),
    )
    env.filters["inr"] = lambda value: f"₹{value:,.0f}"
    template = env.get_template("report.html")
    max_cost = max(report.analysis.service_costs.values(), default=0) or 1
    return template.render(
        report=report,
        profile=profile,
        max_cost=max_cost,
        generated_at=datetime.now().strftime("%d %b %Y, %H:%M"),
    )


def export_report(source_files: list[Path], report: CostReport, profile: ProjectProfile | None,
                  exports_dir: Path) -> Path:
    """Copy the pipeline files and write report.html into exports/report_<timestamp>/."""
    target = exports_dir / f"report_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    target.mkdir(parents=True, exist_ok=True)
    for path in source_files:
        if path.exists():
            shutil.copy2(path, target / path.name)
    (target / "report.html").write_text(render_html(report, profile), encoding="utf-8")
    return target
