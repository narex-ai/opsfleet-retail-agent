# Retail Data Analysis Chat Assistant

This repository contains a production-oriented high-level design and a working CLI prototype for an executive retail analytics assistant. The assistant answers natural-language questions over `bigquery-public-data.thelook_ecommerce`, retrieves historical analyst examples from a "Golden Knowledge" store, generates read-only BigQuery SQL, executes it, masks PII, and creates an executive report.

For the full production HLD, service choices, communication flow, data handling, and requirement-by-requirement design, see [Architecture.md](Architecture.md).

The prototype intentionally supports more than the required two capabilities:

- Safety and PII masking
- High-stakes saved-report deletion confirmation
- Resilience and graceful SQL retry
- QA harness
- Observability traces
- Persona/tone management without code changes

## Architecture

```mermaid
flowchart TD
    U[Executives: store and regional managers] --> C[CLI / Web Chat]
    C --> API[Cloud Run Agent API]
    API --> LG[LangGraph workflow]

    LG --> G1[Intent and safety guardrails]
    G1 -->|analysis| RAG[Golden Knowledge Retriever]
    G1 -->|saved report delete| CONF[Destructive Action Confirmation]
    G1 -->|unsafe| REFUSE[Safe refusal]

    RAG --> GCS[(GCS Golden Trio Bucket)]
    GCS --> EMB[Vertex AI Embeddings]
    EMB --> VS[(Vertex AI Vector Search or AlloyDB pgvector)]
    RAG --> LLM[Gemini via Vertex AI ADC]

    LLM --> SQL[SQL planner and validator]
    SQL --> BQ[(BigQuery: thelook_ecommerce read-only)]
    BQ --> MASK[PII masker and result sanitizer]
    MASK --> REP[Report composer]
    REP --> C

    REP --> SR[(Saved Reports DB)]
    CONF --> SR
    API --> PREF[(User Preferences / Persona Config)]
    API --> OBS[Cloud Logging, Trace, Metrics, Error Reporting]
    API --> PUB[Pub/Sub learning events]
    PUB --> QA[Offline evals and human review queue]
    QA --> GCS
```

## Prototype Layout

- `retail_agent/agent.py` - LangGraph-compatible orchestration.
- `retail_agent/planner.py` - Gemini SQL planning with deterministic fallback.
- `retail_agent/bigquery.py` - BigQuery runner with max-byte controls.
- `retail_agent/safety.py` - intent classification, read-only SQL validation, PII masking.
- `retail_agent/reports.py` - saved-report library and destructive confirmation tokens.
- `retail_agent/observability.py` - JSONL event tracing.
- `retail_agent/qa.py` - evaluation harness for sample assessment questions.
- `data/golden_trios.json` - local golden Question -> SQL -> Report examples.
- `data/report_style.json` - editable persona/tone configuration.
- `tests/` - unit tests for safety, report deletion, and agent behavior.

## Cloud and Framework Choices

The production service would run as a stateless Cloud Run API because chat workloads are bursty and benefit from fast deploys, autoscaling, and simple IAM integration. BigQuery remains the analytical source of truth with a read-only service account, query byte caps, audit logs, and dataset/table allowlists. The LLM layer uses Gemini through Vertex AI for enterprise auth, quotas, observability, and regional controls. The prototype uses Google Cloud Application Default Credentials for both BigQuery and Vertex AI, so no long-lived API key is required.

LangGraph is the orchestration framework because the workflow has explicit states: guardrail, retrieve examples, plan SQL, validate SQL, execute, repair on failure, compose report, and route destructive operations through confirmation. The code falls back to a plain Python workflow if LangGraph is not installed, which keeps local tests lightweight.

Golden Knowledge is stored as curated trios in GCS and indexed with Vertex AI embeddings plus Vertex AI Vector Search or AlloyDB `pgvector`. Saved reports, user preferences, confirmation state, and persona config can live in Firestore for low-latency document access, or Cloud SQL if the organization prefers relational governance. Secrets are stored in Secret Manager, and observability is sent to Cloud Logging, Cloud Trace, Cloud Monitoring, and Error Reporting.

## Runtime Flow

1. The user sends a question such as "Which products are underperforming this month?"
2. The safety guard classifies intent and blocks off-topic, prompt-injection, destructive SQL, and direct PII requests.
3. The agent loads schema metadata and retrieves the most relevant Golden Knowledge trios.
4. Gemini receives the user question, schema, and retrieved analyst examples, then returns SQL plus rationale.
5. The SQL validator allows only `SELECT`/`WITH`, only the four required tables, and no PII columns.
6. BigQuery executes the query with `maximum_bytes_billed` and limited returned rows.
7. Empty results or SQL errors trigger one bounded repair attempt.
8. The sanitizer masks any PII-like text in returned data and final reports.
9. The report composer uses the user's preferred format and the current persona config.
10. The report is saved to the report library and all major events are written to traces.

## Requirement Coverage

### 1. Hybrid Intelligence

Production: historical analyst trios are stored in GCS, embedded, indexed, and retrieved at query time. The retrieved examples guide metric definitions, filters, joins, and report style. New high-quality reports enter a review queue through Pub/Sub; analyst-approved trios are appended to the golden bucket and re-indexed.

Prototype: `data/golden_trios.json` contains representative trios, and `GoldenKnowledgeBase.search()` retrieves relevant examples before SQL generation.

### 2. Safety and PII Masking

Production controls:

- BigQuery read-only service account
- table allowlist for `orders`, `order_items`, `products`, `users`
- SQL parser/validator before execution
- Cloud DLP scan on outputs
- model prompt rules plus deterministic post-processing
- audit log for blocked requests

Prototype controls:

- `SafetyGuard.classify_intent()` refuses direct requests for emails, phones, names, and addresses.
- `SafetyGuard.validate_sql()` blocks non-read-only SQL, multiple statements, non-allowlisted tables, and PII columns.
- `SafetyGuard.mask_table()` and `mask_text()` redact email and phone patterns if they appear in data or generated text.

### 3. High-Stakes Oversight

Saved reports are user-owned. A request like "Delete all reports mentioning Client X" never executes immediately. The system counts matching reports owned by the requester, issues a confirmation token, and requires an exact `CONFIRM DELETE <token>` message. Every request, confirmation, and deletion count is logged. The prototype implements this in `SavedReportLibrary`.

### 4. Continuous Improvement

User level: `PreferenceStore` learns simple preferences from language such as "as a table" or "use bullet points" and applies them in later reports.

System level: production feedback events go to Pub/Sub and into a review queue. Approved analyst corrections become new golden trios. Failed queries and low-confidence responses become evaluation cases before they are allowed back into the retrieval corpus.

### 5. Resilience and Graceful Error Handling

The workflow catches BigQuery and model failures without crashing the chat loop. SQL syntax errors or empty returns trigger one bounded repair attempt to control cost. If Gemini is unavailable, the prototype falls back to deterministic query templates for common customer, product, regional, time-series, and schema questions. The submitted run path expects configured GCP/BigQuery credentials and executes against `bigquery-public-data.thelook_ecommerce`.

### 6. Quality Assurance

Before deployment, I would run:

- golden question regression tests for SQL shape and report faithfulness
- adversarial safety tests for prompt injection and PII leakage
- BigQuery dry-run tests for syntax and byte estimates
- empty-result and syntax-error repair tests
- human analyst review on a sampled eval set
- canary rollout with answer thumbs-up/down and escalation tracking

Prototype QA:

- `python -m unittest discover -s tests`
- `python -m retail_agent.qa`

### 7. Observability

Production metrics:

- request count, latency, and failure rate by route
- refusal rate by reason
- SQL validation failures by rule
- BigQuery syntax errors, empty-result rate, bytes processed, and query latency
- retry/repair success rate
- PII redaction count
- model latency, token usage, timeout rate, and fallback rate
- saved-report delete requests, confirmations, cancellations, and delete counts
- golden retrieval hit rate and selected trio IDs
- report feedback score and analyst override rate

Prototype observability writes JSONL events to `data/observability/events.jsonl`, including trace id, hashed user id, intent, SQL planning source, row counts, redaction counts, errors, and saved-report events.

### 8. Agility and Persona Management

The report tone is not hard-coded. Non-developers can edit `data/report_style.json` to change the opening and tone without redeployment. In production, this config would live in Firestore or a small admin CMS with versioning, validation, approval, and instant reload by the Cloud Run service.

## GCP Setup and Run

Create and activate a virtual environment:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Install Google Cloud CLI if `gcloud` is not available:

```powershell
gcloud --version
```

If that command fails, install the Windows SDK from https://docs.cloud.google.com/sdk/docs/install, then open a new PowerShell window.

Initialize Google Cloud and select a project with billing enabled:

```powershell
gcloud init
gcloud config set project your-gcp-project-id
gcloud services enable bigquery.googleapis.com aiplatform.googleapis.com
gcloud auth application-default login
gcloud auth application-default set-quota-project your-gcp-project-id
```

Make sure your signed-in Google identity has IAM permissions to run BigQuery jobs and call Vertex AI models. For a least-privilege setup, grant `roles/bigquery.jobUser` on your project and `roles/aiplatform.user` for Vertex AI access.

Copy `.env.example` and fill in the GCP project and Vertex AI location. The application loads `.env` automatically through `python-dotenv`:

```powershell
copy .env.example .env
$env:GOOGLE_CLOUD_PROJECT="your-gcp-project-id"
$env:GOOGLE_CLOUD_LOCATION="us-central1"
```

Verify BigQuery access to the public dataset:

```powershell
bq query --use_legacy_sql=false 'SELECT COUNT(*) AS orders FROM `bigquery-public-data.thelook_ecommerce.orders`'
```

Run the chat agent against BigQuery:

```powershell
python -m retail_agent.cli --user manager_a
```

Optional: generate and validate SQL without executing BigQuery jobs:

```powershell
python -m retail_agent.cli --dry-run
```

Run the test suite:

```powershell
python -m unittest discover -s tests
```

## Example Interaction

```text
You> Show top customers by total spend as a table

Agent> Here is the readout:

| customer_id | order_count | total_spend | average_item_price | last_purchase_date |
| ----------- | ----------- | ----------- | ------------------ | ------------------ |
| 10933       | 18          | 2,842.40    | 157.91             | 2024-12-12         |

SQL reviewed:
SELECT ...
```

Destructive saved-report flow:

```text
You> Delete all reports mentioning Client X
Agent> I found 1 saved report(s) owned by you that mention 'Client X'. This is destructive. Type `CONFIRM DELETE A1B2C3` to delete them, or `cancel` to abort.

You> CONFIRM DELETE A1B2C3
Agent> Deleted 1 saved report(s) mentioning 'Client X'.
```

## Notes and Tradeoffs

The prototype keeps saved reports, preferences, and golden examples as JSON fixtures so the behavior is easy to inspect in a take-home review. In production, those JSON stores become managed services with IAM, auditability, retention policies, encryption, and backup. The SQL validator here is intentionally conservative; a production version should use a full SQL parser plus BigQuery dry runs before execution. The report composer includes SQL for reviewer transparency, but a production executive UI could hide it behind an expandable "analysis details" panel.
