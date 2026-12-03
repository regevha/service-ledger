# Local development with Codex

This is an experimental, single-user development setup. The web application,
PostgreSQL and attachments run locally. Codex sends document images and prompts
to OpenAI; this is not offline inference. Use only documents you are authorized
to send. Do not expose this development server to a network.

## Prerequisites

- Python, Node.js and Docker Desktop with its Linux engine running.
- The Codex CLI installed and signed in to a ChatGPT account with Codex access.
  Its account usage limits apply. No Anthropic key is needed in this mode.

From PowerShell at the repository root, create a local database (the password
below is a development-only value and the port is bound to loopback):

```powershell
docker run -d --name serviceledger-local-db `
  -e POSTGRES_USER=service_ledger -e POSTGRES_PASSWORD=service_ledger_dev `
  -e POSTGRES_DB=service_ledger -p 127.0.0.1:54329:5432 `
  -v serviceledger-local-pgdata:/var/lib/postgresql/data postgres:16
```

If the container already exists, use `docker start serviceledger-local-db`.
The named volume retains data when the container stops.

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
@'
DATABASE_URL=postgresql+psycopg2://service_ledger:service_ledger_dev@localhost:54329/service_ledger
USE_LIVE_CLAUDE=true
USE_LOCAL_CODEX=true
SEARCH_MODEL_ENABLED=true
'@ | Set-Content -Encoding utf8 .env
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.seed_instruments
.\.venv\Scripts\python.exe -m app.seed_templates
```

Start each of these in a separate PowerShell window:

```powershell
# Window 1: from backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# Window 2: from backend
.\.venv\Scripts\python.exe -m app.worker

# Window 3: from frontend
npm ci
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open http://127.0.0.1:5173. Stop the three processes with Ctrl+C and, if desired,
stop the database with `docker stop serviceledger-local-db` (data is retained).

The current implementation renders PDF pages to temporary images (up to 20
pages), runs `codex exec` with an ephemeral session, and normally deletes the
temporary files afterwards. Classification, extraction and translation use this adapter;
model-backed search uses `gpt-6-luna` by default. Document classification,
extraction and translation use `gpt-6.1-terra` by default. The
`CODEX_SEARCH_MODEL` and `CODEX_DOCUMENT_MODEL` settings can override these.
Search questions and available model,
place and field names can be sent to OpenAI. Results require human review. Codex
timeouts, invalid JSON, missing required top-level fields or missing sign-in
fail the job instead of silently using fabricated data. This is not full schema
validation. The existing application still refers to the
live provider as Claude in parts of its UI and logs. This path is for local
experiments, not a supported multi-user deployment or an accuracy guarantee.

Tests use a separate database and must never point at the development database:

```powershell
docker exec serviceledger-local-db createdb -U service_ledger service_ledger_local_test
cd backend
$env:DATABASE_URL='postgresql+psycopg2://service_ledger:service_ledger_dev@127.0.0.1:54329/service_ledger_local_test'
.\.venv\Scripts\python.exe -m pytest -p no:randomly
```

The test fixture creates and drops tables in the test database. Create that
database only once; subsequent test runs can reuse it.

## Admin provider picker (single-user, loopback-only)

For the local demo, set `LOCAL_MODEL_PROVIDER_FILE` to the same absolute path
outside the checkout in both the API and the report worker. Use a new path for a
fresh demo. Run both processes on the host that has the signed-in Codex CLI; only
PostgreSQL needs a container. The file stores one provider ID, never a token.
Until you choose a provider, document model calls fail rather than falling back.

Open **Admin → Model provider**, select one available provider, and save.
Availability checks run when the screen opens and can be repeated with
**Refresh status**. The Codex check verifies CLI sign-in, not remaining quota.
Claude API checks access to the configured model without sending a report or
prompt. Continue configuring the Claude key outside the application. A Claude
CLI installation is listed for information only. The picker does not enable
remote changes or alter deployed settings when the opt-in variable is absent.

## Local model picker release checks

Do not merge the combined provider-picker and model-picker feature into main until both Claude paths have been verified separately:

- [ ] Claude API: select a supported non-premium model, run a synthetic report, and confirm the actual response model ID matches the selection. Switch settings and verify there is no silent fallback on a rejected model or invalid credentials.
- [ ] Claude Code CLI: implement an authorized report-processing path first. Detection alone is not support. Then repeat the live synthetic report and selected-model checks against the CLI, with no credential copying, premium model use, or automatic fallback.

For Codex CLI, use an image-capable low-cost model at Standard speed and compare the actual CLI model metadata with the selection. Never use production reports as merge-test fixtures.
