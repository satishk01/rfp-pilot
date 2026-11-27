# Features — RFPilot (AI RFP/RFI Response Platform)

Complete feature list, organized by capability area. Everything marked ✅ is
implemented and covered by tests (42 passing, incl. persistence + async-job
coverage). Items marked 🔜 are documented extension points (API shape already
supports them).

---

## 1. Document Ingestion ("RFP intake")

| Feature | Detail |
|---|---|
| ✅ Multi-format upload | `POST /documents/upload` — PDF, DOCX, XLSX, CSV, TXT, MD |
| ✅ Stdlib OOXML parsing | `.docx`/`.xlsx` parse with zero extra dependencies (incl. question/answer **table rows**) |
| ✅ PDF support | Via optional `pypdf` (`pip install pypdf`) |
| ✅ Smart chunking | Boundary-aware splitting (paragraph → sentence → word) with configurable overlap |
| ✅ 25 MB file limit | Matches commercial ingest limits; clear 422 errors on unsupported/corrupt files |
| ✅ Extraction preview | Upload response includes requirement count + deadlines found, immediately |
| ✅ Document lifecycle | List / get / delete documents, tenant-scoped |

## 2. RFP "Shredding" (requirement extraction)

| Feature | Detail |
|---|---|
| ✅ Question detection | `?` endings + interrogative/imperative openers ("describe", "provide", "confirm"…) |
| ✅ Requirement detection | Normative language: shall / must / required / pass-fail |
| ✅ Section tracking | `SECTION/PART/CHAPTER` headers + ALL-CAPS headings; every requirement carries its section |
| ✅ Auto-categorization | 10 categories: security, privacy, pricing, delivery, support, legal, compliance, company, technical, functional |
| ✅ Mandatory vs optional | `mandatory` flag; `Optional:`-prefix convention handled; pass/fail surfacing |
| ✅ Deadline extraction | "Response due / deadline / submit by" + date patterns |
| ✅ Table-cell shredding | Pipe-joined xlsx/docx rows analyzed per cell |
| ✅ Deduplication | Repeated boilerplate lines extracted once |
| 🔜 LLM-assisted shredding | A vendor call can refine labels — `Requirement` schema already fixed |

## 3. Answer Library (knowledge base)

| Feature | Detail |
|---|---|
| ✅ Versioned Q&A records | Every edit bumps `version`; timestamps + author tracked |
| ✅ Semantic matching | Question embedded → cosine-ranked approved answers (`POST /library/match`) |
| ✅ Status lifecycle | `draft` → `approved` → `retired`; only approved records auto-fill |
| ✅ Auto-categorization | Category assigned on create if not supplied |
| ✅ Tags + filters | Filter by category/status/tag/free-text query |
| ✅ Usage counters | `usage_count` tracks which answers actually win reuse ("content performance") |
| ✅ Full CRUD + pagination | `POST/GET/PATCH/DELETE /library` |

## 4. Project Workspace (the RFP as an object)

| Feature | Detail |
|---|---|
| ✅ Project types | `rfp`, `rfi`, `rfq`, `ddq`, `security_questionnaire`, `questionnaire` |
| ✅ Due dates | ISO-8601; drives red-flag analysis |
| ✅ Three import paths | Shred a stored upload (`document_id`), shred raw `text`, or explicit `questions` list |
| ✅ Per-question state | `pending` → `drafted`/`unanswered` → `approved`/`rejected` |
| ✅ Progress tracking | `completion_pct`, `draft_coverage_pct`, counts by status — on every payload |
| ✅ History log | Per-question audit trail of every event |

## 5. Batch Auto-Answer (flagship)

| Feature | Detail |
|---|---|
| ✅ Library-first reuse | Approved wording reused verbatim when similarity ≥ `AUTOFILL_THRESHOLD` — `answer_source: "library"` |
| ✅ Grounded generation | No strong match → grounded draft from corpus with citations — `answer_source: "generated"` |
| ✅ Unanswered flagging | Below grounding threshold → `unanswered` for SME attention (never fabricates) |
| ✅ Confidence scoring | Every answer carries a confidence value |
| ✅ Incremental/re-run | `only_pending` (default) or full re-answer |
| ✅ Manual answers | `POST .../questions/{id}/answer` — `answer_source: "manual"` |

## 6. Collaboration & Review

| Feature | Detail |
|---|---|
| ✅ SME assignment | `POST .../questions/{id}/assign` |
| ✅ Per-question review | approve/reject with optional comment; reviewer role enforced |
| ✅ Promote-to-library | Approved answers flow back into the library — next RFP auto-fills (the feedback loop) |
| ✅ RBAC | `admin` / `author` / `reviewer` / `viewer` with least-privilege privilege sets |
| ✅ Multi-tenant | Hard isolation: teams never see each other's docs, library, projects, artifacts |

## 7. Analysis & Reporting

| Feature | Detail |
|---|---|
| ✅ Compliance matrix | Section-grouped requirement traceability: status, confidence, evidence, assignee (`GET .../matrix`) |
| ✅ Open mandatory list | `mandatory_open` — the pass/fail risk list |
| ✅ Go/no-go analysis | 0–100 fit score, bid/review/likely_no_bid recommendation, category coverage, red flags |
| ✅ Red flags | Tight/passed deadline, thin mandatory coverage, weak categories |
| ✅ Tenant metrics | Docs, library size, reuse totals, project/question stats, approval rate, avg grounding (`GET /metrics`) |

## 8. Export

| Feature | Detail |
|---|---|
| ✅ CSV answer matrix | Paste-back-into-Excel format procurement expects |
| ✅ Markdown proposal | Submission-ready draft with source citations |
| ✅ Word .docx | Valid OOXML package generated with zero dependencies |
| ✅ JSON | Full structured project for integrations |

## 9. Grounded Q&A (general discovery)

| Feature | Detail |
|---|---|
| ✅ Governed query | `POST /query` — embed → retrieve → threshold guard → boundary policy → generate → cite |
| ✅ Proposed artifacts | Every answer is a proposal until a reviewer signs off (`POST /artifacts/{id}/review`) |
| ✅ Citations | doc_id + title + snippet + score on every claim |
| ✅ Semantic search | `GET /search` — direct corpus hits without generation |
| ✅ Pagination | `limit`/`offset` on all list endpoints |

## 10. Knowledge Map ("ontology-lite")

| Feature | Detail |
|---|---|
| ✅ Entity index | `GET /knowledge/entities` — certifications, regulations, security terms, platforms extracted from every upload/library record/question; click to see all linked objects |
| ✅ Answer lineage | `GET /knowledge/lineage/{kind}/{id}` — provenance graph (upload→question→answer→library) reconstructed from real state; dependency-free SVG view in the UI |
| ✅ Deterministic extraction | Lexicon + acronym/Proper-Noun regex — no model call, fully offline, tenant-scoped |
| 🔜 LLM-enriched entities | `extract_entities` hook ready for a vendor pass when a real model is configured |

## 11. Governance, Security & Ops

| Feature | Detail |
|---|---|
| ✅ No-hallucination guardrail | Refuses to answer when best evidence < `GROUNDING_THRESHOLD` |
| ✅ Data-boundary policy | `PRIVATE_ONLY_TENANTS` refused if active LLM is `external` |
| ✅ API-key auth | `key:role:tenant` triples; `AUTH_ENABLED` toggle; IdP-federable Principal shape |
| ✅ Rate limiting | Per-key req/min (`RATE_LIMIT_RPM`), 429 + Retry-After headers |
| ✅ Structured audit | JSON audit events for ingest/extract/run/review/export (`GET /audit`) |
| ✅ Health & discoverability | `GET /health`, `GET /providers` (what vendors this deployment can run) |

## 12. Pluggability (multi-vendor core)

| Capability | Options |
|---|---|
| ✅ LLM providers | `local-extractive` (offline) · `bedrock` · `openai` · `anthropic` · `self-hosted` (Ollama/vLLM, private) |
| ✅ Embedding providers | `local-hashing` (offline, bigram+char-ngram enriched) · `openai-embed` · `self-hosted-embed` (Ollama/vLLM `nomic-embed-text`, private) |
| ✅ Platform state persistence | `STATE_PATH` → one SQLite file holds library + projects + artifacts + jobs — survives restarts (in-memory when unset) |
| ✅ Async batch jobs | `POST /run {"wait": false}` → `GET /jobs/{id}` — live progress, durable mid-run, provider outages flag questions instead of aborting |
| ✅ Vector stores | `memory` (offline) · `sqlite` (persistent, single-file, exact cosine) · `pgvector` · `opensearch` |
| ✅ Data-boundary tagging | Every provider declares `private`/`external` — enforced per tenant |
| ✅ Drop-in vendors | Implement the Protocol, register one factory line — `scripts/demo.py` proves it |

## 13. Web UI (React + TypeScript)

| Feature | Detail |
|---|---|
| ✅ Full-product SPA | `ui/` — Vite + React + TS, served by the API at `/app` (single container, no separate frontend deploy) |
| ✅ Every screen covered | Dashboard · Documents (upload/shred preview) · Answer Library (+match tester) · Projects · Project detail (import/analyze/run/matrix/export, per-question assign/answer/review/promote + lineage) · Knowledge (entity map + lineage graph) · Ask & Review · Search · Audit |
| ✅ API-key auth | Login screen, key persisted (localStorage), 401 → auto-logout |
| ✅ Mobile-ready design | `ui/src/api/client.ts` + `types.ts` are fetch-only/DOM-free — port to React Native unchanged |
| ✅ CORS-configurable | `CORS_ORIGINS` env for vite dev server; prod serves same-origin |
| ✅ Clean dependency set | react + react-router only; builds to ~69 kB gzip; 0 npm vulnerabilities |

## 14. Delivery

| Feature | Detail |
|---|---|
| ✅ Fully offline default | Zero keys, zero cloud accounts, zero network calls needed |
| ✅ Docker + docker-compose | One-container run; `--profile pg` adds pgvector Postgres |
| ✅ Deterministic tests | 42 tests, all offline, all vendors behind fakes |
| ✅ End-to-end demo | `scripts/demo_rfp.py` narrates the complete workflow |
| ✅ Config-by-env | Every knob is an env var — see `config/env.example.txt` |

---

### Not included (by design, extension-ready)

- CRM/Slack/SharePoint connectors (REST surface supports wiring them externally)
- PII redaction at ingest, virus scanning on uploads
- OIDC/SAML federation — API-key auth today; map IdP groups → roles next
- Distributed worker queue (in-process job thread today; `GET /jobs/{id}` contract already matches a Celery/RQ shape)
- Native mobile app — the UI's API layer (`ui/src/api/`) is DOM-free and ports to React Native unchanged
