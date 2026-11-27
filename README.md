# RFPilot — AI RFP/RFI Response Platform, Multi-Vendor, Production-Grade

A production-quality discovery + response platform for **RFPs, RFIs, RFQs, DDQs,
and security questionnaires**. It covers the full commercial workflow that
products like skyRFP / Responsive / SiftHub monetize — shredding, a living answer
library, batch auto-answer, SME review, compliance matrix, go/no-go, and
submission-ready export — on top of a governance-first multi-vendor core:

- **Multiple LLM vendors behind one abstraction** — `local-extractive` (offline
  default), AWS **Bedrock**, **OpenAI**/Azure, **Anthropic**, and **self-hosted**
  (Ollama/vLLM, OpenAI-compatible). Swapping vendor is a **config change**.
- **Pluggable retrieval backends** — in-memory (offline), **SQLite**
  (persistent single-file, zero-dep, exact cosine), **pgvector** (Postgres),
  **OpenSearch** k-NN. Same `VectorStore` interface for all.
- **Fully offline by default** — zero cloud accounts or API keys needed.
  Docx/xlsx parse with the standard library only; PDF via optional `pypdf`.
- **Knowledge map ("ontology-lite")** — a derived entity index over the corpus +
  library + projects (`GET /knowledge/entities`) and a provenance lineage graph
  for every answer (`GET /knowledge/lineage/{kind}/{id}`), rendered as a
  dependency-free SVG in the UI. No graph DB, no ontology to maintain.
- **Governance built in** — API-key RBAC, per-tenant isolation, a data-boundary
  policy (private tenants can't use external SaaS models), grounding enforcement
  (no ungrounded answers), human-in-the-loop review, structured audit, rate
  limiting, and eval metrics.

## Quick start (offline, no keys)

```bash
pip install -r requirements.txt
PYTHONPATH=. uvicorn discovery.api.app:app --port 8080
# docs at http://localhost:8080/docs ;  default key:  X-API-Key: dev-key
```

```bash
python scripts/demo_rfp.py   # end-to-end RFP workflow, narrated
python scripts/demo.py       # multi-vendor swap proof
python scripts/e2e_ui.py     # real-browser UI test (needs server on :8080)
python -m pytest -q          # 51 passing
```

> **Docs:** [READY-RECKONER.md](READY-RECKONER.md) — per-feature cheat sheet ·
> [FEATURES.md](FEATURES.md) — full capability list ·
> [STEP-BY-STEP.md](STEP-BY-STEP.md) — run locally / on Ubuntu / in Docker ·
> [`docs/rfpilot-demo.mp4`](docs/rfpilot-demo.mp4) — narrated UI walkthrough
> (regenerate with `python scripts/demo_video.py`)

## React UI (single-container)

A React + TypeScript SPA ships in `ui/` — served by FastAPI at **`/app`**
(`/` redirects there). It covers the whole product surface: dashboard,
document upload/shredding, answer library + match tester, the full project
workflow (import → analyze → batch run → per-question review → matrix →
export), grounded Q&A review, semantic search, and audit.

```bash
cd ui && npm install && npm run build   # produces ui/dist, served at /app
# dev mode (hot reload):  VITE_API_URL=http://localhost:8080 npm run dev
```

The API client (`ui/src/api/client.ts` + `types.ts`) is fetch-only and
DOM-free — it ports to React Native unchanged when the mobile app comes.

## Validation (what's proven)

| Layer | Coverage | Result |
|---|---|---|
| Unit/API tests (`pytest`) | providers, RBAC, tenancy, grounding guardrail, boundary policy, parsing, shredding, library CRUD/versioning, project workflow, sqlite backend, **state persistence across restarts, async batch jobs, provider-outage resilience**, rate limiting, **entity extraction + lineage graph** | **51/51** |
| Real-browser e2e (`scripts/e2e_ui.py`, Playwright/Chromium) | login (incl. bad-key rejection), dashboard, RFP upload + shred preview, library create/match-tester, project create/import/analyze/batch-run/question actions/approve/promote/matrix/export (json/csv/md/docx), grounded Q&A + review, search, **knowledge entity map + lineage graph**, audit, logout, zero JS errors | **45/45** |
| API e2e journey | every endpoint the UI calls, in screen order | 35/35 |
| Negative-path sweep | 401s, 404s, 400/422 validation, SPA deep links, empty imports | all correct |
| npm audit | dependency vulnerabilities | **0** |

E2E evidence (screenshots) is written to `tests/e2e_screenshots/`; the sample
RFP used is `tests/fixtures/sample_rfp.txt` (32 requirements across 6 sections,
9 mandatory, 2 deadlines — a realistic enterprise telematics RFP).

## The commercial workflow

```
upload RFP ──> shred ──> project ──> analyze ──> batch auto-answer ──> SME review ──> export
 (pdf/docx/    (questions,   (RFP/RFI/   (go/no-go,   (library reuse ->     (per-question    (csv/json/
  xlsx/csv/     requirements,  RFQ/DDQ,    fit score,   grounded draft ->    approve/reject,  markdown/
  txt)          categories,    due date)   red flags)   flag unanswered)     promote back    docx)
                mandatory,
                deadlines)
```

```bash
# 1. Upload the RFP (any format) — parsed & chunked into evidence
curl -F "file=@acme-rfp.docx" -H "X-API-Key: dev-key" localhost:8080/documents/upload

# 2. Create the project and shred the upload into it
curl -X POST localhost:8080/projects -H "X-API-Key: dev-key" \
     -d '{"name":"Acme RFP","kind":"rfp","due_date":"2027-01-30T00:00:00Z"}'
curl -X POST localhost:8080/projects/<pid>/import -H "X-API-Key: dev-key" \
     -d '{"document_id":"<upload_id>"}'

# 3. Go/no-go, then batch auto-answer
curl localhost:8080/projects/<pid>/analyze -H "X-API-Key: dev-key"
curl -X POST localhost:8080/projects/<pid>/run -H "X-API-Key: dev-key" -d '{}'

# 4. Review each question, promote winners back into the library
curl -X POST localhost:8080/projects/<pid>/questions/<qid>/review \
     -H "X-API-Key: dev-key" -d '{"decision":"approved"}'
curl -X POST localhost:8080/projects/<pid>/questions/<qid>/promote -H "X-API-Key: dev-key"

# 5. Export the submission package
curl "localhost:8080/projects/<pid>/export?format=docx" -H "X-API-Key: dev-key" -o answers.docx
```

## Feature coverage vs. commercial RFP platforms

| Capability (skyRFP / Responsive / SiftHub / Seev class) | Here |
|---|---|
| Multi-format ingest (PDF/Word/Excel/CSV), chunking | `POST /documents/upload` · `core/documents.py` |
| RFP shredding — questions, requirements, sections | `POST /extract` · `core/extraction.py` |
| Categorize by topic (security/pricing/legal/…) | auto, on extraction & library add |
| Mandatory vs optional, pass/fail surfacing | `mandatory` flag + `analyze` red flags |
| Deadline / submission-metadata detection | `deadlines` in extraction + `analyze` |
| Approved answer library, versioned | `POST/GET/PATCH/DELETE /library` (version bumps on edit) |
| Semantic answer recommendation w/ confidence | `POST /library/match` · used by batch run |
| Boilerplate auto-fill (reuse approved wording) | batch run: `answer_source="library"` |
| Grounded draft generation for unmatched | batch run: `answer_source="generated"` |
| Project workspace (RFP/RFI/RFQ/DDQ) | `POST /projects` (+kind, due_date) |
| Bulk/batch answering of whole questionnaires | `POST /projects/{id}/run` (sync or `wait=false` → background job) |
| Long-running batch with live progress | `GET /jobs/{id}` — queued/running/done, per-question progress, persisted |
| SME routing / assignment | `POST .../questions/{id}/assign` |
| Per-question approve/reject (HITL) | `POST .../questions/{id}/review` |
| Approved answers feed future RFPs | `POST .../questions/{id}/promote` |
| Compliance matrix / traceability | `GET /projects/{id}/matrix` |
| Go/no-go (fit score, coverage, red flags) | `GET /projects/{id}/analyze` |
| Export Word / CSV matrix / Markdown / JSON | `GET /projects/{id}/export?format=` |
| Progress tracking by section/status | `progress` on every project payload |
| Semantic search over corpus | `GET /search?q=` |
| Multi-team: tenants, RBAC, isolation | `core/auth.py` — 4 roles, per-tenant stores |
| Audit trail | `GET /audit` + structured JSON logs |
| Rate limiting | `RATE_LIMIT_RPM` middleware |
| Integrations (CRM/Slack/SharePoint) | API-first; everything is a REST call |

## API surface

| Area | Endpoints |
|---|---|
| Documents | `POST /documents/upload` `GET /documents` `GET /documents/{id}` `DELETE /documents/{id}` |
| Shredding | `POST /extract` (text or stored doc) |
| Library | `POST /library` `GET /library` `GET/PATCH/DELETE /library/{id}` `POST /library/match` |
| Projects | `POST /projects` `GET /projects` `GET/DELETE /projects/{id}` |
| Workflow | `POST /projects/{id}/import` `POST /projects/{id}/run` `GET /jobs/{id}` `GET /projects/{id}/analyze` `GET /projects/{id}/matrix` `GET /projects/{id}/export` |
| Questions | `POST .../questions/{id}/answer` `.../assign` `.../review` `.../promote` |
| Grounded Q&A | `POST /query` `GET /artifacts` `POST /artifacts/{id}/review` |
| Corpus | `POST /ingest` `GET /search` |
| Knowledge | `GET /knowledge/entities` `GET /knowledge/lineage/{kind}/{id}` |
| Platform | `GET /health` `GET /providers` `GET /metrics` `GET /audit` |

All list endpoints accept `limit`/`offset`. Everything is tenant-scoped.

## Switch vendors / backends (config only)

```bash
# Fully-private prod: Ollama LLM + real semantic embeddings (nomic-embed-text)
# + sqlite corpus store + durable platform state — no Postgres, no cloud.
export LLM_PROVIDER=self-hosted
export SELF_HOSTED_BASE_URL=http://localhost:11434/v1
export EMBEDDING_PROVIDER=self-hosted-embed
export EMBEDDING_BASE_URL=http://localhost:11434/v1
export EMBEDDING_MODEL=nomic-embed-text
export RETRIEVAL_BACKEND=sqlite
export SQLITE_PATH=/srv/rfpilot/corpus.db
export STATE_PATH=/srv/rfpilot/state.db
pip install openai
PYTHONPATH=. uvicorn discovery.api.app:app --port 8080
```

```bash
# Same private posture with pgvector when you outgrow ~100k chunks:
export RETRIEVAL_BACKEND=pgvector
export PG_DSN=postgresql://postgres:discovery@localhost:5432/discovery
pip install "psycopg[binary]" pgvector
```

```bash
# AWS Bedrock:
export LLM_PROVIDER=bedrock
export AWS_REGION=us-east-1
pip install boto3
```

See `config/.env.example` for every option. `docker compose up` runs it; add
`--profile pg` to also start a pgvector Postgres.

## Architecture

```
            FastAPI (auth · tenant isolation · rate limit · audit)
                         │
        ┌────────────────┼──────────────────┬───────────────┐
   Document intake   RFP shredding      Projects         Grounded Q&A
   (pdf/docx/xlsx)   (requirements)     (batch answer)   (query/artifacts)
        └────────────────┴────────┬─────┴───────────────┘
                          Grounding Pipeline
        (embed → retrieve → threshold guard → boundary policy → generate)
            │                 │                 │
   Embedding Provider   Vector Store      LLM Provider      Platform State
   ┌──────────────┐   ┌──────────────┐  ┌──────────────────┐ ┌──────────────┐
   │ local-hashing│   │ memory       │  │ local-extractive │ │ library      │
   │ openai-embed │   │ sqlite       │  │ bedrock / openai │ │ projects     │
   │ self-hosted- │   │ pgvector     │  │ anthropic        │ │ artifacts    │
   │  embed       │   │ opensearch   │  │ self-hosted      │ │ jobs         │
   └──────────────┘   └──────────────┘  └──────────────────┘ └──────────────┘
                                                  one SQLite file (STATE_PATH)
```

Every arrow crosses a **Protocol** (`providers/base.py`, `retrieval/base.py`), so
the grounding pipeline — and its trust guarantees — never change when a vendor does.

## Layout

```
discovery/
├── providers/   base.py · local.py · vendors.py (Bedrock/OpenAI/Anthropic/self-hosted) · registry.py
├── retrieval/   base.py · memory.py · sqlite_store.py · pgvector_store.py · opensearch_store.py · registry.py
├── core/        settings.py · auth.py · audit.py · grounding.py · documents.py
│                extraction.py · library.py · projects.py · ratelimit.py · persistence.py
│                entities.py · lineage.py   (knowledge map: entity index + provenance graph)
└── api/         app.py (composition root + SPA serving under /app)
ui/              React + TS SPA (vite build → ui/dist, served by the API)
scripts/demo.py · scripts/demo_rfp.py · tests/ · config/.env.example
```

## How governance is enforced

| Guarantee | Where | Behavior |
|---|---|---|
| No ungrounded answers | `core/grounding.py` | Refuses when best evidence score < threshold |
| Approved wording reused verbatim | `core/projects.py` batch | Library match ≥ `AUTOFILL_THRESHOLD` wins over generation |
| Data stays in-boundary | `core/grounding.py` + `providers/*.data_boundary` | Private tenant + external provider → refused |
| Provenance | `/query`, `/projects` responses | Every answer carries citations + `answer_source` |
| Human-in-the-loop | `.../questions/{id}/review`, `/artifacts/{id}/review` | Nothing is submitted without reviewer sign-off |
| Tenant isolation | `core/auth.py` + store `tenant` filter | One team never sees another's corpus/library/projects |
| Auditability | `core/audit.py` | Structured JSON for upload/extract/run/review/export |
| Least privilege | `core/auth.py` | Roles: admin/author/reviewer/viewer |
| Fair use | `core/ratelimit.py` | Per-key requests/minute, 429 + Retry-After |

## Adding a new vendor

Implement the `LLMProvider` (or `EmbeddingProvider`) Protocol, register a factory in
`providers/registry.py`, declare `data_boundary`. Nothing else changes — the pipeline,
API, and tests treat it like any other. `scripts/demo.py` shows a drop-in custom vendor.

## Production hardening — done vs. next steps

**Already hardened** (this release): platform state (library, projects,
artifacts, jobs) persists to a single SQLite file via `STATE_PATH` — survives
restarts, verified live. Batch auto-answer runs as a background job
(`wait=false` → poll `GET /jobs/{id}`) with per-question durable progress; a
provider/store outage flags questions `unanswered` instead of killing the run.
Real semantic embeddings run fully private via `self-hosted-embed` (Ollama
`nomic-embed-text` or any OpenAI-compatible endpoint); the offline hashing
embedder gained bigram + char-ngram features for better paraphrase tolerance.

**Still on the roadmap:**
- Federate auth with the client IdP (OIDC/SAML); map groups → roles.
- LLM-assisted shredding (a vendor call can refine categories/mandatory flags —
  the `Requirement` shape stays the same).
- LLM-enriched entity extraction — `core/entities.py` is regex/lexicon today;
  a vendor pass can add aliases + typed relations without changing the API.
- PII redaction at ingest; virus scan on uploads; signed-URL upload for >25 MB.
- Wire OpenTelemetry exporters; ship audit JSON to CloudWatch/your SIEM.
- Connectors for SharePoint/Drive/CRM import (the API surface already supports it).
- For thousands of questions per run, move the job thread to a real worker
  queue (Celery/RQ) — the job model + status endpoint already match that shape.
