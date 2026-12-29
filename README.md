# AI-Powered Cloud Cost Optimizer (LLM-Driven)

A menu-driven Python CLI that uses an LLM to turn a plain-English project description into:

1. a structured **project profile** (`project_profile.json`),
2. realistic, budget-aware **synthetic cloud billing** (`mock_billing.json`, 12–20 records),
3. a **cost analysis** against the budget, and
4. **6–10 multi-cloud cost optimization recommendations** (`cost_optimization_report.json`),

using the Google Gemini API. Billing and savings are synthetic estimates: the tool does
not read a real cloud account, verify provider prices, or apply infrastructure changes.

**Author:** Agniv Kashyap

---

## Features

| Requirement | How it is done |
|---|---|
| Profile extraction | LLM call only (no rules). Output validated with Pydantic. |
| Synthetic billing | LLM call. Requests 12–20 records for one month, covering compute, database, storage, networking and monitoring. The prompt asks for a total roughly within 70–130% of the budget; this budget range is not independently checked by code. Uses AWS, Azure or GCP service names when a provider is identified, or generic names otherwise. |
| Cost analysis | Computed in Python (total, cost by service, budget variance, high-cost services, over-budget flag), so the numbers always add up. |
| Recommendations | LLM call. Requests 6–10 recommendations with savings, effort, risk, steps and multi-cloud / open-source / free-tier alternatives. Validation checks the count, service names and savings limits, but does not guarantee that every provider or recommendation type appears in every response. |
| CLI | Menu: enter description, run full analysis, view recommendations, export report. Plain `input()`/`print()`, works on Windows. |
| **Bonus:** retry | If a response is not valid JSON or fails validation, a concise validation error is sent back to the LLM with stricter instructions and one retry is made. If that fails too, the CLI stops with a clear error and saves the raw response for debugging. |
| **Bonus:** validation and JSON Schema | Pydantic models in `schemas.py` validate LLM responses and export JSON Schema files to `schemas/`. Runtime validation uses Pydantic; it does not separately validate responses against the exported schema files. |
| **Bonus:** Azure/GCP billing | Billing uses Azure or GCP service names and regions when the description says so. |
| **Bonus:** HTML report | "Export Report" writes a formatted `report.html` next to the JSON files. |

## Project structure

```
cloud-cost-optimizer/
├── cost_optimizer.py     # CLI entry point (menu + orchestration)
├── pipeline.py           # the 3 pipeline steps + cost analysis math
├── llm_client.py         # Gemini client, JSON extraction, validate-and-retry
├── prompts.py            # prompt templates for the 3 LLM steps
├── schemas.py            # Pydantic models (validation + JSON Schema export)
├── exporter.py           # export folder + HTML report
├── templates/report.html # HTML report template
├── exports/              # checked-in, timestamped exported reports
│   └── report_<timestamp>/
│       ├── cost_optimization_report.json
│       ├── mock_billing.json
│       ├── project_description.txt
│       ├── project_profile.json
│       └── report.html
├── schemas/              # generated JSON Schema files
├── samples/              # sample input, profile, billing and report
├── .env.example          # Gemini configuration template
└── requirements.txt
```

The generated working files are written to `output/` (ignored by Git). Exported
reports are saved in timestamped folders under `exports/` and are checked in;
`samples/` contains checked-in example artifacts.

## Setup

### 1. Prerequisites
- Python 3.10 or newer (`python --version`)
- A Google Gemini API key

### 2. Get a Gemini API key
Create an API key in [Google AI Studio](https://aistudio.google.com/apikey) and add it as `GEMINI_API_KEY` in `.env`.

The default model is `gemini-3.5-flash-lite`. You can change it with `GEMINI_MODEL` if another Gemini model is enabled for your account. Gemini API quotas and pricing depend on the model and account tier; check the current [pricing and terms](https://ai.google.dev/gemini-api/docs/pricing) before use. On the free tier, Google may use submitted prompts and responses to improve its products, so do not send sensitive project or billing data unless the applicable terms meet your requirements.

### 3. Install

**Windows (Command Prompt / PowerShell)**
```bat
cd cloud-cost-optimizer
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

**macOS / Linux**
```bash
cd cloud-cost-optimizer
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Open `.env` and replace `your_gemini_api_key` with your API key.

## Running

```bash
python cost_optimizer.py
```

```
==============================================
        AI-Powered Cloud Cost Optimizer
==============================================
 1. Enter a new project description
 2. Run Complete Cost Analysis
 3. View Recommendations
 4. Export Report
 5. Exit
```

1. **Option 1:** type or paste the project description, then type `END` on a new line. It is saved to `output/project_description.txt`.
2. **Option 2:** runs the three LLM-backed steps and the Python cost calculations. Duration depends on the model, network and any retry. If the description has no budget, you are asked for one. Files are written to `output/`.
3. **Option 3:** shows the cost summary and every recommendation.
4. **Option 4:** copies all four files plus `report.html` into `exports/report_<timestamp>/`.

### Example input
```
We are building a food delivery app for 10,000 users per month.
Budget: ₹50,000 per month.
Tech stack: Node.js backend, PostgreSQL database, object storage for images,
monitoring, and basic analytics. Hosted on AWS.
Non-functional requirements: scalability, cost efficiency, uptime monitoring.
END
```

Example artifacts are included in [`samples/`](samples/): the input description, generated profile, synthetic billing records and cost report. They are illustrative; rerunning the LLM may produce different results.

## Output formats

- `project_profile.json`: `name`, `budget_inr_per_month`, `description`, `tech_stack`, `non_functional_requirements`
- `mock_billing.json`: list of records with `month`, `service`, `category`, `resource_id`, `region`, `usage_type`, `usage_quantity`, `unit`, `cost_inr`, `desc`
- `cost_optimization_report.json`: `project_name`, `analysis` (`total_monthly_cost`, `budget`, `budget_variance`, `service_costs`, `high_cost_services`, `is_over_budget`), `recommendations` (`title`, `service`, `current_cost`, `potential_savings`, `recommendation_type`, `description`, `implementation_effort`, `risk_level`, `steps`, `cloud_providers`), `summary` (`total_potential_savings`, `savings_percentage`, `recommendations_count`, `high_impact_recommendations`)

JSON Schema files generated from the Pydantic models are in `schemas/`. Regenerate them with `python schemas.py`. The billing model is a validation wrapper that expects `{"records": [...]}`; the persisted `mock_billing.json` is a plain list of records.

## Design decisions

- **The LLM writes, Python counts.** Small LLMs make arithmetic mistakes, so totals, variance and the summary are calculated in code. Each recommendation's `current_cost` is taken from the billing data, and its `potential_savings` is checked so it can never exceed that cost.
- **Validation and retry.** Every LLM reply goes through JSON extraction and Pydantic validation. Checks include types, ranges, enums, billing record count and categories, a single expected billing month, recommendation count, services present in the bill, and savings no greater than the service cost. Invalid output gets one retry with the validation errors and stricter instructions; a second failure is reported clearly.
- **Prompt requirements versus enforced checks.** Budget proximity for generated billing and coverage of AWS, Azure, GCP, open-source and free-tier recommendations are requested in prompts, but are not all enforced by validators. Treat generated usage, prices and savings as estimates that need review.
- **Gemini request handling.** Requests use the Gemini Interactions API, JSON response mode, and `store=False` so the application does not opt into server-side interaction storage.
- **Savings are not double counted.** Several recommendations can target the same service (e.g. right-size EC2 *or* move it to GCP). They are alternatives, so only the largest saving per service counts toward `total_potential_savings`.
- **Thresholds.** A service is "high cost" if it is at least 25% of the monthly bill. A recommendation is "high impact" if it saves at least 20% of the monthly bill.
- **Billing month.** Billing is generated for the most recent full calendar month.

## Configuration (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | required | Google Gemini API key |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Model for all LLM steps |
| `GEMINI_MAX_OUTPUT_TOKENS` | `3500` | Maximum output tokens per response |

The checked-in `.env.example` contains these defaults. Copy it to `.env` and set your
API key; do not commit `.env` or other secrets.

## Troubleshooting

| Problem | Fix |
|---|---|
| `GEMINI_API_KEY is not set` | Copy `.env.example` to `.env` and add your key from Google AI Studio. |
| `400` / invalid model errors | Check `GEMINI_MODEL` against the models available to your API project. |
| `401` / `403` errors | Check that the key is correct and the Gemini API is enabled for its Google AI Studio project. |
| `429` / quota errors | Check the model's current rate and usage limits for your account; wait for quota to reset or enable billing as appropriate. |
| `GEMINI_MAX_OUTPUT_TOKENS must be a positive integer` | Set `GEMINI_MAX_OUTPUT_TOKENS` to a positive whole number. |
| "failed: the LLM returned invalid output 2 times" | Run option 2 again, or switch to a larger model. The raw response is saved in `output/last_llm_response.txt`. |

## Tools Used

- **Google Gemini API** with `gemini-3.5-flash-lite`: LLM for profile extraction, billing generation and recommendations.
- **Pydantic**, **python-dotenv**, **Jinja2**: validation, configuration, HTML report.
- **Claude (Anthropic)**: AI assistant used to help plan the architecture and draft parts of the code and this README. All code was reviewed and understood before submission.
