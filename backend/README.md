# ServiceLedger backend

FastAPI, SQLAlchemy 2.0, Alembic and PostgreSQL 16, with a background worker that reads scanned service reports. The React frontend is in `frontend/` (see its README). The interactive API reference is served at `/docs` when the API runs; this README covers running, configuring and troubleshooting the backend.

Reading a document (classify, extract, translate) uses the Claude API when `USE_LIVE_CLAUDE=true`, and a deterministic stub otherwise. The test suite always forces the stub, so it never spends a call or depends on a local `.env`.

## Layout

```
backend/
  app/
    main.py, config.py, db.py   FastAPI app, settings (every setting is an environment variable), database session
    models/, schemas/           SQLAlchemy models and Pydantic shapes
    routers/                    one file per area of the API
    services/                   business logic: classification, extraction, search, analytics, email intake, PDF safety
    worker.py, job_queue.py     the background worker and the job queue it polls
    email_poller.py             the scheduled email intake poller
    seed_*.py                   demo instruments, report templates, field aliases, and optional demo reports
    tools/                      read-only inspection commands (Claude call log, model and place lists)
  alembic/                      migrations (one per change)
  scripts/                      export_openapi.py (feeds the frontend's `npm run codegen`), read_report.py, prompt_eval.py
  tests/                        pytest against a real Postgres
```

## Running it

Needs Postgres at the URL in `.env` (copy `.env.example`).

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
python -m app.seed_instruments && python -m app.seed_templates   # demo fleet and templates; also runs at startup unless SEED_ON_STARTUP=false
uvicorn app.main:app --reload                                    # API docs at http://127.0.0.1:8000/docs
python -m app.worker                                             # second terminal: without a worker, classify and extract jobs stay pending
```

Instead of a worker that polls forever, the API can start a short run each time a job is queued: `WORKER_TRIGGER=local uvicorn app.main:app --reload`. The run drains the queue, waits `WORKER_IDLE_EXIT_SECONDS` for more and exits; `python -m app.worker --once` does one such run by hand. `WORKER_TRIGGER=azure_job` starts an Azure Container Apps job instead (see `deploy/azure/README.md`).

Optional demo data, never run at startup because it would pollute the test databases: `python -m app.seed_demo_reports` (finalized reports) and `python -m app.seed_trend_demo` (a series of reports for one instrument's trend chart).

To see how a document is read, with no database or server: `python -m scripts.read_report scan.pdf`.

## Tests and checks

```bash
pytest          # separate service_ledger_test database, USE_LIVE_CLAUDE forced to false
pytest --cov    # CI runs this; the build fails below the fail_under floor in .coveragerc (95%)
```

Locally the order is random on every run (`pytest-randomly`; the seed is on the first line of output). CI uses a fixed order on pushes and pull requests, and a daily run shuffles it and prints the seed. Replay a failing order with `pytest -p randomly --randomly-seed=<seed>`, or turn shuffling off with `-p no:randomly`. The frontend has its own Playwright suite, run from `frontend/`.

Type checking: mypy is configured in `mypy.ini` and pinned in the "Mypy" step of `.github/workflows/test.yml`. The code has known errors, so CI counts them and fails only if the count is higher than `mypy-baseline.txt`. A change that removes errors must lower that number; when you bump the mypy version, re-count in the same PR.

```bash
pip install mypy==2.4.1
grep -c ': error:' <(mypy app)
```

## Docker image

`backend/Dockerfile` builds one image for the API, the worker and the migration job. The build context is the repository root, and the frontend is built first so the image carries it:

```bash
(cd frontend && npm ci && VITE_API_BASE_URL= npm run build)     # empty value = same address as the API
docker build -f backend/Dockerfile -t service-ledger .
docker run --rm -e DATABASE_URL=... service-ledger alembic upgrade head
docker run -d -p 8000:8000 -e DATABASE_URL=... -e SHARED_PASSWORD=... -v <folder>:/data service-ledger          # API and page
docker run -d -e DATABASE_URL=... -v <folder>:/data service-ledger python -m app.worker                          # worker
```

Mount a folder at `/data` so uploads survive a restart. The API and the worker must share it, and it must be writable by user id 10001. The base image can be changed with `--build-arg BASE_IMAGE=...` (default `python:3.11-slim`, as in CI).

## Settings

Settings come from environment variables (`app/config.py` lists them all, `.env.example` the common ones). The ones you are most likely to need:

| Setting | Meaning |
| --- | --- |
| `DATABASE_URL`, `ATTACHMENT_STORAGE_DIR` | Database, and where scans are stored (`/data/attachments` in the image) |
| `USE_LIVE_CLAUDE`, `ANTHROPIC_API_KEY` | Live Claude on or off, and its key (never commit it) |
| `STUB_EXTRACT_FROM_TEXT` | Default `true`; stub mode only. Extraction reads the PDF's own text instead of inventing values. `false` gives made-up values for any file, which the tests and Playwright use |
| `SHARED_PASSWORD` | One password in front of everything (HTTP Basic, any user name). At least 12 characters or the app refuses to start; empty means none, as in development. `/health` stays open. It keeps strangers out; it does not identify people and has no lockout |
| `FRONTEND_DIST_DIR` | Folder with the built page; the image sets it. The API then serves the page at `/` |
| `SEED_ON_STARTUP` | Default `true`; Azure sets `false` so deleted templates stay deleted |
| `WORKER_TRIGGER`, `WORKER_IDLE_EXIT_SECONDS` | How the worker is started (`none`, `local`, `azure_job`) and how long a run waits for more work |
| `ALWAYS_ON_WORKER_WARN_HOURS` | Default 24; with the always-on worker, Admin shows a red notice after this many hours (`GET /admin/worker-status`) |
| `DAILY_JOB_CAP` | Claude jobs per day (default 60) |
| `ANTHROPIC_TIMEOUT_SECONDS`, `ANTHROPIC_MAX_RETRIES` | Budget for each Claude call |
| `MAX_PDF_UPLOAD_BYTES`, `MAX_IMAGE_UPLOAD_BYTES` | Upload size limits; only PDFs and PNG, JPEG, GIF or WebP images are accepted, decided from the file's own bytes |

## Live Claude

Classification and extraction run through `app/services/classification.py` and `app/services/extraction.py`, which pick the live or stub path from `settings.use_live_claude`. The live path sends the PDF as a native `document` block and forces tool use, so answers come back as structured JSON. The extraction tool schema is deliberately flat (`<field>` and `<field>__confidence` at the top level), because a nested per-field object was repeatedly collapsed by the model. Prompts live in `classification_prompt.py` and `extraction_prompt.py`; keep customer contact, billing and contract details out of field values, and check any prompt change against real documents (kept outside the repository).

Failures (bad key, timeout, rate limit, unexpected shape) become `ClassificationError` or `ExtractionError` with a readable message, and the job is recorded as `failed` with its `error_message`.

**Confirm the live path ran.** `USE_LIVE_CLAUDE=true` is easy to get wrong: environment variables set in the shell win over `.env`, and Playwright's config hardcodes `false`. A real run shows the `HTTP Request: POST https://api.anthropic.com/v1/messages "HTTP/1.1 200 OK"` log line and a call-timing line with integer `input_tokens` and `output_tokens` (`?` under the stub). The strongest check is a different decision from the stub's on a file the stub always routes the same way.

## Troubleshooting

- **Trace log (always on).** One line per event on the console, in the form `time level role [req=<request id> job=<job id>] logger: message`. Every response carries `X-Request-ID`; a 500 shows "(reference <id>)" so a tester can quote it. `LOG_LEVEL` sets the level (default INFO).
- **View prompts (off by default).** `VIEW_PROMPTS=true` on the API and the worker makes the intake screen show each live prompt before it is sent; Send makes the call, Cancel fails the job. Nothing reaches Anthropic until Send.
- **Claude debug log (off by default).** `DEBUG_CLAUDE_LOG=light` (or `deep`, which adds the prompt text) records each call as a JSON line under `<attachments folder>/../debug-claude/`. It holds service-report data, so treat the folder like the database and switch it off afterwards. Files older than `DEBUG_CLAUDE_LOG_DAYS` (default 7) are deleted. Read it with `python -m app.tools.show_claude_log [--report ID] [--job ID] [--errors] [--last N]`.
- **Prompt test set.** `python -m scripts.prompt_eval CASES_DIR` replays real documents through the live prompts and scores them against `<name>.expected.json` files (format: `scripts/prompt_eval_example.json`). Keep `CASES_DIR` outside the repository. `--dry-run` prints a hash of each prompt with no call, to confirm a prompt edit really changed it.
- **Read-only listings.** `python -m app.tools.list_instrument_models` and `python -m app.tools.list_places` show the records and look-alike names.

## Email intake and PDF safety

Email PDFs are checked and read in a sandboxed child process (`app/services/pdf_sandbox.py`) with an empty environment and CPU, memory, file and time limits; any failure refuses the file. Linux only (WSL, CI, Azure). The `PDF_SANDBOX_*` settings are in `app/config.py`, and the details are in `docs/features/email-intake/ATTACHMENT_SECURITY.md`. For the folder inbox, the Gmail account and the poller, see the [email intake demo](../docs/features/email-intake/DEMO.md). The Azure setup is in `deploy/azure/README.md`.
