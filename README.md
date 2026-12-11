# ServiceLedger

[![Tests](https://github.com/regevha/service-ledger/actions/workflows/test.yml/badge.svg)](https://github.com/regevha/service-ledger/actions/workflows/test.yml)

A document-first service ledger for a fleet of lab instruments, flow cytometers to start. Lab managers upload a scanned service report, Claude classifies which instrument and report type it is and extracts the fields, and the lab manager reviews and corrects the result before finalizing it. Finalized reports are searchable, exportable and chartable: per-instrument trends, fleet-wide analytics, and side-by-side comparison of units of the same model. Reports can also arrive by email from approved senders.

It implements the design in [`docs/service-ledger-spec.html`](docs/service-ledger-spec.html) (architecture and product spec) and [`docs/service-ledger-tdd.html`](docs/service-ledger-tdd.html) (technical design). Classification and extraction run against the real Claude API or a deterministic stub.

## Repo layout

```
backend/    FastAPI and Postgres API, background worker, Alembic migrations, tests
frontend/   React, TypeScript and Vite app, Playwright e2e tests
deploy/     Azure deployment scripts and smoke check
docs/       Spec, design docs, plan, feature docs, demo script, team process
```

Setup and run details are in [`backend/README.md`](backend/README.md), [`frontend/README.md`](frontend/README.md) and [`deploy/azure/README.md`](deploy/azure/README.md).

## Quick start

Needs Postgres, Python 3 and Node.

```bash
# 1. Backend
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # adjust DATABASE_URL etc.
alembic upgrade head
python -m app.seed_instruments && python -m app.seed_templates
uvicorn app.main:app --reload   # API docs at http://127.0.0.1:8000/docs

# 2. Worker (second terminal, same venv)
cd backend && python -m app.worker

# 3. Frontend (third terminal)
cd frontend
npm install
cp .env.example .env.local
npm run dev                     # http://localhost:5173
```

Without the worker, uploads stay at "pending". To go from the stub to live Claude, see "Live Claude" in the backend README.

## Testing

```bash
cd backend && pytest                  # real, separate Postgres test database
cd frontend && npm test               # Vitest unit tests
cd frontend && npm run test:e2e       # Playwright against a running backend
```

CI (`.github/workflows/test.yml`) runs both suites with coverage on every push to `main` and every pull request, and fails when coverage drops: backend below 95% (`backend/.coveragerc`), frontend below 88% lines or 75% branches (`frontend/package.json`). A `static-checks` job runs Ruff, mypy (the error count may not rise above `backend/mypy-baseline.txt`), a check that the models match the migrations, Oxlint, the TypeScript check, and a check that the committed frontend API types match the backend's OpenAPI schema.

Pushes and pull requests run tests in a fixed order. A scheduled run once a day (03:17 UTC, also "Run workflow" in the Actions tab) shuffles the backend tests and the e2e spec files and prints its seed; replay a failing order as described in the backend and frontend READMEs.

## Docs

- [`docs/PLAN.md`](docs/PLAN.md): the plan, with waves, migration order and decisions.
- [`docs/features/`](docs/features): per-feature product, design, API and data model docs.
- [`docs/service-ledger-demo-script.md`](docs/service-ledger-demo-script.md): a presenter's walkthrough of the app.
- [`docs/team/`](docs/team): how the agent team works (process, knowledge, environment).
- [`docs/service-ledger-tracker.html`](docs/service-ledger-tracker.html) and `docs/*-demo.html`: the build tracker and the standalone UI mockups the screens were built against.

## Deployment status

The Azure deployment is internal-only for now: ingress is internal and access is gated by one shared password (see [`deploy/azure/README.md`](deploy/azure/README.md)). Per-user sign-in (Phase 4 in [`docs/PLAN.md`](docs/PLAN.md)) is planned before it is made reachable from the internet.

## License and security

All rights reserved (see [`LICENSE`](LICENSE)). Report vulnerabilities through GitHub's private vulnerability reporting, not a public issue (see [`SECURITY.md`](SECURITY.md)).
