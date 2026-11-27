# RFPilot — Ready Reckoner

The field guide for every feature: **what it does, where it lives in the UI, the
API call, and the gotchas**. Watch `docs/rfpilot-demo.webm` for the narrated
walkthrough of the same flow.

Access: `http://<host>:8080/app` — sign in with your API key (`dev-key` in the
default dev config). Every call below uses `-H "X-API-Key: dev-key"`.

---

## 0. The mental model (30 seconds)

```
Corpus (docs you upload) ──┐
                          ├─> Grounded drafts (never ungrounded)
Answer Library (approved) ─┘
         ▲                                          │
         └──────── promote approved answers ────────┘
                          ▼
   Project = one RFP → Questions → Batch auto-answer → SME review → Export
```

- **Corpus** = evidence the AI may cite. **Library** = wording it may *reuse verbatim*.
- Nothing ships without a human approve — that's the governance guarantee.

---

## 1. Sign in

| | |
|---|---|
| UI | `/app` → enter API key |
| API | every request sends `X-API-Key: <key>` |
| Key format | `key:role:tenant` configured via `API_KEYS` env |

**Gotcha:** keys bind role + tenant. `admin`/`author`/`reviewer`/`viewer` — viewers
see everything, touch nothing. A 401 anywhere = wrong key; 403 = right key, wrong role.

---

## 2. Dashboard

Tenant health at a glance: document/library/project/artifact counts, approval
rate, the **active LLM + embedder + vector store**, and the **data boundary**
(`private`/`external`). Use it to confirm which vendors are live before a demo.

`GET /health` · `GET /providers` · `GET /metrics`

---

## 3. Documents — ingest + shred on upload

| | |
|---|---|
| UI | **Documents** → choose file → *Upload & index* |
| API | `POST /documents/upload` (multipart `file`) |
| Formats | PDF · DOCX · XLSX · CSV · TXT/MD |

Upload parses, **chunks**, embeds, and immediately shows a **shredding preview**
(requirements found, deadline detected). The `upload_id` in the response is what
you feed to project import.

```bash
curl -F "file=@acme-rfp.docx" -H "X-API-Key: dev-key" \
     localhost:8080/documents/upload
```

- `GET /documents` lists chunks (`metadata.parent` = upload_id)
- `DELETE /documents/{doc_id}` removes a chunk (admin)
- `POST /extract` re-shreds text or a stored doc without a project

**Gotcha:** garbage/binary files → `422`. PDF needs `pypdf` (in requirements).
Chunks are evidence; the *parent upload* is what import consumes.

---

## 4. Answer Library — the compounding asset

| | |
|---|---|
| UI | **Answer Library** → add/edit/delete + **Match tester** |
| API | `POST /library` · `GET /library` · `PATCH/DELETE /library/{id}` · `POST /library/match` |

Versioned approved Q&A. Only `status=approved` records auto-fill. Edits bump
`version` and re-embed the question. `usage_count` shows which answers win.

- **Match tester** = dry-run: paste a question, see match scores and whether it
  crosses `AUTOFILL_THRESHOLD` (0.55 default) → `would_autofill: true`.
- Category auto-assigns from the question text if left blank.

**Gotcha:** matching is embedding-based. `local-hashing` is lexical — for real
paraphrase matching set `EMBEDDING_PROVIDER=self-hosted-embed` (Ollama
`nomic-embed-text`) or `openai-embed`.

---

## 5. Projects — the RFP workspace

| | |
|---|---|
| UI | **Projects** → *Create project* → open it |
| API | `POST /projects` `{name, kind, due_date}` · `GET /projects` · `GET/DELETE /projects/{id}` |

`kind`: `rfp | rfi | rfq | ddq | security_questionnaire | questionnaire`.
The project header always shows `draft_coverage_pct` + `completion_pct`.

### 5a. Import questions (3 ways)

`POST /projects/{id}/import` with **one** of:
- `{"document_id": "<upload_id>"}` — shred the uploaded RFP *(the standard path)*
- `{"text": "…"}` — paste raw RFP text
- `{"questions": ["q1", "q2"]}` — explicit list

Result: questions sectioned, categorized, mandatory-flagged. All-empty input → `422`.

### 5b. Go/No-Go analysis

`GET /projects/{id}/analyze` — fit score 0–100, library coverage per category,
mandatory coverage, deadline countdown, red flags → `bid | review | likely_no_bid`.
**Run this before the batch** — it's the bid/no-bid signal.

### 5c. Batch auto-answer

`POST /projects/{id}/run` `{"only_pending": true, "wait": true}`

Per question: **library match ≥ threshold → verbatim reuse** (`answer_source:
"library"`), else **grounded generation** (`"generated"`), else `unanswered`.

- `wait:false` → background job: `{"job_id": …}` → poll `GET /jobs/{id}` for
  live `processed` count + `progress`. Use for large questionnaires.
- `only_pending:false` re-answers everything (incl. drafted/approved).
- A provider/store outage flags the question `unanswered` (event `provider_error`)
  — the batch keeps going; rerun later to retry.

### 5d. Per-question actions (the drill-down)

| Button | API | Effect |
|---|---|---|
| Open | — | answer, citations, confidence, history |
| Assign | `POST .../questions/{id}/assign` | route to SME |
| Save answer | `POST .../questions/{id}/answer` | manual/`answer_source:"manual"` |
| Approve / Reject | `POST .../questions/{id}/review` | reviewer sign-off |
| **Promote → library** | `POST .../questions/{id}/promote` | approved answer becomes library record — *the feedback loop* |

### 5e. Compliance matrix

`GET /projects/{id}/matrix` — sectioned traceability: every requirement, status,
confidence, citation count, owner + `mandatory_open` list. The proposal-manager view.

### 5f. Export

`GET /projects/{id}/export?format=` `json | csv | markdown | docx`
CSV = answer matrix (paste into the customer's sheet); DOCX = submission draft.

---

## 6. Ask & Review — grounded Q&A

| | |
|---|---|
| UI | **Ask / Review** → type question → citations → Approve/Reject |
| API | `POST /query` · `GET /artifacts` · `POST /artifacts/{id}/review` |

Ad-hoc questions answered **only** from your corpus with citations + grounding
score. Below `GROUNDING_THRESHOLD` (0.15) → honest refusal, no hallucination.
Every answer becomes an **artifact** a reviewer signs off.

**Gotcha:** "no sufficiently relevant evidence" is a feature — ingest better
docs or lower the threshold, don't fight it.

---

## 7. Search

`GET /search?q=&top_k=` — semantic retrieval over the tenant corpus with score
bars. Quick "do we have anything on X?" check before answering manually.

---

## 8. Knowledge — entity map + answer lineage

The "ontology-lite" layer: derived automatically, nothing to maintain.

### 8a. Entity index

| | |
|---|---|
| UI | **Knowledge** (sidebar) — ranked table: entity · mentions · docs · library · questions |
| API | `GET /knowledge/entities` |
| What it is | Every upload, library record, and question is scanned for named things — certifications (**SOC 2, ISO 27001, FedRAMP**), regulations (**GDPR, HIPAA, CJIS**), security terms (**SSO, SAML, MFA, AES-256**), platforms (**AWS, Azure, Okta**), plus ALL-CAPS acronyms and capitalized names found in your text. |
| Use it for | "What do we know about GDPR?" → click the row → linked docs, library answers, and project questions, each with a **lineage →** jump. |

Extraction is deterministic (lexicon + regex — no LLM needed, works fully
offline). New entities appear automatically on the next upload/library write.

### 8b. Answer lineage

| | |
|---|---|
| UI | click **lineage →** next to any entity hit, or **Lineage** inside a question drill-down — an SVG provenance graph |
| API | `GET /knowledge/lineage/{kind}/{id}` where kind = `question` `library` `document` `project` `upload` `artifact` |
| Shows | the full chain: `upload →shredded_to→ question`, `document →evidence_for→ question`, `question →promoted_to→ library`, `library →auto_filled→ question`, project/assignee/reviewer nodes |
| Use it for | auditing a generated answer before it ships — *which document produced it, which record auto-filled it, who approved it.* |

Every edge is reconstructed from real platform state (history, citations,
links) — if it isn't in the graph, it didn't happen.

---

## 9. Audit

`GET /audit` — structured log of every event: upload, extract, import, run,
assign, review, promote, export — with actor + tenant + timestamp. Compliance
evidence; also your "who approved this?" answer.

---

## 10. Multi-team use

Each API key carries a **tenant**; every store filters by it. Teams get separate
keys (`sales:admin:sales`, `legal:reviewer:legal`) — corpora, libraries,
projects, jobs never cross.

`PRIVATE_ONLY_TENANTS=tenant-x` → that tenant is refused if the active LLM is
`external` (must run `self-hosted`/`local-extractive`).

---

## 11. Persistence & ops cheatsheet

| Need | Setting |
|---|---|
| Durable state | `STATE_PATH=/data/rfpilot-state.db` (library+projects+artifacts+jobs) |
| Durable corpus (no Postgres) | `RETRIEVAL_BACKEND=sqlite` `SQLITE_PATH=…` |
| Corpus at scale | `RETRIEVAL_BACKEND=pgvector` + `PG_DSN=…` |
| Real semantic match, private | `EMBEDDING_PROVIDER=self-hosted-embed` + Ollama `nomic-embed-text` |
| Private LLM | `LLM_PROVIDER=self-hosted` + Ollama |
| Batch progress | `wait:false` on `/run`, poll `/jobs/{id}` |
| Fair use | `RATE_LIMIT_RPM=240` (per key; 0 = off) |

**Restart behavior:** with `STATE_PATH` set, everything survives. A job caught
`running` across a restart reports `interrupted` — rerun the batch with
`only_pending:true` to resume where it left off.

---

## Common workflow (the 5-minute version)

1. Documents → upload the RFP → note it shredded N requirements.
2. Projects → create → import via `document_id` (the upload_id).
3. Go/No-Go → read fit score + red flags.
4. Run auto-answer → watch library hits fill in verbatim.
5. Open each `unanswered`/low-confidence question → assign SME → manual answer.
6. Approve everything → promote the good answers → export DOCX + CSV.

That's one full loop. The library is now smarter for the next RFP.
