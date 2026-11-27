# Step-by-Step — Configure & Run RFPilot

Three deployment paths, pick one:

- **Option A — Run locally** (Windows/macOS dev machine, no Docker)
- **Option B — Linux/Ubuntu instance** (VM/bare metal, e.g. EC2/on-prem)
- **Option C — Docker / docker-compose** (any host with Docker)

All three end at the same API on `http://localhost:8080` with docs at `/docs`.
Every option can run **fully offline** (defaults) or wired to real vendors.

---

## Before you start: the two decisions

Everything is config — decide these first, the steps below fill them in.

| Decision | Options | Default (offline) |
|---|---|---|
| **LLM provider** (`LLM_PROVIDER`) | `local-extractive` · `bedrock` · `openai` · `anthropic` · `self-hosted` (Ollama/vLLM) | `local-extractive` |
| **Embedding provider** (`EMBEDDING_PROVIDER`) | `local-hashing` · `openai-embed` · `self-hosted-embed` (Ollama/vLLM, private) | `local-hashing` |
| **Vector store** (`RETRIEVAL_BACKEND`) | `memory` · `sqlite` · `pgvector` · `opensearch` | `memory` |
| **Platform state** (`STATE_PATH`) | file path — persists library, projects, artifacts, jobs | *(empty = in-memory)* |

Recommended real-world profiles:

```
Dev / eval          : local-extractive + local-hashing + memory   (zero deps)
Local private prod  : self-hosted + self-hosted-embed (Ollama) + sqlite + STATE_PATH
                      (no cloud, real semantic match, fully durable)
Cloud prod (AWS)    : bedrock + openai-embed + pgvector            (managed, scalable)
```

The `sqlite` backend is the sweet spot for "local but durable": a single
`discovery.db` file, **exact** cosine scoring (no quality loss vs. memory),
survives restarts. Use `pgvector` when you outgrow ~100k chunks per tenant.

---

## Option A — Run locally

**Prereqs:** Python 3.11+ (`python --version`), pip.

```bash
# 1. Clone / enter the repo
cd discovery-platform

# 2. Virtual environment
python -m venv .venv
# Windows (Git Bash):   source .venv/Scripts/activate
# Windows (PowerShell): .venv\Scripts\Activate.ps1
# macOS/Linux:          source .venv/bin/activate

# 3. Dependencies (offline defaults need nothing else)
pip install -r requirements.txt

# 4. Optional: PDF support + real vendor SDKs (install only what you use)
pip install pypdf                      # PDF upload parsing
# pip install openai anthropic boto3 "psycopg[binary]" pgvector opensearch-py

# 5. Configure (defaults are fine for a first run)
cp config/env.example.txt .env         # edit if you want non-defaults
export PYTHONPATH=.                    # Windows PowerShell: $env:PYTHONPATH="."

# 6. Build the React UI (serves at /app — needs Node 18+)
cd ui && npm install && npm run build && cd ..

# 7. Run
uvicorn discovery.api.app:app --port 8080
```

Verify:

```bash
curl http://localhost:8080/health
# {"status":"ok","version":"2.0.0","llm_provider":"local-extractive",...}
# Web UI: http://localhost:8080/app  (sign in with API key, default: dev-key)
```

> **UI dev mode (hot reload):** `cd ui && VITE_API_URL=http://localhost:8080 npm run dev`
> → http://localhost:5173 — the backend already allows CORS via `CORS_ORIGINS`.

Run the full offline workflow demo + tests:

```bash
python scripts/demo_rfp.py     # narrated end-to-end RFP run
python -m pytest -q            # 42 tests
python scripts/e2e_ui.py       # real-browser click-through (Playwright, needs server running)
```

**Windows note:** use `python -m uvicorn` if `uvicorn` isn't on PATH, and set
env vars with `$env:NAME="value"` (PowerShell) or `set NAME=value` (cmd).

---

## Option B — Linux / Ubuntu instance

Tested path for Ubuntu 22.04/24.04 (works on Debian/RHEL-family with `yum`/`dnf`).

### B1. System prep

```bash
sudo apt update && sudo apt install -y python3.12 python3.12-venv python3-pip git curl
```

### B2. Deploy the app

```bash
git clone <your-repo-url> discovery-platform && cd discovery-platform
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install pypdf                       # optional: PDF parsing
cp config/env.example.txt .env

# Build the web UI (Node 18+:  sudo apt install -y nodejs npm)
cd ui && npm install && npm run build && cd ..
```

### B3. Configure

Edit `.env` (see full table below). Minimal production-ish local setup — a
private Ollama model + durable sqlite store, no cloud dependencies:

```bash
export $(grep -v '^#' .env | xargs)    # or set vars individually
export LLM_PROVIDER=self-hosted
export SELF_HOSTED_BASE_URL=http://localhost:11434/v1
export EMBEDDING_PROVIDER=self-hosted-embed
export EMBEDDING_BASE_URL=http://localhost:11434/v1
export EMBEDDING_MODEL=nomic-embed-text
export RETRIEVAL_BACKEND=sqlite
export SQLITE_PATH=/srv/rfpilot/corpus.db
export STATE_PATH=/srv/rfpilot/state.db
export API_KEYS="team1-admin:admin:team1,team1-viewer:viewer:team1,team2-admin:admin:team2"
export AUTH_ENABLED=true
export RATE_LIMIT_RPM=240
```

### B4. (Optional) Ollama for a private LLM

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull llama3.1                    # chat model (LLM_PROVIDER=self-hosted)
ollama pull nomic-embed-text            # embeddings (EMBEDDING_PROVIDER=self-hosted-embed)
pip install openai                      # self-hosted providers talk OpenAI-compatible API
```

### B5. (Optional) Postgres + pgvector instead of sqlite

```bash
sudo apt install -y postgresql postgresql-16-pgvector   # or the pgvector image in Option C
sudo -u postgres psql -c "CREATE USER discovery WITH PASSWORD 'discovery'; CREATE DATABASE discovery OWNER discovery;"
pip install "psycopg[binary]" pgvector
export RETRIEVAL_BACKEND=pgvector
export PG_DSN=postgresql://discovery:discovery@localhost:5432/discovery
```

### B6. Run (dev) — then as a service (prod)

```bash
export PYTHONPATH=.
uvicorn discovery.api.app:app --host 0.0.0.0 --port 8080
```

Production: systemd unit `/etc/systemd/system/discovery.service`:

```ini
[Unit]
Description=RFPilot — AI RFP/RFI Response Platform
After=network.target

[Service]
WorkingDirectory=/srv/discovery/discovery-platform
EnvironmentFile=/srv/discovery/discovery-platform/.env
Environment=PYTHONPATH=/srv/discovery/discovery-platform
ExecStart=/srv/discovery/discovery-platform/.venv/bin/uvicorn discovery.api.app:app --host 0.0.0.0 --port 8080 --workers 2
Restart=always
User=discovery

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now discovery
journalctl -u discovery -f            # logs
```

### B7. (Optional) Nginx + TLS in front

```nginx
server {
    listen 443 ssl;
    server_name discovery.example.com;
    ssl_certificate     /etc/letsencrypt/live/discovery.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/discovery.example.com/privkey.pem;
    client_max_body_size 30m;                       # RFP uploads up to 25 MB
    location / { proxy_pass http://127.0.0.1:8080; proxy_set_header Host $host; }
}
```

---

## Option C — Docker / docker-compose

**Prereqs:** Docker Desktop (Windows/macOS) or `docker` + `docker compose` plugin (Linux).

### C1. Single container (offline defaults)

```bash
docker build -t discovery-platform .
docker run -p 8080:8000 discovery-platform
# http://localhost:8080/health   (container listens on 8000, mapped to 8080)
# http://localhost:8080/app      React UI — bundled in the image (multi-stage build)
```

The Dockerfile builds the SPA in a Node stage and serves it from the Python
image — no separate frontend container needed.

### C2. docker-compose — app only

```bash
docker compose up --build
```

### C3. docker-compose — app + pgvector Postgres

```bash
RETRIEVAL_BACKEND=pgvector \
PG_DSN=postgresql://postgres:discovery@postgres:5432/discovery \
docker compose --profile pg up --build
```

The `postgres` service (pgvector/pgvector:pg16) starts automatically under the
`pg` profile; the app creates its schema on first boot.

### C4. Common container overrides

```bash
# Private Ollama model on the host (Windows/macOS):
docker run -p 8080:8000 \
  -e LLM_PROVIDER=self-hosted \
  -e SELF_HOSTED_BASE_URL=http://host.docker.internal:11434/v1 \
  -e EMBEDDING_PROVIDER=self-hosted-embed \
  -e EMBEDDING_BASE_URL=http://host.docker.internal:11434/v1 \
  -e EMBEDDING_MODEL=nomic-embed-text \
  -e RETRIEVAL_BACKEND=sqlite -e SQLITE_PATH=/data/corpus.db \
  -v rfpilot-data:/data \
  discovery-platform

# Multi-team keys:
docker run -p 8080:8000 \
  -e API_KEYS="sales:admin:sales,legal:reviewer:legal,bid:author:sales" \
  discovery-platform
```

`-v discovery-data:/data` persists the sqlite store across container restarts.
For `memory` (default) no volume is needed — but data is lost on restart.

---

## Configuration reference

| Var | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER` | `local-extractive` | `local-extractive`/`bedrock`/`openai`/`anthropic`/`self-hosted` |
| `EMBEDDING_PROVIDER` | `local-hashing` | `local-hashing`/`openai-embed`/`self-hosted-embed` |
| `EMBEDDING_BASE_URL` / `EMBEDDING_MODEL` | — | Endpoint + model for self-hosted-embed (e.g. `http://localhost:11434/v1`, `nomic-embed-text`) |
| `STATE_PATH` | *(empty)* | SQLite file for library/projects/artifacts/jobs — empty = in-memory |
| `RETRIEVAL_BACKEND` | `memory` | `memory`/`sqlite`/`pgvector`/`opensearch` |
| `SQLITE_PATH` | `discovery.db` | File path for the sqlite backend |
| `PG_DSN` | — | Postgres DSN for pgvector |
| `OPENSEARCH_HOSTS` | — | Comma-separated hosts |
| `EMBEDDING_DIM` | `256` | Vector dimension (match your embedder: openai-embed=1536) |
| `GROUNDING_THRESHOLD` | `0.15` | Min evidence score to answer (raise = stricter, refuses more) |
| `AUTOFILL_THRESHOLD` | `0.55` | Min similarity to reuse a library answer verbatim |
| `TOP_K` | `5` | Evidence chunks retrieved per question |
| `CHUNK_CHARS` / `CHUNK_OVERLAP` | `1200` / `150` | Upload chunking |
| `API_KEYS` | `dev-key:admin:default` | `key:role:tenant` triples, comma-separated |
| `AUTH_ENABLED` | `true` | Set `false` only for local sandboxing |
| `PRIVATE_ONLY_TENANTS` | — | Tenants refused if active LLM is `external` |
| `RATE_LIMIT_RPM` | `240` | Requests/min per API key (0 = off) |
| `UI_STATIC_DIR` | `ui/dist` | Built React SPA directory — served at `/app` when present |
| `CORS_ORIGINS` | `*` | Allowed origins for the SPA dev server (same-origin in prod) |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `AWS_REGION` / `SELF_HOSTED_BASE_URL` | — | Vendor creds, only for the providers you enable |

Roles: `admin` (everything incl. delete) · `author` (ingest/query/read) ·
`reviewer` (query/review/read) · `viewer` (query/read).

---

## First-run smoke test (any option)

```bash
KEY="X-API-Key: dev-key"; B=http://localhost:8080

# 1. Seed the answer library
curl -X POST $B/library -H "$KEY" -H "Content-Type: application/json" \
  -d '{"question":"Do you support SSO?","answer":"Yes — SAML 2.0 and OIDC."}'

# 2. Upload an RFP
curl -F "file=@/path/to/rfp.docx" -H "$KEY" $B/documents/upload
#   -> note upload_id in the response

# 3. Create + populate the project
curl -X POST $B/projects -H "$KEY" -H "Content-Type: application/json" \
  -d '{"name":"Acme RFP","kind":"rfp","due_date":"2027-01-30T00:00:00Z"}'
curl -X POST $B/projects/<pid>/import -H "$KEY" -H "Content-Type: application/json" \
  -d '{"document_id":"<upload_id>"}'

# 4. Analyze, auto-answer, review, export
curl $B/projects/<pid>/analyze -H "$KEY"
curl -X POST $B/projects/<pid>/run -H "$KEY" -H "Content-Type: application/json" -d '{}'
curl "$B/projects/<pid>/export?format=docx" -H "$KEY" -o answers.docx
```

Expected: `analyze` returns a fit score + red flags; `run` returns
`answered_library` / `answered_generated` / `unanswered` counts; the export is
a valid Word file.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `401 Missing X-API-Key` | Send `-H "X-API-Key: dev-key"` (or your configured key) |
| `403 lacks privilege` | Role too low — e.g. `viewer` can't ingest/review |
| `422 Could not decode file` | Unsupported format — use pdf/docx/xlsx/csv/txt |
| `PDF support requires pypdf` | `pip install pypdf` (optional dep) |
| `Unknown LLM provider` | Typo in `LLM_PROVIDER` — see `GET /providers` for valid names |
| `boto3 not installed` | Install the SDK for the provider you selected |
| `grounded: false` on good questions | Corpus lacks matching content, or lower `GROUNDING_THRESHOLD` |
| Library matches look weak | Offline hashing embedder is lexical — use `self-hosted-embed` (Ollama `nomic-embed-text`, private) or `openai-embed` for true semantic matching |
| Everything gone after restart | `STATE_PATH` was empty — set `STATE_PATH=/srv/rfpilot/state.db` (and `RETRIEVAL_BACKEND=sqlite` for the corpus) |
| Data gone after restart | `memory` backend — switch to `RETRIEVAL_BACKEND=sqlite` |
