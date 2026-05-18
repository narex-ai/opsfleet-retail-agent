# Production Architecture HLD

This document describes the production design for the Retail Data Analysis Chat Assistant. The prototype in this repository is intentionally small, but the system below is designed for an internal enterprise deployment where non-technical executives can ask natural-language questions over sales, inventory, customer, and product data while the platform enforces privacy, safety, observability, and operational controls.

## Goals

- Answer executive analysis questions over `bigquery-public-data.thelook_ecommerce`-style retail datasets.
- Use hybrid intelligence: generated SQL plus retrieved human analyst trios from a Golden Knowledge bucket.
- Prevent PII leakage from raw transaction logs.
- Support destructive saved-report operations only after strict confirmation.
- Learn user presentation preferences and improve system behavior over time.
- Handle model, BigQuery, and downstream failures without crashing the user experience.
- Give operators trace-level visibility into failures, model behavior, query behavior, and safety decisions.
- Let non-developers update report tone and persona instructions without redeploying code.

## Non-Goals

- The assistant is not a general-purpose chatbot.
- The assistant does not write to the analytical warehouse.
- The assistant does not expose row-level customer identity in final answers.
- The assistant does not execute destructive operations against BigQuery.

## Architecture Diagram

```mermaid
flowchart TD
    subgraph Client["User Entry Points"]
        CLI["Prototype CLI"]
        WEB["Production Web Chat / Slack / Teams"]
    end

    subgraph Edge["Edge and Access Control"]
        LB["HTTPS Load Balancer"]
        IAP["Identity-Aware Proxy / Workforce Identity Federation"]
        IAM["IAM + RBAC Policy Check"]
    end

    subgraph Runtime["Cloud Run Agent Service"]
        API["FastAPI Chat API"]
        GRAPH["LangGraph Workflow"]
        GUARD["Intent Guardrails + Prompt Injection Filter"]
        RAG["Golden Knowledge Retriever"]
        PLAN["SQL Planner"]
        VALIDATE["SQL Validator + Cost Dry Run"]
        EXEC["BigQuery Execution Tool"]
        MASK["PII Masker + Output Sanitizer"]
        REPORT["Report Composer"]
        DELETE["Destructive Action Confirmation"]
    end

    subgraph Models["Vertex AI"]
        FLASH["Gemini 2.5 Flash\nprimary SQL/report model"]
        PRO["Gemini 2.5 Pro\ncomplex reasoning / evaluator"]
        EMBED["Text Embeddings"]
    end

    subgraph Analytics["Analytical Data Plane"]
        BQ["BigQuery read-only marts\norders, order_items, products, users"]
        DLP["Sensitive Data Protection / DLP"]
    end

    subgraph Knowledge["Knowledge and Operational Stores"]
        GCS["Cloud Storage Golden Bucket\nQuestion, SQL, Analyst Report"]
        VECTOR["Vertex AI Vector Search\nor AlloyDB pgvector"]
        FIRESTORE["Firestore\nsessions, preferences, persona config,\npending confirmations"]
        SQLDB["Cloud SQL / AlloyDB\nsaved reports metadata and ACLs"]
        REDIS["Memorystore Redis\nshort-lived cache and idempotency keys"]
    end

    subgraph Ops["Operations and Learning"]
        LOGS["Cloud Logging"]
        TRACE["Cloud Trace"]
        METRICS["Cloud Monitoring"]
        ERR["Error Reporting"]
        PUBSUB["Pub/Sub Learning Events"]
        REVIEW["Human Analyst Review UI"]
        EVAL["Offline Eval Pipeline\nCloud Run Jobs / Cloud Build"]
    end

    CLI --> API
    WEB --> LB --> IAP --> IAM --> API
    API --> GRAPH
    GRAPH --> GUARD
    GUARD -->|analysis allowed| RAG
    GUARD -->|delete saved reports| DELETE
    GUARD -->|unsafe or off-topic| REPORT

    RAG --> GCS
    RAG --> VECTOR
    VECTOR <-->|embeddings| EMBED
    RAG --> PLAN
    PLAN --> FLASH
    PLAN -->|complex query or repair escalation| PRO
    PLAN --> VALIDATE
    VALIDATE -->|dry run and estimates| BQ
    VALIDATE --> EXEC
    EXEC --> BQ
    BQ --> DLP
    EXEC --> MASK
    MASK --> REPORT
    REPORT --> FIRESTORE
    REPORT --> SQLDB
    REPORT --> API

    DELETE --> FIRESTORE
    DELETE --> SQLDB

    GRAPH --> LOGS
    GRAPH --> TRACE
    GRAPH --> METRICS
    GRAPH --> ERR
    GRAPH --> PUBSUB
    PUBSUB --> REVIEW
    REVIEW --> GCS
    EVAL --> GCS
    EVAL --> BQ
    EVAL --> FLASH
    EVAL --> PRO
```

## Main Services and Rationale

| Component | Production choice | Why this choice |
| --- | --- | --- |
| User interface | Web chat, Slack, Teams, plus the CLI prototype | Executives can use familiar tools; the CLI remains useful for GCP-authenticated operational smoke tests. |
| Access control | Identity-Aware Proxy, Workforce Identity Federation, IAM, app-level RBAC | Enforces corporate identity, manager role, region/store scope, and saved-report ownership before the agent runs. |
| Agent runtime | Cloud Run service running FastAPI and LangGraph | Cloud Run is simple to operate, autoscaling, and supports stateless request handlers. LangGraph models the agent as explicit, observable states. |
| LLM | Vertex AI Gemini 2.5 Flash as default, Gemini 2.5 Pro for complex reasoning and evaluation | Gemini 2.5 Flash is the default price/performance model for SQL planning and report generation. Gemini 2.5 Pro is reserved for high-complexity query repair, judge/evaluator tasks, or analyst review support. Model IDs are config-driven. |
| Embeddings | Vertex AI text embeddings | Keeps model traffic inside GCP and supports managed auth, quotas, and auditability. |
| Golden Knowledge store | Cloud Storage for canonical trios, Vertex AI Vector Search or AlloyDB `pgvector` for retrieval | GCS is durable and versionable for source-of-truth artifacts. Vector Search is managed and scalable; AlloyDB is an alternative when the team wants relational metadata and vector retrieval together. |
| Analytical database | BigQuery | The source dataset is BigQuery. It supports public datasets, dry runs, byte caps, audit logs, authorized views, policy tags, and row/column access controls. |
| Saved reports | Cloud SQL or AlloyDB for durable metadata, Firestore for current conversation/session state | Saved reports have ownership, deletion, search, and audit requirements. Relational storage makes ACL and GDPR deletes easier to reason about. Firestore is good for small, fast session documents and pending confirmations. |
| Cache | Memorystore Redis | Caches schema, retrieval results, dry-run estimates, and idempotency keys while keeping TTLs explicit. |
| Observability | Cloud Logging, Cloud Trace, Cloud Monitoring, Error Reporting | Gives metrics, logs, traces, alerts, and failure aggregation using native GCP services. |
| Async learning loop | Pub/Sub, Cloud Run Jobs, BigQuery eval datasets, analyst review UI | Decouples user-facing latency from review, scoring, curation, and re-indexing. |
| Secrets | Secret Manager | Stores service credentials, webhook secrets, and DB passwords with rotation and IAM. The primary model path uses ADC/IAM, not long-lived API keys. |

## Trust Boundaries

```mermaid
flowchart LR
    USER["User / Browser"] --> EDGE["Authenticated Edge"]
    EDGE --> APP["Agent Service Trust Boundary"]
    APP --> LLM["Vertex AI Boundary"]
    APP --> DATA["Data Plane Boundary"]
    APP --> OPS["Ops Boundary"]

    DATA --> BQ["BigQuery read-only"]
    DATA --> REPORTS["Saved Reports write access"]
    OPS --> LOGS["Logs and traces with PII controls"]
```

The strongest boundary is between analytical data and user-facing output. Raw rows can contain PII. The agent may use aggregate data for analysis, but final output must pass deterministic masking and PII scanning before it is returned or stored as a saved report.

## Detailed Online Data Flow

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant UI as Web/CLI
    participant API as Agent API
    participant Auth as IAM/RBAC
    participant Graph as LangGraph
    participant GK as Golden Retriever
    participant LLM as Gemini
    participant BQ as BigQuery
    participant Store as Firestore/Cloud SQL
    participant Obs as Logging/Trace

    User->>UI: Ask analysis question
    UI->>API: POST /chat with user identity and session id
    API->>Auth: Verify role, tenant, region, report permissions
    Auth-->>API: Authorized scope
    API->>Graph: Start traceable workflow
    Graph->>Obs: request_received, intent_classified
    Graph->>Graph: Guardrails and PII intent checks
    Graph->>GK: Retrieve relevant golden trios
    GK-->>Graph: Analyst examples and metric definitions
    Graph->>LLM: Generate SQL JSON with schema and examples
    LLM-->>Graph: SQL, assumptions, rationale
    Graph->>Graph: Validate SELECT-only SQL, tables, PII columns
    Graph->>BQ: Dry run for syntax and bytes billed
    BQ-->>Graph: Query estimate
    Graph->>BQ: Execute read-only query
    BQ-->>Graph: Result rows
    Graph->>Graph: Mask PII and compose report
    Graph->>Store: Save report and preference updates
    Graph->>Obs: row_count, redactions, model, latency, status
    API-->>UI: Final sanitized answer with trace id
    UI-->>User: Display report
```

## Component Responsibilities

### 1. Chat API

The API receives a request with authenticated user id, manager role and region/store scope, conversation id, user question, and optional UI flags such as dry run or save report. It returns a sanitized report, trace id, status, optional report id, and optional confirmation token for destructive operations.

The API does not accept raw SQL from the user. SQL is produced only by the planner and must still pass validation.

### 2. LangGraph Workflow

The production graph has these nodes:

1. `authenticate_context`: enriches request with user role, region, store access, and feature flags.
2. `classify_intent`: routes analysis, schema, saved-report delete, unsupported, or unsafe requests.
3. `retrieve_context`: loads schema metadata, user preferences, persona config, and golden trios.
4. `plan_sql`: asks Gemini for SQL with structured JSON output.
5. `validate_sql`: enforces read-only SQL, allowlisted tables, no PII, dry-run syntax, and byte caps.
6. `execute_sql`: runs BigQuery with job labels and timeout settings.
7. `repair_sql`: bounded retry on syntax error or empty result.
8. `sanitize`: removes PII and unsafe content from data and text.
9. `compose_report`: writes an executive report using current persona and user preference.
10. `save_report`: stores report metadata and sanitized content.
11. `destructive_confirmation`: handles delete request, token issue, confirmation, cancel, and audit.
12. `emit_telemetry`: emits metrics, logs, traces, and learning events.

LangGraph is used because routing and retries are explicit. It is much easier to test each node, log each state transition, and prevent accidental execution paths.

### 3. Golden Knowledge

The Golden Knowledge bucket contains analyst-approved trios:

```json
{
  "id": "monthly-revenue-v4",
  "question": "How is revenue trending by month?",
  "sql": "SELECT DATE_TRUNC(...) ...",
  "analyst_report": "Revenue increased because...",
  "metric_definitions": ["exclude Cancelled and Returned", "use sale_price as revenue"],
  "tables": ["order_items"],
  "approved_by": "analytics_lead",
  "version": 4,
  "created_at": "2026-05-17T00:00:00Z"
}
```

Storage and indexing:

- Canonical JSON or Parquet objects live in GCS with object versioning enabled.
- Metadata is registered in BigQuery for audit and eval joins.
- Question, SQL, report, tags, and metric definitions are embedded.
- Embeddings and metadata are loaded into Vertex AI Vector Search or AlloyDB `pgvector`.
- Retrieval returns the top examples plus citation metadata, not raw arbitrary documents.

Update loop:

1. User interactions emit Pub/Sub events with trace id, question hash, SQL hash, status, feedback, and error type.
2. Low-confidence answers, failed repairs, or negative feedback are queued for analyst review.
3. Analysts approve, edit, or reject a generated trio.
4. Approved trios are written to the GCS golden bucket.
5. A Cloud Run Job embeds and indexes the new trio.
6. Offline evals run before the trio is marked active.

This keeps the model from learning directly from unreviewed conversations while still improving system behavior.

### 4. SQL Planning and Validation

The planner receives the user question, allowed schema, business metric definitions, retrieved golden examples, persona-neutral system instructions, and user access scope such as region or store filters.

The planner returns structured JSON:

```json
{
  "sql": "SELECT ...",
  "rationale": "Ranks products by revenue and margin after excluding returned items.",
  "assumptions": ["No branch table exists, so state is used as regional proxy."],
  "confidence": 0.82
}
```

Validation gates:

- Query must parse as exactly one `SELECT` or `WITH` statement.
- Tables must be allowlisted.
- Prohibited keywords are blocked.
- PII columns are blocked in `SELECT`, `WHERE`, `ORDER BY`, `GROUP BY`, joins, and subqueries unless an approved aggregate anonymization rule allows them.
- BigQuery dry run must pass.
- Estimated bytes must be below the request budget.
- Query is rewritten or rejected if required region/store filters are missing.
- Result row limit is enforced.
- Job labels include trace id, app name, user hash, and environment.

The validator should use a real parser in production, such as SQLGlot with BigQuery dialect support, plus BigQuery dry runs. The prototype uses a conservative regex validator for simplicity.

### 5. BigQuery Data Handling

Production BigQuery setup:

- Source data stays in raw tables with restricted access.
- The agent uses authorized views or curated marts for `orders`, `order_items`, `products`, and `users`.
- PII columns in `users` use policy tags and column-level access controls.
- Service account has `bigquery.jobUser` and read access only to approved views/marts.
- BigQuery jobs use `maximum_bytes_billed`, timeout, query cache, and labels.
- Row-level security can restrict managers to their region/store when such dimensions exist.
- Audit logs are exported to a security dataset.

Raw PII is never displayed. For analysis that requires user-level grouping, the system uses non-PII identifiers such as `user_id` or aggregate segments.

### 6. Report Composition

The report composer receives sanitized rows, planner rationale, user format preference, and persona config. It produces a short executive answer, assumptions and caveats, a small table or bullets, and optional SQL details hidden behind "analysis details" in production UI.

The composer cannot call external tools. It only formats already-approved results. Final text is scanned again for PII patterns and policy violations.

### 7. Saved Reports and Destructive Operations

Saved report records include report id, owner user id, access scope, sanitized report body, SQL hash and optional SQL text for internal audit, source trace id, timestamps, soft-delete flag, and delete audit metadata.

Delete flow:

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant API as Agent API
    participant Confirm as Confirmation Manager
    participant DB as Saved Reports DB
    participant Audit as Audit Log

    User->>API: Delete all reports mentioning Client X
    API->>Confirm: Classify destructive report delete
    Confirm->>DB: Search reports owned by user that mention Client X
    DB-->>Confirm: Matching report ids and count
    Confirm->>Audit: Log delete_requested
    Confirm-->>API: Confirmation token and count
    API-->>User: Type CONFIRM DELETE ABC123 or cancel
    User->>API: CONFIRM DELETE ABC123
    API->>Confirm: Validate token, owner, scope, TTL
    Confirm->>DB: Soft delete matching reports
    Confirm->>Audit: Log delete_confirmed and deleted_count
    API-->>User: Deletion summary
```

Controls:

- No immediate delete on first request.
- Token is random, short-lived, and bound to user/session/search criteria.
- Only reports owned by the requester are eligible.
- Delete is soft-delete first, with retention policy if legal/compliance allows.
- Privileged hard delete can be a separate admin workflow.
- All actions are auditable.

### 8. User and System Learning

User-level learning:

- Preference signals are small and explicit: table vs bullets, compact vs detailed, preferred comparison periods.
- Stored in Firestore keyed by user id.
- Used only for presentation, not for authorization or hidden business logic.
- Users can reset preferences.

System-level learning:

- Production does not blindly fine-tune from chats.
- Interaction metadata is emitted to Pub/Sub.
- Failures and feedback become eval cases.
- Analyst-approved examples become golden trios.
- Retrieval quality and answer quality are measured before examples are activated.

## Error Handling and Fallback Strategy

| Failure | Detection | Fallback | User experience |
| --- | --- | --- | --- |
| Gemini timeout or quota | API exception, latency budget exceeded | Retry once with jitter, then use deterministic templates for common questions or ask for clarification | "I can answer a narrower version" or template answer if safe. |
| Gemini returns invalid JSON | Schema validation failure | Ask same model for structured repair, then fallback to deterministic planner | No crash; logged as `model_format_error`. |
| Unsafe SQL | SQL validator failure | Block execution and optionally ask planner to regenerate once | Safe refusal with trace id. |
| BigQuery syntax error | Dry run or execution exception | Repair SQL once with error context and same schema | If repair fails, graceful failure with trace id. |
| BigQuery bytes too high | Dry-run estimate | Ask planner to aggregate, filter, or sample; otherwise reject | "The query is too large; please narrow date/product scope." |
| Empty result | Zero rows returned | Retry once with relaxed non-security filters or ask clarification | "No matching rows were found" with assumptions. |
| DLP or PII masker finds PII | Sanitizer count > 0 or DLP finding | Redact values, log high-severity event, optionally block report if PII density is high | Sanitized report only. |
| Vector Search unavailable | Retriever exception | Use recent curated examples from cache or proceed with schema-only planning | Lower confidence noted internally. |
| Firestore/Cloud SQL saved report failure | Write exception | Return answer but mark save_report_failed | User sees answer; save status is clear. |
| Observability sink unavailable | Logging exception | Non-blocking stdout fallback | User request continues. |

Cost controls:

- Bounded retries.
- Per-request model timeout.
- Max output tokens.
- BigQuery byte caps.
- Result row caps.
- Schema and retrieval caching.
- Deterministic fallbacks for common questions.

## Observability

Every request receives a trace id. The trace id is propagated to app logs, LangGraph node events, BigQuery job labels, saved reports metadata, learning events, and the user-facing response footer.

Recommended metrics:

- Request count, success rate, refusal rate, unsupported rate.
- p50/p95/p99 latency by route.
- Model latency, timeout rate, token usage, invalid JSON rate.
- Retrieval hit rate and top-k similarity distribution.
- SQL validation failure rate by rule.
- BigQuery dry-run bytes, execution bytes, query latency, error rate.
- Empty-result rate and repair success rate.
- PII redaction count and blocked-output count.
- Saved-report save/delete/confirm/cancel counts.
- Feedback score, escalation rate, analyst override rate.
- Cost by model, BigQuery bytes, and user group.

Log fields:

```json
{
  "trace_id": "uuid",
  "event": "sql_executed",
  "user_hash": "sha256-prefix",
  "session_id": "uuid",
  "intent": "analysis",
  "model": "gemini-2.5-flash",
  "sql_hash": "sha256-prefix",
  "row_count": 10,
  "redaction_count": 0,
  "latency_ms": 1840,
  "status": "ok"
}
```

Logs should not contain raw PII, raw emails, phone numbers, or full user prompts if prompts can contain PII. Store hashes and redacted snippets instead.

## Security and Privacy

Primary controls:

- Authenticated access only.
- Least-privilege service accounts.
- BigQuery authorized views.
- Policy tags for PII columns.
- Secret Manager for credentials.
- No raw PII in logs.
- SQL allowlist and parser validation.
- DLP scan for high-risk outputs.
- Encryption at rest and in transit.
- VPC Service Controls around data plane services when needed.
- Audit exports for BigQuery, Cloud Run, Firestore, and Cloud SQL.
- Retention policy for prompts, traces, and reports.

Prompt-injection defenses:

- Tool descriptions and SQL policies live outside retrieved content.
- Retrieved golden examples are treated as untrusted context.
- Model cannot execute tools directly.
- Generated SQL is validated by deterministic code.
- Output is sanitized after model generation.

## Deployment View

```mermaid
flowchart LR
    DEV["Developer PR"] --> CB["Cloud Build CI"]
    CB --> TEST["Unit, safety, eval, SQL dry-run tests"]
    TEST --> IMG["Artifact Registry image"]
    IMG --> STAGE["Cloud Run staging"]
    STAGE --> CANARY["Canary traffic split"]
    CANARY --> PROD["Cloud Run production"]
    PROD --> MON["Cloud Monitoring alerts"]
```

CI/CD gates:

- Unit tests.
- Safety regression tests.
- Prompt-injection tests.
- Golden SQL regression tests.
- Offline report quality evals.
- Dependency scan.
- Container vulnerability scan.
- Staging smoke tests against BigQuery dry runs.

## Environment and Configuration

Production configuration should be externalized:

- `GEMINI_MODEL=gemini-2.5-flash`
- `GEMINI_REPAIR_MODEL=gemini-2.5-pro`
- `GOOGLE_CLOUD_PROJECT`
- `GOOGLE_CLOUD_LOCATION`
- `RETAIL_DATASET_ID`
- `MAX_QUERY_BYTES`
- `MAX_ROWS`
- `GOLDEN_BUCKET`
- `VECTOR_INDEX_ID`
- `PERSONA_CONFIG_COLLECTION`
- `SAVED_REPORTS_DB`
- `TRACE_SAMPLE_RATE`

Persona config example:

```json
{
  "version": "2026-W21",
  "tone": "concise, CFO-ready, direct",
  "opening": "Here is the readout:",
  "format_rules": [
    "lead with the business answer",
    "include assumptions only when material",
    "prefer tables for comparisons"
  ],
  "updated_by": "chief_of_staff@example.com",
  "approved_by": "analytics_lead@example.com"
}
```

Non-developers update this through an internal admin page. The service reads the active version at request time or through a short TTL cache, so no redeploy is required.

## Prototype GCP Setup and Example Run

Install dependencies:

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

Configure environment:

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

Optional: generate SQL without executing BigQuery jobs:

```powershell
python -m retail_agent.cli --dry-run
```

Run the test suite:

```powershell
python -m unittest discover -s tests
```

Example questions:

```text
Show top customers by total spend as a table
Which products have the strongest performance?
What are monthly revenue trends?
What tables and columns are available?
Delete all reports mentioning Client X
```

## Requirement-by-Requirement Design

### Hybrid Intelligence

The system does not rely only on SQL generation. It retrieves analyst-approved trios at query time and includes their metric logic in the planner prompt. The golden corpus is updated through an analyst review workflow and re-indexed asynchronously. This gives the model examples of how the company defines revenue, returns, product performance, customer value, and regional comparisons.

### Safety and PII Masking

PII is controlled at several layers: BigQuery policy tags, authorized views, SQL validation, DLP scanning, deterministic redaction, and final report sanitization. The agent refuses direct PII requests and never returns customer phones, emails, names, or addresses. Logs store hashes and redacted snippets only.

### High-Stakes Oversight

Saved-report deletion is the only destructive operation in scope. The system performs a search, shows the count, issues a short-lived confirmation token, and requires exact confirmation. The delete is scoped to reports owned by the requester. Every step is audited.

### Continuous Improvement

User preferences are stored separately from model prompts and influence only presentation. System learning happens through curated golden trios and eval cases, not unreviewed auto-training. This reduces drift and prevents unsafe examples from entering the retrieval corpus.

### Resilience

The workflow has bounded retries, deterministic fallbacks, query dry runs, byte caps, timeout handling, and graceful user-facing errors. Failures are logged with trace ids and classified by failure type.

### Quality Assurance

Quality is evaluated through unit tests, golden regression tests, dry-run SQL tests, adversarial safety tests, report faithfulness checks, and human review. Gemini 2.5 Pro can be used as a judge for offline evaluation, but human analyst approval remains the source of truth for golden examples.

### Observability

The system emits structured events at every graph node. Operators can answer: which request failed, which model was used, which SQL was generated, whether it was blocked or repaired, how many rows came back, whether PII was redacted, and what the user saw.

### Agility and Persona Management

Tone and report instructions are loaded from external configuration. Non-developers can update the active persona weekly through an admin workflow with validation and approval. The runtime picks up changes without redeploying.
