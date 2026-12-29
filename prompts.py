"""Prompt templates for the three LLM steps.

Every function returns a ``(system_prompt, user_prompt)`` tuple.
Prompts are explicit about the JSON shape because small models (8B) need it.
"""

from __future__ import annotations

import json

SYSTEM_JSON_ONLY = (
    "You are a precise cloud cost assistant. You ALWAYS respond with exactly one valid "
    "JSON object and nothing else: no markdown, no code fences, no comments, no "
    "explanations before or after the JSON."
)


def profile_prompt(description: str) -> tuple[str, str]:
    example = {
        "name": "Ecommerce Market Analysis Tool",
        "budget_inr_per_month": 3000,
        "description": "A market analysis tool for e-commerce that tracks the "
        "highest-selling products each month.",
        "tech_stack": {
            "frontend": "react",
            "backend": "nodejs",
            "database": "mongodb",
            "proxy": "nginx",
            "hosting": "aws",
        },
        "non_functional_requirements": [],
    }
    user = f"""Extract a structured project profile from the project description below.

Return a JSON object with exactly these keys:
- "name": short descriptive project name (string).
- "budget_inr_per_month": the monthly budget in Indian Rupees as a plain number (no currency
  symbols, no commas). If the budget is given in another currency, convert it to INR.
  If no budget is mentioned at all, use null.
- "description": a 1-2 sentence summary of the project.
- "tech_stack": an object mapping each component role (for example "frontend", "backend",
  "database", "storage", "cache", "proxy", "hosting", "monitoring", "analytics") to the
  technology named in the description. Values must be strings. Only include components
  that the description mentions.
- "non_functional_requirements": a list of strings such as "Scalability",
  "High availability", "Cost efficiency". Use an empty list if none are mentioned.

Example of the expected format (for a different project):
{json.dumps(example, indent=2)}

Project description:
\"\"\"
{description.strip()}
\"\"\"

Respond with ONLY the JSON object."""
    return SYSTEM_JSON_ONLY, user


def billing_prompt(profile: dict, month: str) -> tuple[str, str]:
    budget = profile.get("budget_inr_per_month")
    example_record = {
        "month": month,
        "service": "EC2",
        "category": "compute",
        "resource_id": "i-app-web-01",
        "region": "ap-south-1",
        "usage_type": "Linux/UNIX (on-demand) t3.medium",
        "usage_quantity": 720,
        "unit": "hours",
        "cost_inr": 2700,
        "desc": "Application web server",
    }
    user = f"""Generate realistic synthetic monthly cloud billing records for this project.

Project profile:
{json.dumps(profile, indent=2)}

Rules:
1. Return between 12 and 20 records. Every record must have "month": "{month}".
2. Each record must have exactly these keys: "month", "service", "category", "resource_id",
   "region", "usage_type", "usage_quantity" (number), "unit", "cost_inr" (number), "desc".
3. "category" must be one of: "compute", "database", "storage", "networking",
   "monitoring", "other". Include AT LEAST ONE record for each of compute, database,
   storage, networking and monitoring.
4. Service names:
   - If the tech stack names a cloud provider, use that provider's real service names
     and an Indian region. AWS: EC2, RDS, DocumentDB, S3, CloudFront, Elastic Load
     Balancing, Route 53, CloudWatch, region "ap-south-1". Azure: Virtual Machines,
     Azure Database for PostgreSQL, Cosmos DB, Blob Storage, Azure CDN, Azure Monitor,
     region "centralindia". GCP: Compute Engine, Cloud SQL, Cloud Storage, Cloud CDN,
     Cloud Load Balancing, Cloud Monitoring, region "asia-south1".
   - If no provider is named, use generic names such as "Compute", "Managed Database",
     "Object Storage", "Load Balancer", "Data Transfer", "Monitoring", with region
     "india-central".
5. The resources must match the tech stack (for example MongoDB -> a managed document
   database, PostgreSQL -> a managed relational database, images -> object storage).
6. Budget-aware: the monthly budget is {budget} INR. The SUM of all "cost_inr" values must
   be realistic for this project and land roughly between 70% and 130% of the budget.
7. "usage_quantity" and "unit" must be realistic (hours, GB-month, GB, million requests,
   etc.) and consistent with "cost_inr".

Return a JSON object of this form:
{{"records": [ {json.dumps(example_record)}, ... ]}}

Respond with ONLY the JSON object."""
    return SYSTEM_JSON_ONLY, user


def recommendations_prompt(profile: dict, analysis: dict, records: list[dict]) -> tuple[str, str]:
    services = list(analysis["service_costs"])
    example = {
        "title": "Replace CloudWatch with self-hosted Prometheus and Grafana",
        "service": "CloudWatch",
        "current_cost": 1200,
        "potential_savings": 800,
        "recommendation_type": "open_source",
        "description": "Run Prometheus and Grafana on an existing instance instead of "
        "paying for CloudWatch custom metrics and dashboards.",
        "implementation_effort": "medium",
        "risk_level": "low",
        "steps": [
            "Install Prometheus and Grafana on the existing app server",
            "Add exporters for the application and database",
            "Recreate key dashboards and alerts, then reduce CloudWatch metrics",
        ],
        "cloud_providers": ["Open Source", "AWS", "Azure", "GCP"],
    }
    user = f"""You are reviewing the monthly cloud bill of this project and must recommend
how to reduce cost.

Project profile:
{json.dumps(profile, indent=2)}

Cost analysis (already calculated, all values in INR per month):
{json.dumps(analysis, indent=2)}

Billing records:
{json.dumps(records)}

Rules:
1. Return between 6 and 10 recommendations.
2. "service" must be EXACTLY one of these billing services: {json.dumps(services)}.
3. "current_cost" must be that service's monthly cost from "service_costs".
4. "potential_savings" must be a realistic number that is LESS THAN OR EQUAL TO the
   current cost of that service.
5. Make the recommendations multi-cloud and varied. Include at least:
   - one open-source or self-hosted alternative to a paid managed service,
   - one free-tier option,
   - one alternative cloud provider option,
   and cover AWS, Azure and GCP across the "cloud_providers" lists.
6. "recommendation_type" must be one of: "open_source", "free_tier",
   "alternative_provider", "right_sizing", "reserved_instances", "spot_instances",
   "storage_tiering", "autoscaling", "serverless", "caching", "optimization".
7. "implementation_effort" and "risk_level" must each be "low", "medium" or "high".
8. "steps" must contain 3 short, concrete actions. Name real products where relevant.
9. If the project is over budget, prioritise recommendations that bring it under budget.

Return a JSON object of this form:
{{"recommendations": [ {json.dumps(example)}, ... ]}}

Respond with ONLY the JSON object."""
    return SYSTEM_JSON_ONLY, user


def retry_prompt(error: str) -> str:
    return (
        "Your previous response was rejected because it was not valid for the required "
        f"format:\n{error}\n\n"
        "Respond again with ONLY the corrected JSON object. Follow every rule from the "
        "original request exactly. Do not include any text, markdown or code fences."
    )
