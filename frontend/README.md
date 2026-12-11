# ServiceLedger frontend

React, TypeScript and Vite. The backend and the API are described in `backend/README.md`.

## Running it

```bash
npm ci
npm run dev      # http://localhost:5173, talks to the backend at http://localhost:8000
npm run build    # type check and production build
npm run lint     # oxlint (rules in .oxlintrc.json)
```

**One port (same-origin API).** A browser that can reach only the dev server's port (a browser pane, a port forwarded from WSL) cannot reach the backend. Start the dev server with an empty API base and Vite forwards the API calls itself:

```bash
VITE_API_BASE_URL= npm run dev                                          # forwards to http://localhost:8000
VITE_API_BASE_URL= API_PROXY_TARGET=http://localhost:8001 npm run dev   # another backend port
```

Only the empty value turns it on, and only the dev server does it; the build, Vitest and Playwright are unaffected.

## Layout

```
src/
  App.tsx, main.tsx    the app shell and the screens' wiring
  api/                 fetch wrappers, one file per area, re-exported from index.ts; types.ts holds the hand-written interfaces
  generated/           api-schema.ts, generated from the backend's OpenAPI schema (committed)
  components/          screens and widgets (intake, review, reports, instruments, templates, analytics, admin)
  *.ts                 small pure modules, each with a Vitest test beside it where it has one
tests/
  e2e/                 Playwright specs against a running backend
  e2e-built/           the production build behind the shared password
  e2e-smoke/           deployment smoke checks
  e2e-live/            opt-in test against the real Claude API
```

## Regenerating API types

The backend's enums and some response shapes are derived from `src/generated/api-schema.ts`, not hand-typed, so they cannot drift from the backend. The file is committed, so a build needs neither Python nor a backend checkout. Regenerate it after changing a backend enum or a response shape those types use:

```bash
# from backend/, venv active; needs no server or database
python -m scripts.export_openapi > ../frontend/openapi.json
# from frontend/
npm run codegen
```

## Unit tests (Vitest)

`npm test` runs Vitest once over `src/**/*.test.ts`, for pure modules such as `numberCondition` or `isoDay`. Put a test next to the module it covers. It needs no browser or backend. Playwright only looks in `tests/`, so the two runners never pick up each other's files.

## End-to-end tests (Playwright)

```bash
npm run test:e2e                 # headless run
npm run test:e2e:ui              # Playwright's interactive UI mode
npm run test:e2e:shuffled        # spec files in a random order; prints the seed
E2E_SHUFFLE_SEED=<seed> npm run test:e2e:shuffled     # replay a failing order
npm run test:e2e:coverage        # instrumented run; prints a coverage table, writes coverage/index.html
```

`playwright.config.ts` starts its own backend in stub mode (`USE_LIVE_CLAUDE=false`, so it never spends a real API call), its own worker and its own Vite server, on dedicated ports (backend 8001, frontend 5174) so it never touches a dev server on 8000 and 5173. It resets its database before every run with `backend/app/testing/reset_db.py`, and the backend's startup reseeds the demo fleet and templates.

**One-time setup.** The suite needs its own Postgres database, owned by the backend's role (that role cannot create databases itself):

```bash
sudo -u postgres createdb service_ledger_e2e
sudo -u postgres psql -c "ALTER DATABASE service_ledger_e2e OWNER TO service_ledger;"
```

**Projects.** Tests tagged `@phone` run only in the `phone` project (412x915, touch, mobile), and everything else runs only in the `chromium` desktop project. Do not set a viewport in a tagged describe; the project provides it. Run just the phone tests with `npx playwright test --project=phone`. The same tests run in WebKit as `phone-webkit`, off unless `E2E_WEBKIT=1` (needs `npx playwright install --with-deps webkit`); CI runs it only on the daily schedule and on "Run workflow".

**Screenshot tests.** `visual.spec.ts` (tagged `@visual`, the `visual` project) compares screenshots against baselines in `tests/e2e/visual.spec.ts-snapshots/`, drawn on the Linux CI runner. Fonts differ between machines, so these fail locally even when nothing is wrong; leave them out of local runs with `npx playwright test --grep-invert @visual`. To change a baseline, run the "Update visual baselines" workflow from the Actions tab, review the images it commits, and merge.

**Built page behind the password.** `npm run test:e2e:built` runs against what is deployed: the production build served by the backend itself on one port (8002), behind a throwaway shared password, with no Vite server (`playwright.built.config.ts`). `tests/e2e-built/gate.spec.ts` checks the password gate, and the main flow specs are re-run unchanged against the built page. It shares the e2e database with the default suite, so do not run the two at once.

**Accessibility scans.** `tests/e2e/accessibility.spec.ts` runs axe-core (WCAG 2 A and AA) on the main screens. Known problems are listed in `KNOWN` in that file; a new problem fails the test, and so does a listed one that has been fixed, so remove it from the list. Automated rules catch only part of what matters.

**Selectors.** New specs find elements by role, label or `data-testid`, never by CSS class names, which change with styling. The intake screen already has stable test ids; other screens are moved over when their specs are next edited.

**Coverage.** `npm run test:e2e:coverage` runs the suite against a build instrumented with Istanbul (`COVERAGE=1`, set up in `vite.config.ts`) and merges the results with `nyc` (settings in `.nycrc.json`). It fails below 88% lines or 75% branches, and CI runs it, so a coverage drop fails the build; raise the numbers in `package.json` when coverage improves.

**Live Claude smoke test (opt-in).** `tests/e2e-live/live-claude-smoke.spec.ts` runs the upload, classify, extract, review and finalize flow against the real Claude API, which nothing in the default suite does. It uses its own config, so `npm run test:e2e` never touches it. It needs `ANTHROPIC_API_KEY` and `LIVE_SMOKE_FIXTURE_PATH`, an absolute path to a real scanned report PDF that is never committed (it skips cleanly if the path is missing). It costs two API calls per run and its assertions are deliberately loose:

```bash
ANTHROPIC_API_KEY=... LIVE_SMOKE_FIXTURE_PATH=/path/to/scan.pdf npx playwright test --config=playwright.live.config.ts
```

## Smoke check of a deployment

`deploy/smoke.sh <url>` (password in `SMOKE_PASSWORD`) checks a running deployment with plain HTTP requests: `/health` is open, the app and API answer 401 without the password, the page loads with it, and an uploaded scan downloads with identical bytes. Test records are named `SMOKE-<timestamp>` and deleted. With `SMOKE_STUB=1` (stub extractor only) it also runs a full upload and finalize. It does not run in CI.
