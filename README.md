# ServiceLedger

[![Tests](https://github.com/regevha/service-ledger/actions/workflows/test.yml/badge.svg)](https://github.com/regevha/service-ledger/actions/workflows/test.yml)

ServiceLedger helps lab managers track service visits across a fleet of
instruments. Start on **Home** or **New report** to upload PDFs, group photos
into reports or add an HTML report individually. The app identifies the
instrument and visit type, then reads the fields for the selected template.

Check the proposed values against the original document. Draft corrections
save automatically. You decide when to finalize each report and whether to
continue to the next one. Finalized reports support search, export, trends
and comparisons across instruments.

This repo is a real, running implementation of the design in
[`docs/service-ledger-spec.html`](docs/service-ledger-spec.html) (SL-ARCH-001,
the architecture spec) and [`docs/service-ledger-tdd.html`](docs/service-ledger-tdd.html)
(SL-TDD-001, the technical design doc) — not a prototype of it. Real FastAPI
+ Postgres backend, real Alembic migrations, a real background worker, a
real React frontend, and both a deterministic stub and a live path against
the real Claude API for classification/extraction.

## Repo layout

```
backend/    FastAPI + Postgres API, background worker, Alembic migrations, tests
frontend/   React + TypeScript + Vite app, Playwright e2e tests
docs/       Architecture spec, technical design doc, build tracker, demo script + demo HTML mockups
```

Each half has its own README with full setup and run instructions:

- [`backend/README.md`](backend/README.md) — what's in the backend, running the
  API + worker, the document-first flow end to end, template management,
  swapping in the real Claude API, and known gaps.
- [`frontend/README.md`](frontend/README.md) — the app, regenerating API types
  from the backend's OpenAPI schema, and the Playwright e2e/live-smoke suites.

## Quick start

Requires Postgres, Python 3, and Node.

```bash
# 1. Backend
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # adjust DATABASE_URL etc. for your setup
alembic upgrade head
python -m app.seed_instruments
python -m app.seed_templates
uvicorn app.main:app --reload   # → http://127.0.0.1:8000/docs

# 2. Background worker (second terminal, same venv)
cd backend && python -m app.worker

# 3. Frontend (third terminal)
cd frontend
npm install
cp .env.example .env.local
npm run dev                     # → http://localhost:5173
```

Without the worker running, uploads stay stuck at "pending" — nothing else
calls `classify()`/`extract()`. See `backend/README.md`'s "Running it"
section for seeding optional demo/trend data, and "Swapping in the real
Claude API" for going from the deterministic stub to a live model.

## Testing

```bash
# Backend — tests against a real (separate) Postgres test database
cd backend && pytest

# Frontend — Vitest unit tests
cd frontend && npm test

# Frontend — Playwright specs against a running backend
cd frontend && npm run test:e2e
```

Both suites also run in CI (`.github/workflows/test.yml`) against a fresh
`postgres:16` service container on every push to `main` and every pull
request — see the badge at the top of this file. CI runs them with coverage
(`pytest --cov`, `npm run test:e2e:coverage`) and **fails when coverage drops**:
backend below 95% (`backend/.coveragerc`), frontend below 88% lines or 70%
branches (`frontend/package.json`). Raise those floors when coverage improves.

A separate `static-checks` job runs on the same triggers: Ruff (backend lint),
mypy (the error count may not rise above the baseline in
`backend/mypy-baseline.txt`), a check that the models match the migrations,
Oxlint, the TypeScript type-check (`tsc -b`), the Vitest unit tests, and a
check that the committed frontend API types match the backend's OpenAPI schema
(API-schema drift). For the local commands see
[`backend/README.md`](backend/README.md) and [`frontend/README.md`](frontend/README.md).

**Test order is shuffled once a day, not on every push.** Pushes and pull
requests run the tests in the fixed order. A scheduled CI run once a day
(03:17 UTC; also "Run workflow" in the Actions tab) shuffles the backend tests
(`pytest-randomly`) and the e2e spec files (`npm run test:e2e:coverage:shuffled`),
so a test that only passes because of what ran before it is found within a day.
The run prints its seed (at the top of each step, and in the run summary). Replay
a failing order with `pytest -p randomly --randomly-seed=<seed>` or
`E2E_SHUFFLE_SEED=<seed> npm run test:e2e:shuffled`. On your own machine
`pytest` shuffles every run unless you pass `-p no:randomly`.

See [frontend tests](frontend/README.md) for the opt-in live-Claude smoke test
and the [demo script](docs/demo-script.md) for a guided walkthrough.

## Docs

- [`docs/service-ledger-spec.html`](docs/service-ledger-spec.html) — SL-ARCH-001, the architecture/product spec.
- [`docs/service-ledger-tdd.html`](docs/service-ledger-tdd.html) — SL-TDD-001, the technical design doc (modules, request lifecycles, API surface).
- [`docs/service-ledger-tracker.html`](docs/service-ledger-tracker.html) — build tracker against the spec.
- [Report intake and review](docs/features/report-intake/PRODUCT.md) — upload, queue recovery, checking and finalization.
- [Presenter walkthrough](docs/demo-script.md) — a guided demo with sample files.
- [`docs/PLAN.md`](docs/PLAN.md) — the hardening plan: waves, migration order and decisions.
- `docs/*-demo.html` — standalone UI mockups the real screens were built against.

## Deployment status

The Azure deployment is internal-only for now: ingress is `INGRESS=internal`
and access is gated by one shared password (see
[`deploy/azure/README.md`](deploy/azure/README.md)). Per-user sign-in
(Phase 4 in [`docs/PLAN.md`](docs/PLAN.md)) is planned before it is made
reachable from the internet.

## License and security

All rights reserved (see [`LICENSE`](LICENSE)). Report vulnerabilities through
GitHub's private vulnerability reporting, not a public issue (see
[`SECURITY.md`](SECURITY.md)).
