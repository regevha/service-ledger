# ServiceLedger hardening plan (docs/PLAN.md)

Baseline: `main` @ 97be7fc (2026-11-12). Audit baseline: `main` @ 560f3fe (2026-11-14, after PR #310). Sources: the user's remediation plan (phases 1-4, "closed when" checks), the user's final decisions of 2026-11-12, the project-manager's status audit, re-checked against the code by the architect, and the evidence audit of 2026-11-14 (column "Audit (2026-11-14)" in every table; see "What is really left").

## Goal

Finish the remediation plan on the existing, mature codebase without redesigning it: close the remaining Phase 2 safety items, make the data/worker layer safe at scale and for a second worker/replica (Phase 3), and replace the shared password with per-user Microsoft Entra ID sign-in with two roles (Phase 4), which is the gate for external ingress.

### Goals
- Every open or partly-done plan step becomes one or more small tasks with testable acceptance criteria taken from the plan's "closed when" checks.
- Migrations are serial and reversible, one Alembic head at all times. Applied so far: 0001 to 0029, head `0029_report_downtime_fields` (see the migration ledger).
- 3.4 (worker owner column + search cap in the database) ships before any second worker or API replica. The search cap is in the database (0014); the worker owner column is not yet (SL-16).

### Non-goals
- No redesign, no new features, no tasks beyond the plan. This is a hardening backlog: the "stop at demo-ready" rule does not apply, and nothing here adds a demo step.
- No git-history rewrite. No changes to `docs/live-runs/` content or to the vendor PDFs in `frontend/tests/e2e/fixtures/`. No agent reads real serial or work-order numbers.
- No `pyproject.toml`; `ruff.toml` stays. CI keeps `npx tsc -b`; no switch to `npm run build`.
- External ingress is not opened by this plan. It needs 4.2-4.6 plus a rate limit, then a separate user decision.
- 3.5 (threshold calibration) is not built. It is blocked until 50-100 finalized reports exist.

## What is really left (audit 2026-11-14)

Ordered. Counts are in the audit line under this list. Each item: task IDs, one line, and whether it needs a migration or a user decision.

1. **SL-16** (worker owner column): add nullable `extraction_jobs.worker_id`. Needs migration `0030_job_worker_id` (db-engineer). Blocks SL-17/18. Migration: yes. User decision: no.
2. **SL-17, SL-18** (worker ID on claim; the heartbeat and every write of a job's outcome fenced by the same `worker_id` and an in-progress status under a row lock; two-worker tests). No new migration. Needs item 1 first. User decision: no.
3. **SL-14, SL-15** (retention): finish batching and the keep rules of D-4. The code default is 30 days, D-4 says 90 (P-19); a refusal at startup below 2 days is a clamp today. No migration. Needs the lead to confirm the default; user decision only if the lead wants 30 kept.
4. **SL-20, SL-21** (search cap): remove the module-level `_cap_state`, `_cap_lock` and `reset_cap_for_tests` in `report_query_model.py`, and add the two-session test. No migration.
5. **SL-19** (`search_model_usage` table): superseded in design by `0014_search_model_calls` (#281). Lead decides whether to drop SL-19 (no migration; SL-16 keeps 0030) or to keep it (then it takes the next free number when it is built). Lead decision, not a user decision.
6. **SL-13** (EXPLAIN check at 100k jobs / 10k reports, and up/down/up of 0014 to 0016 on a throwaway DB): no `backend/tests/test_query_indexes.py` yet. No migration.
7. **SL-24, SL-26** (streamed export): pagination is merged (#295), but `export_reports` still loads all rows (`routers/reports.py` `.all()` at the export query). Needs `yield_per` or equivalent, plus tests. No migration.
8. **SL-25, SL-27** (paged report list): #297 is merged; the e2e flow `reports-pagination.spec.ts` does not exist. No migration.
9. **SL-28, SL-29, SL-30** (Home and Analytics as SQL aggregates, 10k-report timing tests): Home is partly on SQL (`home_summary.py` counts); the Analytics package (`services/analytics/`, 7 `.all()` calls) is not. No migration.
10. **SL-31 to SL-35** (relative paths): the resolver and migration `0016_relative_attachment_paths` (#301) are on main. Open: the migration leaves rows outside the storage root as they are, while SL-33 says stop with a count (P-17). Also: the non-prod restore check and runbook for 0016 (SL-35), and the deployment go-ahead (OQ-7). User decision: yes (P-17 behaviour and the deploy window). No new migration.
11. **SL-37, SL-38** (Phase 4 start): the one-helper e2e auth switch (SL-37, no migration) and the `users` table (SL-38, migration `0031_users`). D-5 already decides the provisioning rule. Lead must accept CCR-03 to CCR-06 before items 12 and 13.
12. **SL-39 to SL-43, SL-45 to SL-48** (Entra token validation, deploy wiring, role matrix, audit writes, MSAL sign-in and downloads): nothing built. Migration `0032_audit_events` (SL-44) and `0033_sign_in_failures` (SL-49) are part of this block. User decision: needs the Entra app registration (OQ-2 family, user action) before SL-41 can be tested for real.
13. **SL-49 to SL-55** (sign-in limits, admin user API and screen, e2e in `entra-test`): nothing built. Migration `0033_sign_in_failures` (SL-49). Gate: external ingress stays closed until SL-37 to SL-55 are done.

Outside the numbered list (not tasks): **SL-36** is blocked on 50-100 finalized reports (OQ-8, user). **SL-01** needs the user to switch on private vulnerability reporting (OQ-2). **1.1** needs the user to check the 3 fixture PDFs and the live-run summary for leftovers (OQ-1; not opened by the audit, by rule).

Audit count (rows of the "Already merged" table plus all tasks in Waves A, B, C, F1 and Blocked, 70 rows): **done 27, partly done 16, open 27**. Done = evidence on main for every acceptance point the audit could check (the few points that need a run, such as `docker inspect` or `npm test` exit codes, were not run by the audit and are marked as such in the notes).

## Statuses

`todo` -> `in-progress` -> `in-review` (set by the implementing agent when its own checks pass) -> `done` (set **only by the lead**, after test, review and green CI). Any task can be set to `blocked`, with the reason in its row. Agents edit only their own rows.

The 2026-11-14 audit changed `todo` to `in-review` only where the audit found the whole row done (14 rows: SL-01 to SL-12, SL-22, SL-23). It did not set `done`. Partly-done rows keep `todo` until the lead decides the next state.

## Already merged (not tasks)

| Plan step | State | PR | Audit (2026-11-14) |
|---|---|---|---|
| 1.1 scrub live-runs, synthetic fixtures | Merged in part: raw files removed from the tree, `.gitignore` updated, no history rewrite (user decision). The 3 fixture PDFs were not replaced and not verified; see Open questions. | #273 | partly done: #273 (removal). Fixtures not checked (OQ-1). |
| 1.2 job cap 60/day + 3 retries, DB-counted, 429 | Merged | #270 | done: `backend/app/config.py:62` `daily_job_cap = 60`; #270. |
| 1.3 INGRESS internal, documented in `deploy/azure/README.md` | Merged | #272 | done: `deploy/azure/README.md:22` and `:25` (internal ingress, external only after a rate limit); #272. |
| 1.4 narrow CORS when `FRONTEND_DIST_DIR` set | Merged | #271 | done: #271; `FRONTEND_DIST_DIR` handled in `backend/app/main.py` and `frontend_static.py`. |
| 1.5 stub-mode startup warning | Merged | #271 | done: `backend/app/main.py:43-44` (`stub_mode_warning` is logged); #271. |
| 2.1 CI type-check + lint (`npx tsc -b`, `npx oxlint`), accepted as is | Merged | #274 | done: `.github/workflows/test.yml` static-checks; #274. |
| 2.2 schema drift check (+ `alembic check`) | Merged | #274 | done: `test.yml` static-checks; #274. |
| 2.3 ruff (`backend/ruff.toml` + CI step), accepted in place of pyproject.toml; mypy part | Merged (ruff in #274; mypy in SL-07) | #274, #289 | done: `backend/ruff.toml`; mypy `backend/mypy.ini`, `backend/mypy-baseline.txt`, `test.yml:74-107`; #289. |
| Concurrency group in `test.yml` and `visual-baselines.yml` (SL-11) | Merged | #274, #284 | done: `test.yml:19-21`; `visual-baselines.yml:16-18`; #284. |
| 3.4 recovery by heartbeat (`0013_job_heartbeat`, stale-only recovery) | Merged (heartbeat part). Owner column open (SL-16..SL-18). Search cap in the database merged as `0014_search_model_calls` (#281), see SL-19..SL-21. | #280, #281 | partly done: heartbeat done (`0013_job_heartbeat`; `job_queue.py` `_recover_orphaned_jobs`; `test_worker.py:361-388`). Owner column open. |
| 4.1 sign-in method and roles | Decided by user 2026-11-12: Microsoft Entra ID, roles `editor` and `read-only`. The parked proposal-role-based-auth.md is not in the repo, and nothing here relies on it. | n/a | done (decision D-8; no code expected). |

## Migration ledger

Rebuilt by the audit of 2026-11-14; head re-checked 2026-12-12 on `main` @ 5b6c473 (grep of `revision`/`down_revision` over `backend/alembic/versions/`; `alembic heads` not run). The chain runs `0001_baseline` -> ... -> `0017_report_intake_settings`, then splits into `0018_report_template_snapshot` and `0018_email_intake` -> ... -> `0027_gmail_receipt_thread`, which `0028_merge_snapshot_intake` merges; `0029_report_downtime_fields` follows. One head: `0029_report_downtime_fields`.

**(a) Applied on main**

| No. | Revision id | Added by | Task |
|---|---|---|---|
| 0013 | `0013_job_heartbeat` | #280 | 3.4 heartbeat (merged step) |
| 0014 | `0014_search_model_calls` | #281 | 3.4 DB-backed search cap (replaces the SL-19 table design) |
| 0015 | `0015_indexes` | #279 first, then #291 (same file) | SL-12 (3.1 indexes) |
| 0016 | `0016_relative_attachment_paths` | #301 | SL-31 and SL-33 (3.3, relative paths; behaviour differs from SL-33 AC, P-17) |
| 0017-0029 | `0017_report_intake_settings` to `0029_report_downtime_fields` (two `0018` files, merged by `0028_merge_snapshot_intake`) | feature work outside this plan (email intake, template snapshot, downtime fields) | none of the reserved rows below |
| 0030 | `0030_job_worker_id` | #482 | SL-16 |

**(b) Reserved for what is still open, next free number onward, in plan order**

| No. | Revision id (proposed) | Task | Wave |
|---|---|---|---|
| 0031 | `0031_report_photos` | SL-163 (report photos) | merged (report photos wave 1) |
| 0032 | `0032_instrument_lab_manager` | SL-177 (lab manager) | lab manager wave 1 (next migration) |
| 0033 | `0033_inferred_by_model` | SL-222 (#645) | next migration |
| 0034 | `0034_drop_report_technician_name` (destructive, owner's yes on the PR) | SL-181 (lab manager) | lab manager wave 4 |
| 0035 | `0035_users` | SL-38 | C |
| 0036 | `0036_audit_events` (pending CCR-03) | SL-44 | C |
| 0037 | `0037_sign_in_failures` (pending CCR-05) | SL-49 | C |

The task rows of SL-38, SL-44 and SL-49 below still name their old numbers (0018 to 0020); this ledger wins.

**Glossary (SL-66):** its migration was written as `0017_glossary_terms` on PR #305 and is not on main. It takes the next free number when it merges; every later row then moves up by one, as said below. The email-intake migrations (`0018_email_intake` to `0027_gmail_receipt_thread`) are merged (table (a)).

Not reserved: SL-19 (its job is done by 0014; see What is really left, item 5). 3.2 retention, 3.6 pagination/aggregates and 3.7 page_count need no migration. If one turns out to, it takes the next free number at that time, and every later row moves up by one.

Old numbers in the previous ledger, and what happened to them: `0014_query_indexes` became `0015_indexes` (merged); `0015_job_worker_id` became `0017_job_worker_id`, then `0030_job_worker_id` (open; 0017 was taken by `0017_report_intake_settings`); `0016_search_model_usage` was replaced by `0014_search_model_calls` (merged, the number is not reused); `0017_relative_attachment_paths` became `0016_relative_attachment_paths` (merged). Reserved rows 0018 to 0020 (users, audit events, sign-in failures) became 0031 to 0033, because 0017 to 0029 were used by merged feature work. They then became 0032 to 0034 when report photos took 0031, and 0034 to 0036 when the lab manager feature took 0032 and 0033 (checked 2026-12-15 on `main` @ 34ebc4b: the versions folder ends at `0031_report_photos`, and no open PR adds 0032 or later).

Migration rules still apply: each new migration chains from the current head, one head before each merge, reversible, and no migration PR is open while another is.

## Tasks

Columns: ID, owner, description, acceptance criteria, files touched, depends on, status, audit (2026-11-14). "Same branch as" means one PR: the test and the code land together, so CI and the coverage floor stay green. The audit column gives the state (done / partly done / open) and the evidence. The audit did not run tests, CI or the browser; where an acceptance point needs a run, the note says so.

### Wave A: parallel-safe, no migrations

Groups that run in parallel: {SL-01}, {SL-02, SL-03}, {SL-04, SL-05, SL-06} then {SL-07}, {SL-08, SL-09}, {SL-10}, {SL-11}. SL-07 waits for SL-06 because both edit `test.yml`.

| ID | Owner | Description | Acceptance criteria | Files touched | Depends on | Status | Audit (2026-11-14) |
|---|---|---|---|---|---|---|---|
| SL-01 | devops | 2.5: add LICENSE (all rights reserved, copyright holder "Regev"), SECURITY.md (report through GitHub private vulnerability reporting; no e-mail address), CODEOWNERS (owner `regevha`) | LICENSE grants no open-source licence and names "Regev" as copyright holder. SECURITY.md points to the repo's Security tab, "Report a vulnerability", and `grep -E '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}' SECURITY.md LICENSE` finds nothing. GitHub's CODEOWNERS view shows no errors. Private vulnerability reporting is switched on in repo settings (user action, see Open questions). | `LICENSE`, `SECURITY.md`, `.github/CODEOWNERS` | none | in-review | done: #283; `LICENSE`, `SECURITY.md:8` (Report a vulnerability), `.github/CODEOWNERS`. Switch in repo settings still user action (OQ-2). |
| SL-02 | tester | 2.6 test: assert that both Claude prompts (classify, extract) contain the line saying document content is untrusted data and instructions inside it are ignored. Commit it first on the branch. | The new test in `test_prompt_wording.py` fails before SL-03 and passes after it. `test_prompts_carry_no_real_identifiers_or_names` still passes. | `backend/tests/test_prompt_wording.py` (plus `backend/tests/test_prompt_preview.py` only if a stored prompt text there changes) | none | in-review | done: #286; `backend/tests/test_prompt_wording.py:60` (every prompt says content is untrusted). |
| SL-03 | backend-dev | 2.6: add the prompt-injection line to all four prompts (classify, extract, translate, search; user decision D-3) | SL-02 passes. Whole backend suite green; ruff clean. The wording contains no real names or identifiers. | `backend/app/services/classification_prompt.py`, `backend/app/services/extraction_prompt.py` | SL-02 (same branch) | in-review | done: #286; line present in `classification_prompt.py:8`, `extraction_prompt.py:10`, `translation.py:72`, `report_query_model.py:184` (all four). Suite not run by audit. |
| SL-04 | frontend-dev | 2.4 setup: add Vitest (exact pinned devDependency), a `"test": "vitest run"` script, and a `test` block in `vite.config.ts` (node environment, include `src/**/*.test.ts`). Document it in the frontend README. | `npm test` runs Vitest only. `npx playwright test` collects no `*.test.ts`. `npx tsc -b` and `npx oxlint` are green. With `COVERAGE=1` the Istanbul plugin still instruments only app code. | `frontend/package.json`, `frontend/package-lock.json`, `frontend/vite.config.ts`, `frontend/README.md` | none | in-review | done: #288; `frontend/package.json:10` (`"test": "vitest run"`), `:39` (`vitest` 5.1.0, exact). README and vite config not re-read by audit. |
| SL-05 | e2e-tester | 2.4 tests: unit tests for the pure modules `numberCondition`, `diffWords`, `reportSort`, `isoDay`, `reviewSearch` | At least one passing test file per module (5 files) under `npm test`. A deliberately broken assertion makes `npm test` exit non-zero. | `frontend/src/numberCondition.test.ts`, `frontend/src/diffWords.test.ts`, `frontend/src/reportSort.test.ts`, `frontend/src/isoDay.test.ts`, `frontend/src/reviewSearch.test.ts` | SL-04 (same branch) | in-review | done: #288; all five files exist under `frontend/src/`. The broken-assertion check was not run by audit. |
| SL-06 | devops | 2.4 CI: add an `npm test` step to the `static-checks` job after the TypeScript type-check. Pin third-party GitHub Actions by commit SHA. | A PR with a failing Vitest test fails `static-checks`. Green on the SL-04/05 branch. No existing step changed. | `.github/workflows/test.yml` | SL-05 (same branch) | in-review | done: #288; `.github/workflows/test.yml:149` `npm test`. |
| SL-07 | devops | 2.3 rest: mypy. Add `backend/mypy.ini` next to `ruff.toml`, with the same header-comment style and `python_version = 3.11`. Add a CI step in `static-checks` that installs a pinned mypy (as ruff is installed, not in requirements.txt), counts the errors, and compares the count with `backend/mypy-baseline.txt`. It fails only if the count rises. A PR that lowers the count also lowers the baseline. Pin third-party GitHub Actions by commit SHA. | On `main` the step is green, with the baseline equal to the current count. A PR adding a new mypy error fails CI. A PR that removes errors passes, and its baseline goes down. No `pyproject.toml`; `ruff.toml` unchanged. The README documents the local command. | `backend/mypy.ini`, `backend/mypy-baseline.txt`, `.github/workflows/test.yml`, `backend/README.md` | SL-06 (both edit `test.yml`) | in-review | done: #289; `backend/mypy.ini`, `backend/mypy-baseline.txt`, `test.yml:74-107`. Green run not observed by audit. |
| SL-08 | tester | 3.7 Hebrew scrub test: cases with Hebrew role labels followed by a Hebrew name, using **invented** names only (never names from real reports). Also negative cases: Hebrew technical text with no role label. Commit first on the branch. | The new cases fail before SL-09 and pass after it. The negative cases are unchanged by the scrub. | `backend/tests/test_privacy.py` | none | in-review | done: #287; `backend/tests/test_privacy.py:51` (Hebrew names removed), `:67` (no role label, untouched). |
| SL-09 | backend-dev | 3.7: extend `scrub_text` so Hebrew names are removed (Hebrew has no capitals, so today's `[A-Z]`-based rules miss them). Changed fields are still marked doubtful. | SL-08 passes. `test_privacy.py`, `test_hebrew_translation.py` and `test_seed_hebrew_form_templates.py` stay green. English behaviour unchanged. | `backend/app/services/privacy.py` | SL-08 (same branch) | in-review | done: #287; `backend/app/services/privacy.py:31-36` (Hebrew role-label rule); `test_privacy.py:71` (doubtful mark). |
| SL-10 | devops | 3.7: Docker `HEALTHCHECK` in `backend/Dockerfile` that probes `/health` with Python's standard library (the slim image has no curl). The worker container from the same image must not be reported unhealthy. | `docker build` succeeds. An API container started from the image reaches `healthy` in `docker inspect`. A container started with `python -m app.worker` is not `unhealthy`. The image size is unchanged apart from the instruction. | `backend/Dockerfile` (plus `deploy/azure/deploy.sh` only if the worker app needs an override; plus `deploy/azure/README.md` for a one-line note) | none | in-review | done: #285; `backend/Dockerfile:47` `HEALTHCHECK`. `docker build` and `docker inspect` not run by audit. |
| SL-11 | devops | Concurrency group in `visual-baselines.yml`: a newer dispatch on the same branch cancels the older run | Two dispatches on one branch: the first is cancelled. Dispatches on two different branches both run. Pin third-party GitHub Actions by commit SHA. | `.github/workflows/visual-baselines.yml` | none | in-review | done: #284; `.github/workflows/visual-baselines.yml:16-18` (group per `github.ref`, cancel-in-progress). |

### Wave B: strictly serial (one PR open at a time, in this order)

Order: 3.1 (SL-12/13) -> 3.2 (SL-14/15) -> 3.4 (SL-16/17/18, then SL-19/20/21) -> 3.7 page_count (SL-22/23) -> 3.6 (SL-24..SL-30) -> 3.3 (SL-31/32, then SL-33/34/35, alone). Within a row pair, the tester and the implementer work on the same branch. The test can be committed first.

| ID | Owner | Description | Acceptance criteria | Files touched | Depends on | Status | Audit (2026-11-14) |
|---|---|---|---|---|---|---|---|
| SL-12 | db-engineer | 3.1: migration `0015_indexes` (ledger number 0015; the plan first called it 0014) adds indexes on `reports.instrument_id`, `reports.template_id`, `reports.status`, `reports.report_date`, `attachments.report_id` and `extraction_jobs.attachment_id`, plus a partial index on `extraction_jobs(started_at) WHERE status = 'pending'`. Each index is also declared on its model. | `alembic heads` shows one head, `0015_indexes`, chained from `0014_search_model_calls`. `alembic check` is clean. up/down/up works on a fresh DB. Downgrade drops exactly these indexes. The EXPLAIN checks in SL-13 pass. | `backend/alembic/versions/0015_indexes.py`, `backend/app/models/reports.py`, `backend/app/models/jobs.py` | Wave A merged (not required; keeps CI noise low) | in-review | done: #279 (re-merged as #291); `0015_indexes.py` lists all six indexes; models `reports.py:108,111,114,142,158`, `jobs.py:34` (partial), `jobs.py:39` (`extraction_jobs.attachment_id` index=True). Up/down/up not run by audit. |
| SL-13 | tester | 3.1 check: at 100k jobs / 10k reports (generated synthetic rows), `EXPLAIN` of the report filters, attachments-by-report, jobs-by-attachment and the claim-next-pending query uses index scans. Also run migration up/down/up on a throwaway DB. | "EXPLAIN uses index scans at 100k jobs/10k reports" for each listed query. Migration round trip clean. If the daily-cap count (`started_at` range) still scans, report it (P-14) without changing scope. | `backend/tests/test_query_indexes.py` | SL-12 (same branch) | todo | open: `backend/tests/test_query_indexes.py` does not exist; no `EXPLAIN` in `backend/tests/`. |
| SL-14 | backend-dev | 3.2: retention for finished jobs. A periodic purge in the worker (next to the periodic recovery) deletes `succeeded`/`failed` jobs whose `completed_at` is older than `JOB_RETENTION_DAYS`, in batches. | Finished jobs older than the retention period are deleted. Pending, in-progress and `awaiting_approval` jobs are never deleted. No job inside the job-limit 24 h window is ever deleted: a retention below 2 days is refused at startup. Daily-cap and retry counts are identical before and after a purge. Proposed, pending lead confirmation (P-02): jobs of reports that are not yet finalized are kept. Safe when two workers purge at once. | `backend/app/services/job_retention.py` (new), `backend/app/worker.py`, `backend/app/config.py`, `backend/.env.example` | SL-12 (serial) | todo | partly done (#293): `job_queue.py:144` `prune_finished_jobs`, called from `worker.py:402-405` on the periodic interval; `_MIN_RETENTION_DAYS = 2` clamps rather than refuses (`job_queue.py:141`). Default is 30 (`config.py:96`), D-4 says 90 (P-19). No batching found. Keep rules for unfinalized reports not found. `job_retention.py` not created; no `.env.example` line checked. |
| SL-15 | tester | 3.2 tests | The criteria of SL-14, each as a test, including the limit counts around a purge | `backend/tests/test_job_retention.py` (new) | SL-14 (same branch) | todo | partly done: tests exist in `backend/tests/test_worker.py:413` (keeps newest per kind) and `:434` (off at zero, never inside the cap window); `test_job_retention.py` not created; batching and concurrency untested. |
| SL-16 | db-engineer | 3.4: migration `0030_job_worker_id` (ledger number 0030; first called 0015, then 0017) adds a nullable `extraction_jobs.worker_id` (string, 255), plus the model column. It is named `worker_id`, not `owner`, so it does not clash with 4.4's acting user (P-08). Not exposed by the API. | One head, `0030_job_worker_id` (down_revision `0029_report_downtime_fields`). `alembic check` clean. up/down/up clean. Existing rows get NULL. | `backend/alembic/versions/0030_job_worker_id.py`, `backend/app/models/jobs.py` (see `docs/tasks/SL-16.yml`) | none (shares no file with SL-14) | in-review | in PR #482 (CI green, approved), not merged: column added by `0030_job_worker_id`. |
| SL-17 | backend-dev | 3.4: each worker has an ID (`WORKER_ID`, default hostname + pid, read at call time), used by both `run_forever` and `run_once` (`--once`). Claiming a job sets `worker_id`. The heartbeat and every write of a job's outcome (status, report fields, classification, translation rows and superseding, email intake state and the queued extract job, the `awaiting_approval` park, the crash handler) apply only when the row has the same `worker_id` AND an in-progress status, checked under a row lock held until the commit (recovery and cancel set `failed` and leave the owner, so `worker_id` alone is not enough). Lock order: job row, then report row. Recovery still fails only jobs whose heartbeat is stale or NULL, and logs the dead owner's ID. | "Two workers don't fail each other's running job." A worker whose job was failed by recovery or cancelled cannot refresh or finish it; a job parked, approved and claimed by another worker cannot be written by the first. A job claimed before 0030 (NULL `worker_id`) is still recovered when stale. Deletion and cancel do not deadlock with or overwrite a fenced write. No API change. | `backend/app/job_queue.py`, `backend/app/worker.py`, `backend/app/config.py`, `backend/.env.example`, `backend/app/routers/attachments.py` (cancel), `backend/app/services/report_deletion.py` (lock order) (see `docs/tasks/SL-17.yml`) | SL-16 | in-review | open: no `WORKER_ID` setting; heartbeat (#280) is not fenced by worker. |
| SL-18 | tester | 3.4 tests: two worker IDs against one DB, plus the stale and zombie cases per job kind, cancel after success, and deletion racing a fenced write | Criteria of SL-17 covered. `test_worker.py` and `test_race_conditions.py` green. | `backend/tests/test_worker.py`, `backend/tests/test_race_conditions.py` (see `docs/tasks/SL-18.yml`) | SL-17 (same branch `SL-17-worker-id-fence`) | in-review | Tests on branch `SL-17-worker-id-fence`, see `docs/tasks/SL-18.md`. Break checks recorded there. |
| SL-19 | db-engineer | 3.4: migration adds the table `search_model_usage(day date primary key, count integer not null default 0)`, plus its model. Number not reserved: 0014 already holds the search cap (see audit); the lead decides whether this row is dropped. | One head. `alembic check` clean. up/down/up clean. The model is registered without breaking the deliberate import order in `models/__init__.py`. | `backend/alembic/versions/` (new file, number to be assigned if kept), `backend/app/models/usage.py` (new), `backend/app/models/__init__.py` | SL-17 (serial) | todo | partly done, design replaced: `0014_search_model_calls` (#281) counts calls as rows in `backend/app/models/jobs.py:80` (`search_model_calls`, `called_at` indexed). The `search_model_usage` table is not built. Decision for the lead (What is really left, item 5). Number 0016 is now used by relative paths. |
| SL-20 | backend-dev | 3.4: move the model-search daily cap from process memory (`_cap_state` + `threading.Lock`) to the database, with one atomic upsert per call (increment only while under `SEARCH_MODEL_DAILY_CAP`). Replace `reset_cap_for_tests` with a DB-based reset. | Two API processes sharing one DB never exceed the cap in total. The count survives a restart. A cap of 0 or less disables the model. A DB error while counting falls back to the rules' answer with no model call. No module-level cap state remains. | `backend/app/services/report_query_model.py` | SL-19 | todo | partly done: DB count in place (`report_query_model.py:78`, #281). Still open: `_cap_lock` and `_cap_state` (`:67-68`), `reset_cap_for_tests` (`:112-114`) remain; no upsert seen. |
| SL-21 | tester | 3.4 search-cap tests, including two concurrent sessions | Criteria of SL-20 covered | `backend/tests/test_report_query_model.py` | SL-20 (same branch) | todo | partly done: `test_report_query_model.py:274` (count survives restart), `:283` (old calls pruned), `:298` (zero cap). No two-session test found. |
| SL-22 | backend-dev | 3.7: real `page_count` at upload. Reuse the pdfium counting already used by `GET /attachments/{id}/pages`, under `PDFIUM_LOCK`. | An uploaded N-page PDF stores `page_count = N`. An image stores 1. An unreadable PDF upload still succeeds, with 1 and a log line (it is not refused at upload). Existing rows unchanged. The `TODO` at the upload site is gone. | `backend/app/routers/attachments.py` | SL-21 (serial) | in-review | done: #300; `attachments.py:127` (`count_pdf_pages`, else 1); no TODO left in the file. `PDFIUM_LOCK` use not re-checked. |
| SL-23 | tester | 3.7 page_count tests (synthetic PDFs only) | Criteria of SL-22 covered | `backend/tests/test_attachment_pages.py` | SL-22 (same branch) | in-review | done: #300; `backend/tests/test_attachment_pages.py:97` (stores real page count), `:104` (image is 1, unreadable PDF falls back to 1). |
| SL-24 | backend-dev | 3.6: paginate `GET /reports` and stream `GET /reports/export`, as agreed in CCR-01/CCR-02 | As in CCR-01. Export of 10k reports streams without loading all rows into memory (`yield_per`). Search results and the CSV have the same content and order as before on the existing fixtures. `api-schema.ts` regenerated. | `backend/app/routers/reports.py`, `backend/app/schemas/reports.py`, `backend/app/services/report_views.py`, `frontend/src/generated/api-schema.ts` | SL-23 (serial), CCR-01, CCR-02 accepted | todo | partly done: pagination in #295 (`routers/reports.py:94-117`, `X-Total-Count` at `:140`). Export not streamed: `export_reports` still calls `.all()` (`reports.py:236`). Codegen not checked. |
| SL-25 | frontend-dev | 3.6: the report list screen and the other `listReports` callers use the paginated API (CCR-01). Grouping, sorting and status counts stay correct. | No caller silently shows a truncated list. ReportsListScreen pages through results. Status pills and Home counts match the server totals. `tsc -b`, oxlint and the e2e suite green. | `frontend/src/api/reports.ts`, `frontend/src/api/types.ts`, `frontend/src/components/ReportsListScreen.tsx`, `frontend/src/components/reports/useStatusCounts.ts`, `frontend/src/components/reports/ResultsToolbar.tsx`, `frontend/src/components/reports/grouping.ts`, `frontend/src/components/HomeScreen.tsx`, `frontend/src/components/InstrumentDetailScreen.tsx`, `frontend/src/components/InstrumentManager.tsx`, `frontend/src/components/AdminScreen.tsx` | SL-24 (same branch: the shape change and its callers ship together) | todo | partly done: #297 (Reports screen pages); `api/reports.ts:75` `listReportsPage`. Other callers and their checks not verified by audit. |
| SL-26 | tester | 3.6 backend tests for pagination and export | Bounds, total, stable order with `q` ranking, export streaming and content unchanged | `backend/tests/test_reports_search_export.py`, `backend/tests/test_report_search.py` | SL-24 (same branch) | todo | partly done: pagination tests in `test_reports_search_export.py:234-262` (limit/offset/total, ranked search paging). No export streaming test. |
| SL-27 | e2e-tester | 3.6 browser flow: page through more reports than one page; export still has every row | The flow passes in Chromium, phone and desktop projects. The CSV export specs are green. | `frontend/tests/e2e/reports-pagination.spec.ts` (new), `frontend/tests/e2e/csv-export.spec.ts`, `frontend/tests/e2e/csv-export-content.spec.ts` | SL-25 (same branch) | todo | open: `reports-pagination.spec.ts` does not exist. CSV specs exist. |
| SL-28 | backend-dev | 3.6: compute Home summary with SQL aggregates instead of loading rows into Python | Response is identical (same JSON) on the existing fixtures. Home summary for 10k reports in under 2 s. No response-shape change. | `backend/app/services/home_summary.py` | SL-27 (serial) | todo | partly done: `home_summary.py:68` and `:77` use `func.count`/`func.min` in SQL; `:47` still `.all()`. No timing test. |
| SL-29 | backend-dev | 3.6: compute Analytics with SQL aggregates (fleet, model comparison, trends, values) | "Analytics for 10k reports < 2 s" for each `/analytics/*` endpoint. Responses identical on the existing fixtures. No response-shape change. | `backend/app/services/analytics/fleet.py`, `backend/app/services/analytics/comparison.py`, `backend/app/services/analytics/trends.py`, `backend/app/services/analytics/values.py`, `backend/app/services/analytics/filters.py` | SL-28 (serial) | todo | open: the package exists (split in #243) but its 7 `.all()` calls load rows into Python; no SQL aggregates. |
| SL-30 | tester | 3.6 equality and timing tests for Home and Analytics at 10k synthetic reports | Old vs new output equal. Timing under 2 s on the CI runner (marked so a slow runner reports rather than flakes). | `backend/tests/test_home_summary.py`, `backend/tests/test_analytics.py`, `backend/tests/test_analytics_scale.py` (new) | SL-28, SL-29 (same branches) | todo | open: `test_home_summary.py` and `test_analytics.py` exist; `test_analytics_scale.py` does not. |
| SL-31 | backend-dev | 3.3 step 1 (code, backward-compatible): one resolver turns a stored path into a file path. It accepts legacy absolute paths and paths relative to `ATTACHMENT_STORAGE_DIR`, and refuses `..` escapes. New uploads store relative paths. Every reader uses the resolver. | Uploads store a relative path. Legacy absolute rows still open. A stored `../x` is refused. Stub-mode classification results on the e2e fixtures are unchanged (it hashes `file_path`, P-10). All suites green. | `backend/app/services/attachment_storage.py` (new), `backend/app/routers/attachments.py`, `backend/app/worker.py`, `backend/app/services/classification.py`, `backend/app/services/translation.py`, `backend/app/services/report_deletion.py`, `backend/app/seed_demo_reports.py`, `backend/app/seed_trend_demo.py`, `backend/app/config.py` | SL-30 (serial) | todo | partly done (#301): the resolver is `backend/app/services/storage_paths.py` (`to_stored` :20, `to_absolute` :29, refuses escapes; file name differs from the plan, P-20). Used from `backend/app/models/reports.py`. Other readers not verified. |
| SL-32 | tester | 3.3 resolver tests | Criteria of SL-31 covered | `backend/tests/test_attachment_file.py`, `backend/tests/test_attachment_storage.py` (new) | SL-31 (same branch) | todo | partly done: `backend/tests/test_relative_paths.py:19` (stored form), `:26` (refuses to climb out). `test_attachment_storage.py` not created. |
| SL-33 | db-engineer | 3.3 step 2, **ships alone**: data migration (merged as `0016_relative_attachment_paths`) rewrites absolute `attachments.file_path` values under the storage dir to relative ones. Rows outside the storage dir stop the migration with a count, so nothing is lost. Downgrade re-prefixes them. | "No `attachments.file_path` starts with `/`" after upgrade. Downgrade restores the absolute values. up/down/up clean on a fresh DB seeded with mixed rows. No other PR merges while this one is open. | `backend/alembic/versions/0016_relative_attachment_paths.py` (on main as 0016) | SL-31 merged **and deployed**; SL-35 backup done; user go-ahead on timing | todo | partly done: merged as `0016_relative_attachment_paths` (#301). Behaviour differs: rows outside the root are left as they are (`0016` docstring), not stopped with a count (P-17). Not shown deployed; no deploy evidence in the tree. |
| SL-34 | tester | 3.3 migration tests on a throwaway DB: mixed absolute and relative rows, a row outside the storage dir, up/down/up | Criteria of SL-33 covered | `backend/tests/test_migration_relative_paths.py` (new) | SL-33 (same branch) | todo | partly done: conversion and downgrade covered in `backend/tests/test_relative_paths.py:58`. The planned file does not exist; no up/down/up round trip seen. |
| SL-35 | devops | 3.3 runbook: before SL-33 is applied anywhere, take a backup with `deploy/azure/backup.sh`. Restore it into a **non-production** environment with `deploy/azure/restore.sh`, apply 0016 there with `update.sh`, check the count query, and open some attachments. Production is applied only with the user's go-ahead. | The runbook is in `deploy/azure/README.md`. The backup folder and checksums exist. On the non-prod copy the count is 0 and attachments open. The user has approved the production window. | `deploy/azure/README.md` | SL-33 (runbook written on the same branch; execution after merge) | todo | partly done: `deploy/azure/backup.sh`, `restore.sh` exist; README "Backing up and restoring" at `:84-96` (backup/restore described, checksums, not run against real Azure per README). No runbook step for 0016 and no non-prod run. Text says "apply 0017" (fix in the file: 0016). |

### Blocked on data

| ID | Owner | Description | Acceptance criteria | Files touched | Depends on | Status | Audit (2026-11-14) |
|---|---|---|---|---|---|---|---|
| SL-36 | backend-dev | 3.5: calibrate the confidence thresholds (today 0.7 / 0.85) from finalized reports | The thresholds are justified by measured precision and recall on 50-100 finalized real reports. `GET /config` returns the new values. | `backend/app/config.py`, `backend/.env.example` | 50-100 finalized reports available (user) | blocked | open: blocked on data (OQ-8). |

### Wave C: Phase 4, per-user sign-in

SL-37 starts as soon as Wave A is merged and can run in parallel with Wave B. It touches only `frontend/tests` and the Playwright configs, which no Wave B task edits except SL-27; SL-37 is sequenced around it. Every other C task starts after SL-35. Its migrations queue behind 0017, and its backend files (`config.py`, `main.py`, `worker.py`, routers) overlap Wave B. (Migrations: queue behind 0017 = SL-16, the next migration on main.)

| ID | Owner | Description | Acceptance criteria | Files touched | Depends on | Status | Audit (2026-11-14) |
|---|---|---|---|---|---|---|---|
| SL-37 | e2e-tester | 4.7 (first): every Playwright suite (e2e, built, smoke, live) signs in through one helper/fixture, behind a switch `E2E_AUTH` = `none` (default) \| `shared` \| `entra-test`. No behaviour change today. | With the switch at its default, every suite is green and unchanged. All suites get credentials from the one helper (`grep` finds no other credential code). `entra-test` fails with a clear "not available until SL-39" message. CI makes no real Entra calls. | `frontend/tests/e2e/helpers/auth.ts` (new), `frontend/tests/e2e/helpers/api.ts`, `frontend/playwright.config.ts`, `frontend/playwright.built.config.ts`, `frontend/playwright.smoke.config.ts`, `frontend/playwright.live.config.ts`, `frontend/tests/e2e-built/gate.spec.ts`, `frontend/tests/e2e-smoke/smoke.spec.ts` | Wave A merged; not in parallel with SL-27 | todo | open: no `helpers/auth.ts`; no `E2E_AUTH` in the Playwright configs. |
| SL-38 | db-engineer | 4.2: migration `0018_users` adds the `users` table: id, Entra object id (unique), tenant id, display name, role enum (`editor`, `read_only`), active flag, created_at, last_sign_in_at. Plus a model. The exact columns follow the answer to OQ-5. | One head, `0018_users`. `alembic check` clean. up/down/up clean. | `backend/alembic/versions/0018_users.py`, `backend/app/models/users.py` (new), `backend/app/models/__init__.py` | SL-35 (queue behind Wave B) | todo | open: no `models/users.py`; 0018 not used yet. |
| SL-39 | backend-dev | 4.2: Entra token validation replaces `SharedPasswordMiddleware` when `AUTH_MODE=entra`. It checks signature (JWKS), issuer/tenant, audience and expiry, then maps the token to a `users` row, with the provisioning rule from OQ-5. `/health` stays open. CORS preflight passes. Also: a test-only issuer that can be switched on only by an explicit setting, and a request-log user id. | "Every request tied to a named user": the request log line carries the user id. No, expired, wrong-audience or wrong-tenant tokens get 401 on every route except `/health`, including malformed bodies (error precedence). `AUTH_MODE=shared` behaves exactly as today, and the existing suite is green with no changes. The test issuer is refused at startup unless explicitly enabled. | `backend/app/auth.py` (new), `backend/app/shared_password.py`, `backend/app/main.py`, `backend/app/request_trace.py`, `backend/app/config.py`, `backend/requirements.txt`, `backend/.env.example` | SL-38, SL-37 | todo | open: `backend/app/auth.py` does not exist; `shared_password.py` and `request_trace.py` exist as the baseline. No `AUTH_MODE` setting. |
| SL-40 | tester | 4.2 auth tests | Criteria of SL-39 covered. `test_shared_password.py` still green in `shared` mode. | `backend/tests/test_auth.py` (new), `backend/tests/test_shared_password.py`, `backend/tests/conftest.py` (authenticated-client fixture) | SL-39 (same branch) | todo | open: `test_auth.py` does not exist. `test_shared_password.py` exists (baseline). |
| SL-41 | devops | 4.2 wiring: Entra settings in the deploy scripts and the smoke check. Ingress stays internal. | `deploy.sh` and `update.sh` pass the new settings. `set-secrets.sh` stores no secret in the repo. `smoke.sh` checks that `/health` is open and the app is closed without a token. README documents the app registration steps. | `deploy/azure/deploy.sh`, `deploy/azure/update.sh`, `deploy/azure/set-secrets.sh`, `deploy/azure/README.md`, `deploy/smoke.sh` | SL-39 | todo | open: no Entra settings in `deploy/azure/`. |
| SL-42 | backend-dev | 4.3: a router-level `require_editor` dependency on every write endpoint (POST/PATCH/PUT/DELETE). Read-only users get 403. | Read-only users get 403 on every write route, enumerated from `app.routes` so a new route cannot slip through. The 403 comes before body validation. Editors are unaffected. GETs are allowed for both roles. `POST /reports/parse-search` follows OQ-6. | `backend/app/auth.py`, `backend/app/routers/attachments.py`, `backend/app/routers/field_aliases.py`, `backend/app/routers/instrument_models.py`, `backend/app/routers/instrument_types.py`, `backend/app/routers/instruments.py`, `backend/app/routers/manufacturers.py`, `backend/app/routers/places.py`, `backend/app/routers/report_templates.py`, `backend/app/routers/reports.py`, `backend/app/routers/saved_filters.py`, `backend/app/routers/translations.py` | SL-39 | todo | open: no `require_editor`. |
| SL-43 | tester | 4.3 role-matrix test | Criteria of SL-42 covered | `backend/tests/test_roles.py` (new) | SL-42 (same branch) | todo | open: `test_roles.py` does not exist. |
| SL-44 | db-engineer | 4.4: migration `0019_audit_events` adds the acting-user record as agreed in CCR-03 (proposed: an `audit_events` table with actor user id, action, entity type, entity id and timestamp, because a deleted report row cannot hold its deleter) | One head. `alembic check` clean. up/down/up clean. | `backend/alembic/versions/0019_audit_events.py`, `backend/app/models/audit.py` (new), `backend/app/models/__init__.py` | SL-38, CCR-03 accepted | todo | open: no `models/audit.py`. CCR-03 still proposed. |
| SL-45 | backend-dev | 4.4: record the acting user on finalize, field edit, template confirm, delete and job creation, in the same transaction as the change | Every finalize, edit, delete and job creation writes exactly one audit row naming the user. A rolled-back write leaves no audit row. Nothing is written in `shared` mode beyond a fixed "shared" actor (per CCR-03). | `backend/app/routers/reports.py`, `backend/app/routers/attachments.py`, `backend/app/services/report_deletion.py`, `backend/app/services/audit.py` (new) | SL-44, SL-42 (serial: same routers) | todo | open: no `services/audit.py`. |
| SL-46 | tester | 4.4 tests | Criteria of SL-45 covered | `backend/tests/test_audit.py` (new) | SL-45 (same branch) | todo | open: `test_audit.py` does not exist. |
| SL-47 | frontend-dev | 4.5: sign-in with MSAL (pinned `@azure/msal-browser`). `apiFetch` attaches the bearer token, renews silently, and sends the user to sign in again when the token expires or a 401 comes back. Shows who is signed in. | With `entra-test`, `apiFetch` sends a token on every call. An expired token is renewed or the user is asked to sign in again, and no unsaved edit is lost. Read-only users see write actions disabled. `tsc -b`, oxlint and Vitest green. ux-reviewer brief first; browser check before close. | `frontend/package.json`, `frontend/package-lock.json`, `frontend/src/auth/msal.ts` (new), `frontend/src/auth/AuthProvider.tsx` (new), `frontend/src/api/http.ts`, `frontend/src/main.tsx`, `frontend/src/App.tsx`, `frontend/.env.example` | SL-39, SL-37, SL-25 (both edit `api/`) | todo | open: no `@azure/msal-browser` in `frontend/package.json`; no `src/auth/`. |
| SL-48 | frontend-dev | 4.5: file, page-image, PDF and CSV downloads work with bearer auth, as agreed in CCR-04 (today they are plain `href`/`src`/`iframe` URLs that carry no token) | The scan iframe, page PNGs, report PDF and CSV export all work when signed in with `entra-test`, on desktop and phone. No token in any URL. | `frontend/src/api/attachments.ts`, `frontend/src/api/reports.ts`, `frontend/src/components/ScanPages.tsx`, `frontend/src/components/ReportDetailScreen.tsx`, `frontend/src/components/IntakeFlow.tsx`, `frontend/src/components/TemplatePdfPicker.tsx`, `frontend/src/components/review/FieldsOnPage.tsx`, `frontend/src/components/AdminScreen.tsx` | SL-47, CCR-04 accepted | todo | open: downloads are still plain URLs (P-07). CCR-04 still proposed. |
| SL-49 | db-engineer | 4.6: migration `0020_sign_in_failures` for counting failed sign-ins in the database (a multi-replica limit cannot live in memory, P-09), as agreed in CCR-05 | One head. `alembic check` clean. up/down/up clean. | `backend/alembic/versions/0020_sign_in_failures.py`, `backend/app/models/users.py` | SL-44, CCR-05 accepted | todo | open: no migration; CCR-05 still proposed. |
| SL-50 | backend-dev | 4.6: lockout / rate limit on failed sign-ins, counted in the database. The shared password is accepted only as a break-glass path, only while ingress is internal, and only when a setting enables it. | After N failed attempts from one source within the window, the next attempt gets 429 for both break-glass and token failures, across 2 processes. Break-glass is refused when disabled. Every break-glass use is logged. | `backend/app/auth.py`, `backend/app/shared_password.py`, `backend/app/config.py`, `backend/.env.example` | SL-49, SL-39 | todo | open. |
| SL-51 | tester | 4.6 lockout and break-glass tests | Criteria of SL-50 covered | `backend/tests/test_sign_in_limits.py` (new), `backend/tests/test_shared_password.py` | SL-50 (same branch) | todo | open: `test_sign_in_limits.py` does not exist. |
| SL-52 | backend-dev | 4.6: admin user API, editor only (list users, change role, deactivate), as agreed in CCR-06 | Read-only users get 403. An editor cannot demote or deactivate the last active editor (409). `api-schema.ts` regenerated. | `backend/app/routers/users.py` (new), `backend/app/schemas/users.py` (new), `backend/app/schemas/__init__.py`, `backend/app/main.py`, `frontend/src/generated/api-schema.ts` | SL-42, SL-45 (serial: `main.py`/auth), CCR-06 accepted | todo | open: no `routers/users.py`. |
| SL-53 | frontend-dev | 4.6: admin user screen in the existing Admin area | Editors can change roles and deactivate users. Read-only users do not see the screen. ux-reviewer brief first; browser check before close. | `frontend/src/api/users.ts` (new), `frontend/src/api/index.ts`, `frontend/src/api/types.ts`, `frontend/src/components/AdminScreen.tsx`, `frontend/src/components/UsersManager.tsx` (new) | SL-52, SL-48 (both edit `AdminScreen.tsx`) | todo | open: no `UsersManager.tsx`. |
| SL-54 | e2e-tester | 4.7 end: run the suites with `E2E_AUTH=entra-test`, and add flows for sign-in, expiry, read-only 403 handling in the UI, and the admin screen | The full e2e suite is green in `entra-test` mode. The new flows pass on desktop and phone. CI runs the switch-on mode. | `frontend/tests/e2e/helpers/auth.ts`, `frontend/tests/e2e/sign-in.spec.ts` (new), `frontend/tests/e2e/roles.spec.ts` (new), `frontend/tests/e2e/admin-users.spec.ts` (new), `.github/workflows/test.yml` (env only; devops reviews) | SL-47, SL-48, SL-53, SL-42 | todo | open. |
| SL-55 | tester | 4.6 admin API tests | Criteria of SL-52 covered | `backend/tests/test_users_api.py` (new) | SL-52 (same branch) | todo | open: `test_users_api.py` does not exist. |

Gate (not a task): external ingress only after SL-37..SL-55 are done and a rate limit is in place, then by a separate user decision. Production deploys stay manual and need the user's go-ahead.

### Wave F1: UI follow-ups from the design sessions

Small UI tasks that came from design notes made in claude.ai sessions. The criteria here are the checkable version of those notes; the specs trace to these rows.

| ID | Owner | Description | Acceptance criteria | Files touched | Depends on | Status | Audit (2026-11-14) |
|---|---|---|---|---|---|---|---|
| SL-57 | frontend-dev | Light-mode `--input-border` reaches 3:1 for borders that identify a control (WCAG 1.4.11). Issue #313, #316. | Light `--input-border` is at least 3:1 on `--surface`, `--paper`, `--bg` and `--surface-2`. Dark values unchanged. `accessibility.spec.ts` fails if a light `.btn` or `.text-input` border drops below 3:1 on `--surface`. A reviewer looks at the running app in light and dark mode. | `frontend/src/index.css`, `frontend/tests/e2e/accessibility.spec.ts`, `docs/PLAN.md` | none | done | audit: done (PR #307; `frontend/src/index.css` and `accessibility.spec.ts` changed in it). Status left to the lead. |
| SL-58 | lead | Export the ServiceLedger design system (claude.ai Design System artifact) into `docs/design-system/`. Docs only, no app change. Issue #317, #319, #320. | `check_tokens.py` reports every colour token matching `frontend/src/index.css` in light and dark. Every claim in the README about sizes, files and formats matches the app's code. `components.css` adds no rule the app does not have. | `docs/design-system/**`, `docs/PLAN.md` | SL-57 (merge after it: `input-border`) | done | audit: done (PR #309; `docs/design-system/` present). Status left to the lead. |
| SL-56 | frontend-dev | On desktop and tablet, top bar tabs that do not fit fold into a More menu instead of wrapping or being cut off. Issue #321, #322, #323. | At 1280 and 1100 px all tabs show, with no More button, and Admin sits at the right end. Narrower, tabs leave from the right into More and come back as space returns; the row never scrolls sideways or wraps. The current view's tab never folds (#322). More is a keyboard menu (Arrow keys, Home, End, Escape returns focus to More). Phone layout unchanged. The full e2e suite is green at Playwright's 1280 px default. A reviewer looks at the running app at 1280, 1100, 900 and 700 px and at 200% zoom. | `frontend/src/App.tsx`, `frontend/src/App.css`, `frontend/src/components/TopbarTabs.tsx` (new), `frontend/src/topbarOverflow.ts` (new), `frontend/src/topbarOverflow.test.ts` (new), `frontend/src/styles/12-topbar-more.css` (new), `frontend/tests/e2e/topbar-more-menu.spec.ts` (new), `docs/PLAN.md` | none | done | audit: done (PR #308; `TopbarTabs.tsx`, `topbarOverflow.ts`, `topbarOverflow.test.ts`, `topbar-more-menu.spec.ts` all present). Status left to the lead. |
| SL-59 | frontend-dev | On New report, two or more PDFs chosen or dropped go to the batch screen, as a drop on Home does. Issue #326, #328. | Two or more files that are all PDFs open the batch screen with those files listed and nothing read yet. One PDF, or photos of one report, keeps the single-report flow. One PDF with photos, and two or more PDFs with photos, are refused with a message, and the screen stays on New report (#326). Vitest covers `chooseIntakeRoute()`; `new-report-multi-file.spec.ts` covers choosing, dropping and the refused mixes. | `frontend/src/App.tsx`, `frontend/src/components/IntakeFlow.tsx`, `frontend/src/components/intake/**`, `frontend/src/uploadFiles.ts`, `frontend/src/uploadFiles.test.ts`, `frontend/tests/e2e/new-report-multi-file.spec.ts` (new), `frontend/tests/e2e/drag-drop.spec.ts`, `docs/PLAN.md` | SL-56 (both edit `App.tsx`; stacked) | done | audit: done (PR #310; `frontend/src/uploadFiles.test.ts` and `frontend/tests/e2e/new-report-multi-file.spec.ts` present). Status left to the lead. |

### Wave R1: reading accuracy (from PR #305) and More menu hardening

PR #305 (`nir-read-accuracy`, commits d8e3fd7 and 67b40cb, CI green) bundles three features. It is not rebased; each part is rebuilt on `main` as its own PR, in this order, one open at a time because they share `AdminScreen.tsx`, `AccuracyScreen.tsx`, `schemas/analytics.py` and the generated API types. SL-68 touches none of those and can run any time (the lead does it directly). #305 is closed when SL-67 merges.

| ID | Owner | Description | Acceptance criteria | Files touched | Depends on | Status |
|---|---|---|---|---|---|---|
| SL-65 | backend-dev (+ frontend-dev, same branch) | Admin > Reading accuracy: the share of read fields people approve with no edit (goal 99%), by week, field, form, and translated or original, with the newest corrections; Home's tile links to it. Adds what #305 lacks: fields the reading left empty and a person filled in, a table of kept-as-read by confidence band, and the prompt and model used by each extract job. | `GET /analytics/read-accuracy?days=` returns fields, unchanged, reports, reports_untouched, weeks, by_field, by_form, by_source, corrections. NEW: `filled_by_hand` (fields empty in `original_fields` and non-empty when finalized) with the share read vs filled by hand. NEW: `by_confidence`, one row per band (below 0.70, 0.70 to 0.85, 0.85 and up, the current thresholds) with fields and share kept, from `extraction_jobs.field_confidences` of the report's latest succeeded extract job. NEW: each extract job records the prompt hash (same function as `scripts/prompt_eval.py`) and model name inside its existing `params` JSON, and the page shows the kept share per prompt hash; no migration (if one is needed, stop and ask). The Home figure and the page figure are equal for the same window (test). The demo seed uses invented data only. No glossary, no change to the extraction prompt. Backend tests and coverage floor green; `read-accuracy.spec.ts` and `accessibility.spec.ts` green at 1280 px; a reviewer looks at the running page at 1280 and 390 px; `alembic heads` shows one head. NEW: `VITE_API_BASE_URL= npm run dev` serves the app with its API calls going through the Vite dev server (a dev-only proxy to `API_PROXY_TARGET`, default `http://localhost:8000`), so a browser that can reach only the dev-server port works (the built-in browser pane cannot reach port 8000); plain `npm run dev` behaves as before and the Vitest and Playwright configs are unaffected; the README says how. | see `docs/tasks/SL-65.yml` | none (serial with SL-17 on `worker.py`) | in-review |
| SL-66 | db-engineer (+ backend-dev, frontend-dev, same branch) | Technical glossary: terms the translation prompt is given, a known wrong wording left in a translation replaced with a note for the reviewer, an Admin > Glossary screen, and "Add to glossary" on the translation edits of the accuracy page. | Migration up, down and up is clean on an empty database and `alembic check` finds nothing; one head. The glossary API creates, lists, edits and deletes terms and rejects empty or duplicate terms. The live translation prompt contains the terms and a stub translation applies the fixes keeping case and whole words only (tests). Terms hold no person, contact or customer detail; the seed has the laser-alignment term only. The migration number is the next free one at merge time (migration ledger). | see `docs/tasks/SL-66.yml` | SL-65 | todo |
| SL-67 | backend-dev | Give the live extraction prompt the newest corrections people made on the same form, as data with an instruction not to copy them. Setting `LEARN_FROM_CORRECTIONS`, default **off**. | With the setting off the extraction prompt is byte-identical to today (test on the prompt hash). With it on, the prompt carries at most `LEARN_FROM_CORRECTIONS_LIMIT` corrections of the same template, newest first, one per field and read value, each cut to one short line, in a block that says they are data and belong to other reports. A test with an instruction written inside a correction shows the prompt still marks it as data. The reviewer checks that no personal name, contact or contract detail can reach the block (values come from stored fields that the privacy scrub covered). Not merged before SL-65 has a baseline of at least 50 finalized reports; the setting stays off in this task. | see `docs/tasks/SL-67.yml` | SL-65 (and a baseline) | todo |
| SL-68 | frontend-dev | More menu hardening from the review of SL-56: Tab closes the menu with focus handled, resize while open keeps focus, `aria-controls` and a menu id, the folded current view announced on More, a fuller e2e spec. Issues #324, #325. | Tab and Shift+Tab leave the menu with it closed and focus on the next element; a resize that unfolds everything while the menu is open leaves focus on More; More has `aria-controls` pointing at the menu id. `topbar-more-menu.spec.ts` adds arrow-key wrap, Tab and Shift+Tab out of the menu, a folded tab unreachable with Tab, and resize while open. The full e2e run is green at 1280 px; a reviewer looks at the running app at 1280, 900 and 700 px. | see `docs/tasks/SL-68.yml` | none | in-review |
| SL-69 | backend-dev | An offline script that gives an accuracy baseline from reports already finalized: it reads their stored documents again with the current extraction and compares the result with what was approved. Reports finalized before the first reading was kept cannot be measured otherwise. | `python -m scripts.reread_baseline` (from `backend/`) lists how many finalized reports have no first reading and how many Claude calls a run would need, and stops there unless `--run` is given. `--run --limit N` re-reads at most N reports (default 20, never more than 60 in one run), newest first, and prints the share of fields that equal the approved value, in total, per field name and per confidence band, using the same 'kept as read' rule and the same 0.70 / 0.85 bands as the accuracy page. Live Claude is used only with `USE_LIVE_CLAUDE=true` and the person's own key in the environment; stub mode works and is what the tests use. Writes nothing to the database. Output holds counts and field names only: no value, report name, technician, file name or path (test on the output of a run over invented reports). A run of one report that cannot be read (missing file, refused answer) is counted as skipped and does not stop the run. Backend tests and the coverage floor stay green; one alembic head. | see `docs/tasks/SL-69.yml` | SL-65 | in-review |
| SL-70 | backend-dev (+ frontend-dev, same branch) | Accuracy, second step: the first real re-read (9 reports, 67.5%) showed the narrative fields are the weak part and that an exact match counts every rewording as a miss. Measure free text on its own, compare it loosely, save the re-read as the first reading (marked), and show it on the page. | A shared compare function (`services/read_compare.py`) is used by the accuracy page, the Home tile and the script. It compares exactly, except for the free-text fields (`work_performed`, `fault_description`, `root_cause`, `service_description`), which ignore case, spacing and punctuation (tests, including that a changed number or word still counts as a change). `GET /analytics/read-accuracy` adds `by_kind` (structured and free text, each with fields and kept) and `from_reread` (reports whose first reading is a re-read). The page shows the two shares beside the total, the 99% goal against structured fields, free text as its own figure, and says how many reports come from a re-read. Home and page figures stay equal for the same window (test). `python -m scripts.reread_baseline --run --save` stores each re-read as `original_fields` of a finalized report that has none (never overwrites one) and adds an extract job row with `params` holding `baseline: "reread"`, the prompt hash and the model, and the field confidences, one transaction per report; the run prints counts only. The corrections list on the page shows read against approved for these reports like any other. No migration; one alembic head; backend tests and the coverage floor green; `read-accuracy.spec.ts` green at 1280 px. | see `docs/tasks/SL-70.yml` | SL-65, SL-69 | in-review |
| SL-71 | backend-dev (+ frontend-dev, same branch) | Accuracy page, third step: make the real differences visible. On the first real baseline a long work description looked identical in both columns because the list cuts texts at 160 characters, and the prompt table showed one hash per form. | Each correction in the newest-corrections list carries `changes`: the changed phrases as before and after pairs (the same phrase comparison the translation fixes use, at most 8), and the page shows them in place of the cut-off texts, with the full read and approved text one click away (`details`), each capped at 4000 characters. A correction whose texts differ only beyond the old cut-off now shows that change (test with an invented long text). `by_prompt` rows carry the form name and are listed form by form, newest reports first, so a prompt change on one form reads as a new row under that form. The intro says a field counts as kept when it is approved without a change (and says free text ignores case, spacing and punctuation); it no longer says "exactly". Backend tests and the coverage floor green; `read-accuracy.spec.ts` green at 1280 px; reviewer looks at the page at 1280 and 390 px. No migration, no change to what is measured. | see `docs/tasks/SL-71.yml` | SL-70 | todo |
| SL-72 | frontend-dev (lead, directly) | Admin screens fit a phone width: at 390 px the reading-accuracy corrections table was clipped because the admin grid column could not shrink below its widest content. | At 390 px the admin area is as wide as the screen and a wide table scrolls inside its own wrapper (reviewer looks at the accuracy page at 390 px). CSS only. | see `docs/tasks/SL-72.yml` | SL-71 | in-review |
| SL-73 | backend-dev (lead, directly) | Stabilizing quick fixes from the reliability review: the page render has a pixel cap (F5) and `/health/ready` checks the database and the attachment folder (F4). | A 200 x 14400 pt page asked at width 2400 comes back under 25 megapixels; a normal page keeps the requested width. `/health/ready` is 200 when healthy and 503 with `problems` when the database or the folder fails, and is open behind the shared password. No migration. | see `docs/tasks/SL-73.yml` | none | in-review |
| SL-74 | backend-dev (lead, directly) | The daily cap counts model jobs only (review F2): a translate job decided from a readable non-Hebrew text layer makes no model call and no longer uses the cap. | A job the worker marks `model_called: false` is not counted by the daily cap or the failed-attempt limit; all other jobs are (tests, including 21 free translate jobs under a cap of 25). `DAILY_JOB_CAP` stays 60. No migration. | see `docs/tasks/SL-74.yml` | none | in-review |

## File-overlap check

Files touched by more than one open task, and how the overlap is resolved. Rows for merged tasks were removed where the overlap is gone (rewritten by the audit of 2026-11-14).

| File | Tasks | Resolution |
|---|---|---|
| `.github/workflows/test.yml` | SL-54 (SL-06, SL-07 merged in #288/#289) | SL-54 last. |
| `frontend/package.json`, `package-lock.json` | SL-47 (SL-04 merged in #288) | No overlap now. |
| `backend/app/config.py`, `backend/.env.example` | SL-17, SL-36, SL-39, SL-50 (SL-14 and SL-31 partly merged) | Wave C backend starts after SL-35. SL-36 is blocked. SL-17 before SL-39. |
| `backend/app/worker.py` | SL-17 (SL-14 and SL-31 partly merged in #293, #301) | Serial. |
| `backend/app/models/jobs.py` | SL-16 (SL-12 merged in #291) | No overlap. |
| `backend/app/models/__init__.py` | SL-38, SL-44 (SL-19 superseded, see What is really left item 5) | Serial (migration ledger). |
| `backend/app/models/users.py` | SL-38, SL-49 | Serial. |
| `backend/app/routers/attachments.py` | SL-17 (cancel only), SL-42, SL-45 (SL-22 merged in #300, SL-31 partly in #301) | SL-17 first (Wave B), then SL-42, then SL-45. |
| `backend/app/routers/reports.py` | SL-24, SL-42, SL-45 | Serial. |
| `backend/app/services/report_deletion.py` | SL-17 (`count_in_flight_jobs` lock), SL-45 (SL-31 partly merged) | Serial: SL-17 first. |
| `backend/app/auth.py`, `shared_password.py`, `main.py` | SL-39, SL-42, SL-50, SL-52 | Serial chain in Wave C. |
| `backend/tests/test_shared_password.py` | SL-40, SL-51 | Serial. |
| `frontend/src/generated/api-schema.ts` | SL-24, SL-52 | Generated. Regenerate on rebase. |
| `frontend/src/api/reports.ts` | SL-25 (partly merged), SL-48 | SL-47/48 depend on SL-25. |
| `frontend/src/components/AdminScreen.tsx` | SL-25, SL-48, SL-53 | Serial: SL-25, then SL-48, then SL-53. |
| `frontend/tests/e2e/helpers/*`, Playwright configs | SL-27, SL-37, SL-54 | SL-37 not in parallel with SL-27. SL-54 last. |
| `deploy/azure/README.md` | SL-35, SL-41 (SL-10 merged in #285) | Serial later. |
| `backend/app/services/classification.py` | SL-31 only (partly merged) | No overlap. |
| `AdminScreen.tsx`, `AccuracyScreen.tsx`, `schemas/analytics.py`, `routers/accuracy.py`, `generated/api-schema.ts` | SL-65, SL-66 (SL-25, SL-48, SL-53 also edit `AdminScreen.tsx`) | SL-65, then SL-66. Regenerate the types on every rebase. |
| `backend/app/worker.py`, `backend/app/services/extraction.py` | SL-65 (job version), SL-67 (prompt block), SL-17 | Serial: SL-17 and SL-65 in whichever order they open (the one that opens second rebases), then SL-67. |
| `backend/app/services/privacy.py` | none open (SL-09 merged in #287) | Done. |

Wave A code is on main (audit: done for all 11 rows). Duplicate IDs: none (SL-01..SL-59). Migration heads: one linear chain, 0001 -> 0016 (see the migration ledger).

## Plan problems found

- **P-20. Task IDs SL-60 to SL-64 are used twice.** `main` uses SL-60 to SL-62 (retention default, 0016 runbook, synthetic fixtures). The branches `SL-60-batch-screen-redesign`, `SL-61-email-intake-models`, `SL-63-email-intake-design` and `SL-64-email-parse-pdf-check` use the same numbers for other work, and CI finds a spec by the number. Those branches need new IDs (SL-69 onward) before they are opened as PRs. Not touched here.
- **P-01. The audit was wrong about an index.** Resolved. `ExtractionJob.attachment_id` has `index=True` (`backend/app/models/jobs.py:39`) and `0015_indexes.py` creates `ix_extraction_jobs_attachment_id`. The line the old audit cited (`jobs.py:69` in an earlier layout) is `Translation.attachment_id` (`jobs.py:98`), which is also indexed. SL-12 is merged.
- **P-02. Retention vs job limits and intake.** Both job limits count `extraction_jobs` rows over a rolling 24 h. The code now prunes (`job_queue.py:144`), clamps the retention to at least 2 days (`_MIN_RETENTION_DAYS`), and keeps the newest finished job per kind. Still open per D-4: the latest job per attachment, jobs of non-finalized reports, and batching. The lead should confirm the keep rule for unfinished drafts (intake reads a job's `field_confidences`).
- **P-03. HEALTHCHECK.** Done in #285 (`backend/Dockerfile:47`). The worker does not answer `/health`; the instruction's effect in Azure Container Apps (which uses its own probes) is still unverified.
- **P-04. "Both Claude prompts".** Resolved. All four model prompts carry the untrusted-data line (#286).
- **P-05. 3.6 pagination is not a back-end-only change.** `listReports` has callers in the Reports screen, Home and Instrument screens. Page and count API and the Reports screen are merged (#295, #297); the other callers and their checks are not verified (SL-25 partly done).
- **P-06. "Paginate export" is ambiguous.** A CSV download is one file. I read the step as "stream it" (CCR-02). Not done: the export still loads all rows (`routers/reports.py`, `.all()` near line 236).
- **P-07. Bearer tokens do not ride on links.** File, page-image, PDF and CSV are plain `href`/`src`/`iframe` URLs (`api/attachments.ts`, `api/reports.ts`). They work today only because the browser resends HTTP Basic. 4.5 needs CCR-04 accepted. Still open.
- **P-08. 4.4 "acting user on delete".** A deleted report row cannot hold its deleter, so an audit table is needed (CCR-03). Name clash: 3.4's "owner" is a worker, so it is named `worker_id`. Still open.
- **P-09. 4.6 lockout.** Entra already locks out interactive password guessing. An app-side limit only matters for the break-glass password and for invalid-token floods. Like the search cap, it must be stored in the database to hold across replicas, which needs migration `0020_sign_in_failures` (CCR-05). Still open.
- **P-10. 3.3 risks.** (a) `restore.sh` REPLACES a deployed environment's database, so verification must use a non-production environment (SL-35). (b) Stub-mode classification hashes `attachment.file_path` (`_stable_unit`), so relative paths can change stub picks. SL-31 checks the e2e fixtures. (c) I split 3.3 into a backward-compatible code step (SL-31) and the data migration (SL-33), which ships alone. Both code (#301) and the migration are on main now together; see P-17.
- **P-11. AUTH_MODE default.** The backend tests assume no auth. `AUTH_MODE` must default to `shared` (a no-op with no password set), or every existing test breaks. Not yet built (SL-39).
- **P-12. Preflight.** The current middleware answers even `OPTIONS` with 401 (by design). With bearer tokens across origins (e2e: 5174 -> 8001), preflight carries no credentials, so the token middleware must let it through (SL-39 AC). Not yet built.
- **P-13. Actions pinning.** The existing workflows pin `actions/*` by tag (`@v7`, `@v8`). New or edited steps pin by SHA. Converting the existing ones is not in the plan; it is listed here, not built.
- **P-14. A possible missing index.** The daily-cap count filters all jobs by a `started_at` range. The partial index covers only pending jobs, and `search_model_calls.called_at` is indexed (`jobs.py:84`). The job-count range on `started_at` for all statuses is still unindexed. SL-13 reports what EXPLAIN shows. No scope is added.
- **P-15. Repo vs team defaults.** The repo uses `backend/`, `frontend/`, Python 3.11, pip, models in `app/models`, e2e in `frontend/tests`, and has no `docs/API.md` or `docs/DATA_MODEL.md`. The area mapping above applies.
- **P-16. 1.1 remainder.** The plan said to replace the vendor PDFs with synthetic fixtures, but agents may not touch them. Whether they are synthetic is still unverified, so this is not a task; see OQ-1.
- **P-17. SL-33 acceptance and the merged 0016 differ (new).** SL-33 says rows outside the storage dir stop the migration with a count. `0016_relative_attachment_paths` leaves them as they are (its docstring). Either the AC or the migration changes. This is a user decision because it decides what happens to data outside the root. Also: the "ships alone" and "deployed first" gates of SL-33 were not checked against any deploy record.
- **P-18. SL-19 design superseded (new).** The DB-backed cap was merged as `0014_search_model_calls` (#281, rows per call). SL-19 still asks for a counter table. Lead decision: drop SL-19 or keep it as a follow-up.
- **P-19. Retention default conflicts with D-4 (new).** D-4 sets `JOB_RETENTION_DAYS` to 90. `backend/app/config.py:96` sets `job_retention_days: int = 30`. The lead should confirm which one is meant, then fix the code or D-4 (no migration either way).
- **P-20. File names drifted from the plan (new).** SL-31 names `services/attachment_storage.py`, but the code is `services/storage_paths.py`. SL-32 and SL-34 name test files that were merged under `test_relative_paths.py`. SL-14 names `services/job_retention.py`, but the code is in `job_queue.py`. Rows keep the plan names; the audit notes give the real files.

## Contract change requests

Agents propose API and data-model changes here. The lead accepts or rejects them before code is written.

| Date | From | Change | Status |
|---|---|---|---|
| 2026-11-12 | architect | CCR-01 (SL-24/25): `GET /reports` gains `limit` (default and max to be fixed) and `offset`. The response becomes `{items, total, status_counts}`, or stays a list with an `X-Total-Count` header. The sort order must be stable server-side, including `q` ranking. Every caller in P-05 is migrated in the same PR. | proposed (audit note: implemented in #295 as `limit`/`offset` and `X-Total-Count`; the lead to accept or close) |
| 2026-11-12 | architect | CCR-02 (SL-24): `GET /reports/export` keeps its URL, parameters and CSV columns but streams its rows. No shape change. | proposed (audit note: not implemented) |
| 2026-11-12 | architect | CCR-03 (SL-44/45): new `audit_events` table (actor_user_id, action, entity_type, entity_id, at), written in the same transaction as the change. In `shared` mode the actor is a fixed "shared" marker. | proposed |
| 2026-11-12 | architect | CCR-04 (SL-48): authenticated downloads. Either (a) fetch with the bearer token and display or download a blob (no API change), or (b) a short-lived signed download URL from a new endpoint. The architect suggests (a). | proposed |
| 2026-11-12 | architect | CCR-05 (SL-49/50): DB storage for failed sign-in counts (per source, per window). The table shape is up to db-engineer. | proposed |
| 2026-11-12 | architect | CCR-06 (SL-52): `GET /users`, `PATCH /users/{id}` (role, active), editor only. Errors follow the precedence above: 409 for the last active editor. | proposed |

## User decisions (2026-11-12)

- D-1: LICENSE is all rights reserved, copyright holder "Regev". SECURITY.md points to GitHub private vulnerability reporting; no e-mail address goes into the repo.
- D-2: Keep `ruff.toml` and `tsc -b` as merged; no `pyproject.toml`, no switch to `npm run build`.
- D-3 (was OQ-3): the injection line goes into all four prompts (classify, extract, translate, search), each with a test.
- D-4 (was OQ-4): `JOB_RETENTION_DAYS` defaults to 90. The latest job per attachment is always kept, nothing newer than 24h is deleted, and jobs of non-finalized reports are kept (P-02). Code default differs (P-19).
- D-5 (was OQ-5): only users an editor has added may sign in (Entra ID). The first editor is created once by the user at deploy time. The `users` table stores display name and e-mail.
- D-6 (was OQ-6): read-only users may use `POST /reports/parse-search`; it still counts against the search cap.
- D-7: worker recovery adds a `worker_id` owner column on top of the heartbeat (SL-16 and following).
- D-8: Phase 4 uses Microsoft Entra ID with two roles, editor and read-only.

## User decisions (2026-11-14)

- D-9 (P-17, SL-33): keep the merged behaviour of `0016_relative_attachment_paths`: rows whose path is outside `ATTACHMENT_STORAGE_DIR` are left unchanged (lossless). SL-33's "stop with a count" is dropped; a read-only report of how many such rows exist is enough.
- D-10 (P-19): D-4 stands. `JOB_RETENTION_DAYS` defaults to 90; the code default of 30 in `backend/app/config.py` is changed to 90 (SL-14).
- D-11 (OQ-7): 0016 is tested first by restoring a recent backup into a non-production Azure environment and running the migration there, with `restore.sh` as the fallback; the user runs it from a runbook the lead writes, then picks the production window.
- D-12 (OQ-2, SL-01): the user switches on GitHub private vulnerability reporting; SL-01 closes after the user confirms.
- D-13 (1.1, P-16): the three vendor PDF fixtures are replaced by generated synthetic PDFs with the same layout and fields, the e2e tests switch to them, and the originals are removed. Nobody opens the originals.

## Open questions

- OQ-1 (1.1): The 3 e2e fixture PDFs and the live-run summary README were never opened by an agent. The user should check them for leftovers; the repo is public and history still holds the raw data (no-rewrite decision stands).
- OQ-2 (SL-01): The user must switch on private vulnerability reporting in the repo's Security settings.
- OQ-7 (3.3): When is the quiet window for 0016 (already on main; the deploy is what is pending), which non-production environment is used for the restore check, and who runs `restore.sh`? Needed before Wave B reaches 3.3's deploy step. Also P-17.
- OQ-8 (3.5): When will 50-100 finalized reports be available?

## Small fixes (2026-11-17)

| ID | Owner | Description | Acceptance criteria | Files touched | Depends on | Status |
|---|---|---|---|---|---|---|
| SL-78 | frontend-dev | Dark-mode `--input-border` meets WCAG 1.4.11 (3:1). Issue #314. | Both dark definitions in `index.css` change from #7280a0 to #7b88a6 (3.50:1 on `--surface` #2c3448, 3.005:1 on `--surface-2` #353e54); light #7d889f unchanged; frontend checks green; a look at inputs at rest and on hover in system and manual dark mode in the running app. | see `docs/tasks/SL-78.yml` | none | in-review |

## Test review Wave 0: CI foundation (2026-11-23)

Source: the test review of `regevha/service-ledger` at 8c8730d (handoff of 2026-11-23). CI changes only: no product code, no live model calls. All four tasks touch `test.yml`, so they are merged one at a time, A first (the merge gate), each rebased on the result.

| ID | Owner | Description | Acceptance criteria | Files touched | Depends on | Status |
|---|---|---|---|---|---|---|
| SL-116 | lead | Items 1.2 + 1.1 (C-03, C-01, C-11): cap Chromium `install-deps` (3 min, three tries); add the `ci-ok` aggregate job that Nir then requires on main. | See `docs/tasks/SL-116.yml`. | see `docs/tasks/SL-116.yml` | none | in-review |

## Email intake

The November 13 [product brief](features/email-intake/PRODUCT.md) is the
source of the acceptance criteria. The [email intake plan](features/email-intake/PLAN.md)
tracks PR review, verified live results, and Azure rollout. Follow the
[live Gmail acceptance check](features/email-intake/DEMO.md#live-gmail-acceptance-check)
before approving changes to email intake.

| ID | Scope | Depends on | Status |
|---|---|---|---|
| SL-120 | Email intake models, migration and DB tests | | in-review |
| SL-121 | MIME and PDF checks, folder and Gmail adapters | | in-review |
| SL-122 | Poller, queues, review and admin APIs, and demo verification | SL-120, SL-121 | in-review |
| SL-123 | Admin and draft screens | SL-122 | in-review |

## Report photos

The December 13 [product brief](features/report-photos/PRODUCT.md) is the source of the acceptance criteria. The [report photos plan](features/report-photos/PLAN.md) has what exists today, the conventions, the face detection choices, the privacy section and the contract change requests; the contracts are its [API](features/report-photos/API.md) and [data model](features/report-photos/DATA_MODEL.md). Being built since 2026-12-13, in waves; the lead starts each wave at the user's word (wave 3 on 2026-12-14, to start once wave 2 is merged). On 2026-12-14 the user decided that a finalized report is locked on the server, and Edit reopens it (issue #504, high priority, SL-172 and SL-173 in wave 2, shipped together in SL-173's PR because the e2e suite needs both halves); photos get a 10 MB total per report besides the 10-photo limit.

| ID | Title | Owner | Wave | Depends on | Acceptance criteria | Status |
|---|---|---|---|---|---|---|
| SL-161 | Server face detector: package, model file, `photo_faces.py`, test images | backend-dev | 1 | | AC-12, AC-14, AC-15, AC-16 | unverified |
| SL-162 | Browser face detector: package, self-hosted model, `photoFaces.ts` | frontend-dev | 1 | | AC-11, AC-11a, AC-11b, AC-12 | unverified |
| SL-163 | `report_photos` model and migration | db-engineer | 1 | | AC-28, R-7 | done |
| SL-164 | Photo pipeline service: checks, re-encode, face check, thumbnail, files | backend-dev | 2 | SL-161, SL-163 | AC-05, AC-14, AC-19, AC-20, AC-22, AC-23, AC-24, AC-25, AC-28 | done |
| SL-165 | Deploy docs: switch and backups | devops | 2 | | AC-27a, AC-29 | unverified |
| SL-166 | Photo endpoints, switch, `photo_count`, generated API types | backend-dev | 3 | SL-164 | AC-02, AC-04, AC-05, AC-06, AC-10, AC-26, AC-27, AC-27a, AC-30 | done |
| SL-167 | Demo seed photos (drawn, no people or labels) | db-engineer | 3 | SL-164 | AC-32 | done |
| SL-168 | Add photos: picker, face step, preview, blur boxes, crop, caption, reminder | frontend-dev | 4 | SL-162, SL-166 | AC-01, AC-03, AC-04, AC-11, AC-11a, AC-11b, AC-13, AC-17, AC-18, AC-23 | unverified |
| SL-169 | Privacy acceptance suite (faces, metadata, logs, exports) | tester | 4 | SL-166 | AC-06, AC-15, AC-21, AC-30, AC-31 | done |
| SL-170 | Photo strip, viewer, finalized lock, counts, switch | frontend-dev | 5 | SL-168 | AC-02, AC-02a, AC-05, AC-07, AC-08, AC-09, AC-10, AC-27a | unverified |
| SL-171 | Browser tests on phone and desktop | e2e-tester | 6 | SL-170, SL-167 | AC-01, AC-02, AC-05, AC-07, AC-08, AC-10, AC-11, AC-11a, AC-11b, AC-13, AC-15, AC-17, AC-18, AC-20, AC-27a | done |
| SL-174 | Review follow-ups on the server: finalized report refuses documents, photo lock under row lock, temp-file and metadata tests | backend-dev | 6 | | AC-02, AC-02a, AC-06, AC-21 | done |
| SL-175 | Held-out face test set: openly licensed real photos, hand-marked faces, detector measurement | tester | 6 | | AC-15, AC-16 | blocked |
| SL-176 | Browser face passes match the server (full-size 640 px tiles), measured before and after | frontend-dev | 6 | SL-175 | AC-11, AC-11b, AC-16 | blocked |
| SL-182 | Instrument page report history shows the whole photo count pill (issue #535) | frontend-dev | 6 | | AC-10 | todo |
| SL-183 | Reopen prompt keeps space between its buttons and opens in view (issue #538) | frontend-dev | 6 | | AC-02a | todo |
| SL-184 | Say what happens when the connection drops during intake (issue #476, option a) | frontend-dev | 6 | | issue #476 | todo |
| SL-185 | Component tests for the frontend (jsdom and Testing Library) (issue #512) | devops | 6 | | issue #512 | todo |
| SL-190 | Screenshots of every screen for the UX review (desktop, iPad mini, phone), a manual CI workflow | devops | 6 | | | in-review |
| SL-191 | Component tests for the photo strip, viewer and editor, and focus after Drop photo (#521) | frontend-dev | 6 | SL-185 | issue #521 | todo |
| SL-192 | Report photos docs follow-ups from the wave 4 reviews (#521) | chore | 6 | | issue #521 | todo |
| SL-193 | Continue an unfinished report, and reading keeps going when you switch tabs (UX review B1, C1) | frontend-dev | 7 | | issue #554 | todo |
| SL-194 | Ask before leaving the template and other edit forms with unsaved changes (UX review D1) | frontend-dev | 7 | | issue #554 | todo |
| SL-195 | Yes/no fields show "Not stated" when nothing was read; a cleared number saves empty (UX review B5) | frontend-dev | 7 | | issue #554 | todo |
| SL-196 | A failed load says so with Try again: Reports list, saved filters, instrument page (UX review C4, C11, C22) | frontend-dev | 7 | | issue #555 | todo |
| SL-197 | Removing a template field can be undone (UX review D14) | frontend-dev | 7 | | issue #558 | todo |
| SL-198 | Translate again and Include page can be undone on the translation check (UX review B8) | frontend-dev | 7 | | issue #558 | todo |
| SL-199 | Email intake is first in the Admin menu, and Admin opens on it | frontend-dev | 7 | | issue #566 | todo |
| SL-200 | The Reports list status cell wraps its pills, so the photo count is not cut off (UX review should-fix 1) | frontend-dev | 7 | | UX review | todo |
| SL-201 | Discard a new report on Classify and Review (UX review should-fix 8) | frontend-dev | 7 | | issue #558 | todo |
| SL-202 | Back goes where you came from (UX review should-fix 7) | frontend-dev | 7 | | issue #558 | todo |
| SL-203 | Failed loads say so with Try again, part 2 (UX review should-fix 6) | frontend-dev | 7 | | issue #555 | todo |
| SL-204 | Slow readings say still reading, with a clear reason when reading fails (UX review should-fix 5) | frontend-dev | 7 | | issue #555 | todo |
| SL-205 | One name per thing, plain words and one date format (UX review should-fix 18) | frontend-dev | 7 | | issue #557 | todo |
| SL-172 | Reopen a finalized report on the server; refuse field changes while finalized (issue #504) | backend-dev | 2 | | AC-02a | done |
| SL-173 | Edit on a finalized report reopens it (issue #504) | frontend-dev | 2 | SL-172 | AC-02a | unverified |
| SL-186 | Photos decode shrunk first and stop at their own 25 MP pixel ceiling (code review finding 1) | backend-dev | 6 | | AC-23 | in-review |
| SL-187 | Suggested photo tests from the test review: instrument delete, model copy hash, per-instrument photo count, sideways face | tester | 6 | | AC-10, AC-14, AC-28 | in-review |
| SL-188 | Instrument Trend opens on the work dates, table under the chart, no switch (issue #449) | frontend-dev | 6 | | | in-review |
| SL-189 | Browser tests: a large photo with GPS is sent and stored at 2000 px with no metadata; thumbnails only until a photo is opened | e2e-tester | 6 | | AC-19, AC-23, AC-25 | in-review |

Unverified rows: SL-161 (Docker image build not run), SL-162 (the browser detector is first used on a screen in SL-168), SL-165 (the Azure commands were not run), SL-168 (components only until SL-170 puts them on the report page; no look in a browser yet, #521), SL-173 (the flows passed in CI Playwright; no look at the running app, since the build workspace has no browser). SL-170 (the strip and viewer passed in CI Playwright, SL-171, desktop and phone; no look at the running app yet, and the review screen's strip, AC-09, has no browser test).

Wave 6 (2026-12-14): SL-171 and SL-174 merged (#524, #529). SL-171's real-browser face test records one known miss: the browser leaves a face in the `screen.jpg` test image (a face on a monitor), and the server's own face check finds and blurs it. The owner decided this is not a showstopper for demo-ready; SL-176 is the fix. Blocked rows: SL-175 and SL-176 wait on issue #530 (the build workspace cannot reach the openly licensed photo source). The owner deferred both on 2026-12-14; they are not on the path to demo-ready.

Waves: at most three build agents and one migration (SL-163) per wave; the two package tasks (SL-161, SL-162) come first and need the user's approval of the new packages in their PRs. Specs: `docs/tasks/SL-161.yml` to `SL-173.yml`. The migration takes the next free number when SL-163 starts (head on `main` is `0030`; the ledger reserves `0031` to `0033`), and the lead adds its ledger row then. It took `0031_report_photos`; the reserved rows moved up by one.

## Lab manager on the instrument

Issue #450. The owner settled all six questions on 2026-12-15 ("keep it simple as much as possible"): the lab manager is plain text on the instrument, set only in the instrument editor; every report shows its instrument's current value, read-only; the per-report values (`reports.technician_name`) are dropped; nothing is read off forms. Brief and acceptance criteria: [PRODUCT](features/lab-manager/PRODUCT.md); contracts: [API](features/lab-manager/API.md), [data model](features/lab-manager/DATA_MODEL.md); screens: [DESIGN](features/lab-manager/DESIGN.md). Wire names stay as they are (`technician_name` on reports, the `technician` filter and saved-filter key, the CSV column), so saved filters keep working.

| ID | Title | Owner | Wave | Depends on | Acceptance criteria | Status |
|---|---|---|---|---|---|---|
| SL-177 | `instruments.lab_manager` (migration 0032) and demo seeds that stop using `technician_name` | db-engineer | 1 | | AC-12, AC-14 | todo |
| SL-179 | Lab manager on the instrument editor and page, read-only on review, name boxes removed from intake | frontend-dev | 1 | | AC-01, AC-02, AC-05, AC-06 | todo |
| SL-178 | Lab manager read from the instrument on the server: API, filters, CSV, PDF, generated types, tests | backend-dev | 2 | SL-177 | AC-01, AC-03 to AC-11 | todo |
| SL-180 | Browser tests; e2e markers no longer use the per-report name | e2e-tester | 3 | SL-178, SL-179 | AC-01 to AC-08 | todo |
| SL-181 | Drop `reports.technician_name` (migration 0034), **destructive: merges only after the owner's yes on its PR** | db-engineer | 4 | SL-180 | AC-13 | todo |

Order: SL-177 and SL-179 run in parallel (disjoint files; the frontend builds against API.md). SL-177 merges on its own (adds a nullable column; nothing reads it yet). SL-178 starts after SL-177 is merged. SL-178, SL-179 and SL-180 ship in **one PR** on SL-180's branch, because the e2e specs use the per-report name as their marker and neither half passes the e2e suite alone (as SL-172 shipped in SL-173's PR); SL-180.yml therefore also lists SL-178's and SL-179's files, and SL-180 runs only after both are committed, so no two running tasks share a file. The real-app look for SL-179 happens on that branch. SL-181 comes last, after that PR is merged, and its PR waits for the owner's yes. Two migrations instead of one so that the destructive drop is a small PR of its own and never holds up the feature; the migration rules (one per wave, one open migration PR) hold. Specs: `docs/tasks/SL-177.yml` to `SL-181.yml`.

## Fleet fault patterns

The December 12 [product brief](features/fleet-fault-patterns/PRODUCT.md) is the source of the acceptance criteria. Contracts: [API](features/fleet-fault-patterns/API.md) and [data model](features/fleet-fault-patterns/DATA_MODEL.md) (no schema change). Backend only; planned 2026-12-16.

| ID | Title | Owner | Wave | Depends on | Acceptance criteria | Status |
|---|---|---|---|---|---|---|
| SL-206 | Pattern engine, model and Home pattern endpoints, generated API types, tests | backend-dev | 1 | | AC-01 to AC-08, AC-09, AC-10, AC-11, AC-12, AC-13, AC-14, AC-21, AC-22 (API level) | done |
| SL-207 | Vendor summary: preview, PDF and CSV for one institute, privacy tests | backend-dev | 2 | SL-206 | AC-16 (API level), AC-17, AC-18, AC-19, AC-20, AC-21, AC-22, AC-23 | done |

Order: sequential. Both tasks add endpoints, so both touch `backend/app/routers/instrument_models.py`, `backend/app/schemas/fault_patterns.py` and `frontend/src/generated/api-schema.ts` (CI's "Frontend API types match the backend" step regenerates it from the backend's OpenAPI and fails when it is out of date); SL-207 also needs SL-206's engine. Each task writes and runs its own tests; no separate tester task, because every "a tester checks" criterion is a backend test the implementer can write against invented data (the reviewer audits them). Specs: `docs/tasks/SL-206.yml` and `SL-207.yml`.

Conventions: constants `MIN_UNITS = 2`, `WINDOW_DAYS = 90`, `NEW_DAYS = 14`, `HOME_LIMIT = 5` in `backend/app/services/fault_patterns.py` (fixed, no setting, no environment variable). Pattern keys: `category:<category>`, `part-number:<normalized number>`, `part-name:<normalized name>`. Test data: invented model, maker, institution and person names and serial numbers only (`TST-0001` style), never the demo seed's or any real one (AC-22).

### Decisions

| # | Decision | By |
|---|---|---|
| D-1 | Backend first, no screens: AC-09, AC-10, AC-12, AC-13, AC-14 and the preview part of AC-16 are met at the API level (the API returns the "New" mark, the left-out counts and the "more" count); their screen parts wait for the owner's new UI. No file under `frontend/` changes except the generated `api-schema.ts`, which CI requires. | lead, 2026-12-16 |
| D-2 | Nothing stored (R-7): no migration, no table, no new package (reportlab is already there). | lead, 2026-12-16 |
| D-3 | Computed on read from finalized repair reports with the existing fields; the repairs query and the fault-category reading are shared with `services/model_reliability.py`, whose figures stay the same (AC-11). | lead, 2026-12-16 |
| D-4 | The vendor summary passes free text through `services/privacy.scrub_text` again (AC-18) and lists one institution's units only (R-10, AC-23). | lead, 2026-12-16 |
| D-5 | Patterns get their own endpoint (`GET /instrument-models/{id}/fault-patterns`) instead of new fields on `/reliability`, so the Reliability response cannot change (AC-11). Home gets `GET /home/fault-patterns` rather than a field on `/home/summary`, so Home's existing figures are untouched and the card can load on its own. | architect |
| D-6 | A pattern is defined by anchors: a repair whose 90 days before it hold repairs on 2 or more units. A key is active when an anchor is in the last 90 days; the pattern runs from the start of its oldest active anchor's window to the key's newest repair. This keeps one pattern per key (AC-05), lets a further repair on an affected unit grow it rather than end it, and bounds it to 180 days. Repairs considered: report dates from today - 180 days to today. | architect |
| D-7 | R-5 is not transitive (a row with no number can match rows with two different numbers by name). A row without a number joins a numbered key only when its name maps to exactly one number on that model; otherwise it keys by name. Names and numbers compare without whitespace, ignoring case. Rows with no part name are skipped, as the fleet analytics does. | architect |
| D-8 | Left-out counts (AC-06): repairs with no date (all time) and dated after today; and, among the repairs considered (last 180 days), those with no fault category and those with no parts table (`components_replaced` missing or not a list; an empty list is a table with no parts). | architect |
| D-9 | A unit's institution is the `institution` place on its place chain; units with none form a group "No institute recorded", selectable as `institution=none`. When all affected units are in one group the summary uses it without the parameter (the AC-23 pre-pick). | architect |
| D-10 | The summary's dates are those of the listed (this institute's) rows only, and the serial numbers and names of other groups are removed from free text after the scrub, so nothing about units elsewhere leaks beyond their count (AC-23). Instrument names are not in the summary (AC-17 asks for serial numbers; names can hold internal words). On screen and in the files, an institution is called "Institute" (UI wording convention). | architect |
| D-11 | The summary preview is its own JSON endpoint built by the same code as the PDF and CSV, so it shows exactly what the files hold (AC-16). The CSV holds the rows only; the "more units elsewhere" line and the left-out note are in the preview and the PDF. File names carry only the date. | architect |

Known limits: `scrub_text` does not recognise a work-order number or an arbitrary name written in running text without a role label (the brief asks for the same scrub as stored values, R-9); the PDF uses the report PDF's fonts. Added after SL-207: the vendor summary also removes the listed reports' own technician and lab manager names (whole, case ignored; each part of 3 or more letters only as written) and each email sender's label and address (whole, case ignored), so a part of a name equal to an ordinary capitalised word is also removed; a name written with a Hebrew one-letter prefix (ו, ה, ב, כ, ל, מ, ש) is not caught; other institutes' serial numbers and names are removed as substrings, so a short name can cut into a longer word; part numbers are not scrubbed (stored values, as the contract lists them).

### Contract change requests

| Date | From | Change | Status |
|---|---|---|---|

## Repeat repair flag

The December 13 [product brief](features/repeat-repair-flag/PRODUCT.md) is the source of the acceptance criteria. Contracts: [API](features/repeat-repair-flag/API.md) and [data model](features/repeat-repair-flag/DATA_MODEL.md) (no schema change). Backend only; planned 2026-12-16.

| ID | Title | Owner | Wave | Depends on | Acceptance criteria | Status |
|---|---|---|---|---|---|---|
| SL-208 | Repeat repair engine, window setting, instrument, report, model and Home endpoints, generated API types, tests | backend-dev | 1 | | AC-01 to AC-11, AC-13 to AC-18, AC-20 to AC-22, AC-24 (screens at API level) | done |
| SL-209 | Demo seed with invented instruments: a repeat by fault category, one by part only, one outside the window, one that cannot be compared | db-engineer | 2 | SL-208 | AC-23 | done |

Order: sequential. SL-209's test reads the seeded data back through SL-208's engine to prove each state shows, so it starts after SL-208 is merged; the two tasks share no file. Each task writes and runs its own tests; no separate tester task (every criterion is a backend test against invented data; the reviewer audits them). Specs: `docs/tasks/SL-208.yml` and `SL-209.yml`.

Conventions: setting `REPEAT_REPAIR_WINDOW_DAYS` (`Settings.repeat_repair_window_days`), default 365, a whole number of at least 1 (else the app refuses to start), documented in `backend/.env.example`; no deploy script change (the default applies until the owner sets it). Constants `HOME_DAYS = 30` and `HOME_LIMIT = 6` in `backend/app/services/repeat_repairs.py` (fixed); the share's minimum reuses `model_reliability.MIN_REPAIRS` (3). Service functions take `window_days` and `today` as arguments; the router passes the setting and `date.today()`. Test data: invented model, maker and instrument names and `TST-0001` style serial numbers only, never the demo seed's or any real one (AC-22).

### Decisions

| # | Decision | By |
|---|---|---|
| D-1 | Backend first, no screens: AC-02, AC-03, AC-06, AC-07, AC-09 to AC-11 (display), AC-13 to AC-15 are met at the API level (the API returns what those screens show). AC-12 (relabel "repeat fault" to "recurring on one unit") is frontend-only and waits. No file under `frontend/` changes except the generated `api-schema.ts`, which CI requires. All UI goes to the external UI developer; a new UI is coming. | owner, 2026-12-16 |
| D-2 | Nothing stored (R-6): no migration, no table, no new package. The demo seed (SL-209) writes rows into existing tables only. | owner, 2026-12-16 |
| D-3 | AC-17 is decided in the brief: a second repair visit (for example to fit a part that was on order) is flagged. No manual "planned" mark. | owner, 2026-12-16 |
| D-4 | Same repairs as Reliability and fleet patterns (finalized, `report_type` repair). The base query moves into a helper in `services/model_reliability.py` that has no model filter, so an instrument with no model is checked too; `finalized_repairs_query` builds on it and its results do not change (`test_model_reliability.py` and the fleet tests pass unchanged). | architect |
| D-5 | New endpoints, no new fields on existing ones: `GET /instruments/{id}/repeat-repairs`, `GET /reports/{id}/repeat-repair`, `GET /instrument-models/{id}/repeat-repairs`, `GET /home/repeat-repairs`. The model figures get their own endpoint rather than fields on `/reliability`, so the Reliability response and its figures cannot change (as fleet D-5). All four live in one new router, `routers/repeat_repairs.py`, so the busy `reports.py` and `instruments.py` routers are not touched; `main.py` gets one include line. | lead, 2026-12-16 (new endpoints); architect (paths, one router) |
| D-6 | Match rule reconciled with fleet patterns (R-11): the category reading, the parts row reader and the normalization are the fleet engine's (made public in `services/fault_patterns.py` as `part_rows` and `normalized`, behaviour unchanged). Two rows are one part when both numbers are present and equal, otherwise when the names are equal (R-3). Fleet D-7's "a numberless row joins a number only when its name has exactly one number on the model" is a grouping rule; a repeat compares two reports, so R-3 is applied directly. The only difference: a numberless row whose name carries two or more numbers on the model matches by name here, and stays apart there. | architect |
| D-7 | Dates: service date is `report_date`; a later repair's start is `fault_noticed_date` when set and not after its `report_date`, else `report_date`. A pair needs the earlier service date strictly before the later one (R-7, no same-day pairs) and on or before the later start, with the start at most the window after it. A fault noticed before the earlier repair's service date does not pair with that repair. `days_between` shown is between the two service dates. | architect |
| D-8 | Not checked (AC-11, AC-21): no report date, or nothing to compare (no fault category and no usable parts row; an empty, missing or non-list parts table is no parts). The model's n (AC-09) is the checked repairs; the share is withheld while n is below 3. A dated later repair left unpaired while a candidate in the window, or the repair itself, had nothing to compare is listed once as "could not compare" (AC-23), with the side that had nothing. | architect |
| D-9 | Home period: the later repair's `finalized_at` is on or after 00:00 UTC of today minus 30 days, as `/home/summary` counts. A finalized repair with no `finalized_at` is not listed. Order: finalized newest first. `?all=true` returns every row of the period for the "see all" link. | architect |
| D-10 | The report endpoint answers for any report (`checked: false` with a reason for a draft, a PM or installation report, a repair with no date or nothing to compare), so the report page can always call it; 404 only for an unknown report. | architect |

### Waits for the new UI

The instrument page's "Repeat repairs" notice and the "Repeat repair" mark in its report history (AC-02 to AC-04), the two report-page lines (AC-06, AC-07), the model page's repeat-repairs line, per-unit column and not-checked note (AC-09 to AC-11), the relabel of the "repeat fault" tag to "recurring on one unit" in `frontend/src/components/ModelReliabilitySection.tsx` (AC-12), and the Home card with its "see all" link (AC-13 to AC-15). The review-screen hint (AC-19) is `later` in the brief and not planned. The lead files one issue for these: #683.

### Contract change requests

| Date | From | Change | Status |
|---|---|---|---|
| 2027-01-01 | owner | Uploads accept `.csv` only for now: an `.xlsx` gets `415` asking for `.csv` (a crafted `.xlsx` can use gigabytes of memory in openpyxl); the reader stays, switched off, for #681 | done (API.md) |
| 2027-01-01 | reviewer | "Three upload endpoints" is two (reservations, instrument-list suggestions); the editor-only write endpoints are those two plus PUT and DELETE on matches | done (API.md) |
| 2027-01-01 | backend-dev | A required `ID`, `Asset ID` or `Status` longer than its 64-character column makes the row `missing_value` | done (API.md) |
| 2027-01-01 | backend-dev | `BookitMatchOut.reservations` and `UnmatchedAssetOut.reservations` count every status; a month's `reservations` in the usage figure counts only reservations that count as use | done (API.md) |

## iOS review, fault category accept level, re-read compare (issues #644, #645, #643)

Planned 2026-12-21 from the three issue specs; the owner decisions in them are fixed. Acceptance IDs: `AC-644-n`, `AC-645-n` and `AC-643-n` are the numbered acceptance criteria of each issue (for #645 they are numbered below). Contracts for #643: [API](features/reread-compare/API.md), [data model](features/reread-compare/DATA_MODEL.md). #644 and #645 have no feature folder: #644 changes no API, and #645's only contract change (two optional keys on a template field) is written under its conventions below.

| ID | Title | Owner | Wave | Depends on | Acceptance criteria | Status |
|---|---|---|---|---|---|---|
| SL-220 | iOS Playwright coverage: iPad projects (Chromium on every PR, WebKit in the scheduled job), rotation and iOS layout tests for iPhone and iPad | e2e-tester | 1 | | AC-644-1 (test), AC-644-2, AC-644-3 (tests), AC-644-4 (test) | todo |
| SL-221 | iOS layout fixes: rotation, `100vh`, 16px form controls, hover guard, `viewport-fit` | frontend-dev | 2 | SL-220 | AC-644-1, AC-644-3, AC-644-4, AC-644-5, AC-644-6 | todo |
| SL-222 | Template field "inferred by the model" with an accept level: schema, seed, data migration 0033 for existing templates and report snapshots, generated API types, tests | db-engineer | 1 | | AC-645-1 (data), AC-645-4, AC-645-6, AC-645-8 | todo |
| SL-223 | Review uses the accept level ("not sure" badge, no forced flag, no finalize prompt); template editor checkbox and accept level; e2e specs updated | frontend-dev | 3 | SL-221, SL-222 | AC-645-1 to AC-645-5, AC-645-7 | todo |
| SL-224 | Re-read API: translate `reread`, extract `preview`, apply endpoint, translation-in-force rules, Accuracy ignores previews, tests, generated API types | backend-dev | 2 | SL-222 | AC-643-2, AC-643-4 (server), AC-643-5, AC-643-7, AC-643-8 (API) | todo |
| SL-225 | "Re-read this document" on Review: Edit confirm on finalized, translation review, comparison view, apply and cancel; Vitest and e2e | frontend-dev | 4 | SL-223, SL-224 | AC-643-1 to AC-643-6, AC-643-8 (screen) | todo |

**PRs and merge order.** Four PRs, merged in this order: (A) #644 = SL-220 + SL-221 on SL-221's branch; (B) #645 = SL-222 + SL-223 on SL-223's branch; (C) SL-224; (D) SL-225. A and B are pairs because neither half passes CI alone: SL-220's tests fail until SL-221's fixes are in, and SL-222's seed change breaks `person-fields.spec.ts` and the review specs until SL-223 updates them (as SL-178 to SL-180 shipped in one PR). So SL-221.yml also lists SL-220's files, SL-223.yml lists SL-222's, and the second task of a pair starts from the first one's commit, on its own branch made from it.

**Waves.** W1: SL-220 and SL-222 (disjoint; one migration). W2: SL-221 and SL-224 (disjoint; SL-224's worktree starts from SL-222's commit so its `api-schema.ts` already holds SL-222's change; its PR is stacked on PR B and retargeted to `main` after B merges). W3: SL-223 (after SL-221: both touch `05-review-and-processing.css` and the visual baselines). W4: SL-225 (after SL-223 and SL-224: `ReviewScreen.tsx`, `App.css`, `api/types.ts`). #645 and #643 both change `ReviewScreen.tsx`, so they never run at the same time.

**How the WebKit tests run and are observed (SL-220, SL-221).** Only Chromium is installed in the agents' sandbox, so agents run the Chromium projects (`chromium`, `phone`, the new `ipad`) locally and cannot run WebKit. WebKit runs in CI's `webkit` job, which runs only on the schedule and on "Run workflow" (`workflow_dispatch`). The lead pushes SL-220's branch and starts "Run workflow" on it to observe the WebKit results before the fixes (the rotation reproduction, AC-644-1), and again on SL-221's branch after them; both run links go in PR A. The `webkit` job's command must also run the new `ipad-webkit` project: a one-line change to `.github/workflows/test.yml`, which is devops' area. It is in SL-220's `files_touched`; the lead has `devops` (or `chore`, with the exact line) make it on SL-220's branch, or allows SL-220 to make it and says so in the PR.

**Needs a real device (stays unverified in CI; the owner checks on an iPad and an iPhone after PR A):** rotation in Safari and in Home Screen mode (if WebKit emulation does not reproduce the bug, AC-644-1's reproduction is recorded as "not reproducible in emulation" and the fix is judged on the device); safe-area padding with `viewport-fit=cover` (notch, home indicator, landscape side insets); the real Safari focus zoom on a small input; a hover style sticking after a tap; the visible-height difference behind `100vh` (emulation gives `100vh` equal to the window height, so tests check the CSS rules, not the pixels).

### Conventions

- **iOS (#644):** new CSS goes in `frontend/src/styles/16-ios-touch.css` (imported from `App.css`); every `:hover` rule sits inside `@media (hover: hover)`; full-height rules use `100dvh` with a `100vh` line before it as the fallback; on touch screens `input`, `select` and `textarea` are at least 16px. Playwright tags: `@ipad` (new projects `ipad`: Chromium, iPad-sized touch viewport, runs on every PR; `ipad-webkit`: WebKit `iPad Pro 11` profile, scheduled job only, behind `E2E_WEBKIT=1` like `phone-webkit`); iPhone checks keep `@phone`, so they run in `phone` and `phone-webkit`. The desktop `chromium` project ignores `@ipad`.
- **Template field (#645):** two new optional keys on a field of `field_schema.fields` and on `TemplateFieldIn`: `inferred_by_model: bool = false` and `accept_level: float | null = null` (a fraction, `0 < accept_level <= 1`). Stored only when set (like `filled_by_person` and `optional`). Validation (422): `inferred_by_model` and `filled_by_person` both true; `accept_level` without `inferred_by_model`; `accept_level` out of range. Template import uses the same schema, so it validates the same way. Review rule for an inferred field: level = `accept_level` or the global `field_confidence_threshold` (0.70); confidence below the level, or a known confidence with an empty value (unless `optional`), is flagged; from the level up to the global threshold the field is accepted and shows a "not sure" badge (warn colour, no "review", no Mark as checked); at or above the global threshold it shows as a normal confident reading. With no confidence known (a saved report) it is not flagged, like any other field. Fault category in both repair templates: `inferred_by_model: true`, `accept_level: 0.6`, no `filled_by_person`. Serial number: unchanged.
- **Migration (#645):** `0033_inferred_by_model` (`down_revision = "0032_instrument_lab_manager"`), data only, modelled on `0005_filled_by_person`: in `report_templates.field_schema` of repair templates and in `reports.template_snapshot` whose `report_type` is `repair`, a field named `fault_category` with `filled_by_person: true` loses that key and gets `inferred_by_model: true, accept_level: 0.6`; the downgrade reverses exactly that. Its own round-trip test (`backend/tests/test_migration_inferred_by_model.py`, like `test_migration_lab_manager.py`). No existing test hard-codes the Alembic head (checked: `test_migration_lab_manager.py` upgrades to `head`, `test_migration_email_intake.py` reads the head from the script directory), so none needs a change.
- **Re-read (#643):** as in its [API](features/reread-compare/API.md). New CSS in `frontend/src/styles/17-reread-compare.css`. Each re-read is one translation job (only when an accepted translation is in force) plus one extraction job, within the daily cap.

### AC-645 numbering (from the issue)

AC-645-1 three bands (below 60%, 60 to 70%, 70% and above); AC-645-2 finalizing with an unsure category does not prompt; AC-645-3 a finalized report reopened with Edit does not force-flag fault category; AC-645-4 serial number unchanged; AC-645-5 Accuracy figure unchanged (an edit still counts as a correction); AC-645-6 existing databases get the template update; AC-645-7 template editor: new checkbox, optional accept level shown when ticked, clearer wording on "filled by a person" (owner decision 7); AC-645-8 the two settings are never combined on one field (owner decision 1).

### Decisions

| # | Decision | By |
|---|---|---|
| D-1 | `viewport-fit=cover` is added to the viewport meta (AC-644-5), together with safe-area side padding on the shell in landscape, because the CSS already uses `env(safe-area-inset-*)` and those paddings do nothing without it. If the device check shows content under the notch or the home indicator that cannot be padded simply, SL-221 leaves it out and records why here. | architect (assumed) |
| D-2 | PR #257 (open since 2026-11-09: 16px controls on phones, `phone-input-size.spec.ts`) is taken over: SL-220 ports its spec and SL-221 its CSS idea (to touch screens of any width, iPad included). The lead closes #257 when PR A merges. Its `phone-small` project is not part of this plan. | architect (assumed) |
| D-3 | The #645 migration also updates the template snapshot of existing repair reports (the flag is review behaviour, not the field list; without it AC-645-3 fails on every existing report). | architect (assumed) |
| D-4 | "No reading" (owner decision 4) means a known confidence with an empty value; a field with no confidence at all (saved reports carry none) is not flagged, so AC-645-3 holds. | architect (assumed) |
| D-5 | #643 keeps the preview on its job (`extraction_jobs.params`), so no migration; preview jobs are left out of the Accuracy reading. | architect |
| D-6 | #643: a new translation accepted during a re-read takes effect when accepted (AC-643-4, "reviewed as today"); Cancel after that keeps it and drops only the field choices. The owner answered "start now, as you recommend" on 2026-12-21, i.e. this option. | owner |
| D-7 | #643: "in review" means status `extracted` or `in_review`; the re-read button is disabled while the screen has unsaved edits ("Save your changes first"); "both agree" uses the review screen's existing value comparison; the service date is one of the compared fields; the translation step runs only when an accepted translation is in force. | architect (assumed) |
| D-8 | Unfixed #644 findings are listed by SL-220 and SL-221 under `Requests:`; the lead files each as an issue labelled `behavior` or `ui` (AC-644-6). | architect |
| D-9 | Ledger: 0033 is reserved for SL-181 in the migration ledger above. This plan takes 0033 for SL-222 because it merges first; the lead moves SL-181 to 0034 and the later rows up by one (the architect does not edit that section). | architect |

### Contract change requests

| Date | From | Change | Status |
|---|---|---|---|

## BookitLab usage upload

The December 31 [product brief](features/bookit-usage/PRODUCT.md) (task SL-233) is the source of the acceptance criteria. Contracts: [API](features/bookit-usage/API.md) and [data model](features/bookit-usage/DATA_MODEL.md). Backend only; planned 2026-12-31 (spec SL-234) after the owner said "Start building".

| ID | Title | Owner | Wave | Depends on | Acceptance criteria | Status |
|---|---|---|---|---|---|---|
| SL-235 | New packages `openpyxl` and `defusedxml` for reading `.xlsx` uploads | lead (direct) | 1 | | AC-01 (`.xlsx`) | done |
| SL-236 | Migration 0034 (`instruments.bookit_asset_id`, table `bookit_reservations`), models, invented-data demo seed, tests | db-engineer | 1 | | AC-04, AC-05 (data), AC-09 (no column for dropped data) | done |
| SL-237 | Reading the files, reservation upload, instrument list suggestions, confirm and clear matches, matches and unmatched lists, not-counted status setting, router, generated API types, tests | backend-dev | 2 | SL-235, SL-236 | AC-01 to AC-05, AC-05a, AC-09, AC-10 | done (CSV only for now, owner decision 2027-01-01; Excel back in #681) |
| SL-238 | Figures: hours per month per instrument, repairs per 100 hours per model, booked hours inside a repair's downtime; `DEMO.md` with invented sample files; generated API types, tests | backend-dev | 3 | SL-237 | AC-06, AC-07, AC-08 | done |
| SL-239 | Invented sample BookitLab export files (reservations and instrument list, `.xlsx` and `.csv`) and their generator, to try the uploads | lead (direct) | 2 | SL-235 | AC-01, AC-05a, AC-09 (sample data) | done |

Order: W1 runs SL-235 and SL-236 in parallel (disjoint files; one migration). SL-237 starts from both merged. SL-238 follows SL-237: both change the new router, its schemas and `api-schema.ts`. Each task writes and runs its own tests with invented data only (`TST-` serials and asset IDs, `Invented ...` names); no separate tester task. Specs: `docs/tasks/SL-235.yml` to `SL-238.yml`. Migration 0034 needs the coordinator's (or the owner's) approval before SL-236 merges: it adds a column and a table, alters no existing row, and is reversible.

Conventions: setting `BOOKIT_NOT_COUNTED_STATUSES` (`Settings.bookit_not_counted_statuses`), default `Cancelled,Canceled,Rejected,No Show,No-Show,NoShow`, comma separated, compared trimmed and ignoring case, documented in `backend/.env.example`; no deploy script change. Constants `MAX_UPLOAD_BYTES = 10 MB` and `MAX_ROWS = 50_000` in `backend/app/services/bookit_import.py`. Modules: `models/bookit.py`, `services/bookit_import.py` (reading, upload, suggestions, matches; SL-237), `services/bookit_usage.py` (figures; SL-238), `schemas/bookit_usage.py`, `routers/bookit_usage.py`. Service functions take the not-counted statuses (and, for figures, nothing time-dependent) as arguments; the router passes the setting.

### Privacy and security

- **What comes in**: an editor's upload of a BookitLab export (`.xlsx` or `.csv`), at most 10 MB and 50 000 rows. Nothing leaves the app: no call to BookitLab, no outside service, no Claude call.
- **Validated**: format by content (zip signature, else text), heading allowlist, per-cell parsing with row-level rejection; `.xlsx` read with openpyxl in read-only mode with `defusedxml` installed (safe XML parsing); body size capped while reading.
- **Dropped at read time** (AC-09, R-3): every column outside the allowlist in API.md, including `Booked By` (both), `User Group`, `AD Group`, `BudgetID`, `Remarks`, `Acc.Service`, `Instrument expert/s`, `Contact person/s`. Never stored, logged or returned.
- **Files not kept** (AC-10): parsed in memory, dropped at the end of the request.
- **Logged**: upload kind, byte size and counts only. **Secrets**: none.

### Decisions

| # | Decision | By |
|---|---|---|
| D-1 | Backend first, no screens: every criterion is met at the API level. No file under `frontend/` changes except the generated `api-schema.ts`, which CI requires. | owner (brief non-goal, 2026-12-31; UI to the external developer, 2026-12-16) |
| D-2 | `.xlsx` is read with `openpyxl` (read-only); `defusedxml` is added too, which openpyxl uses automatically, because the files are uploads. Both pinned in `backend/requirements.txt` as their own early task (SL-235). `.csv` needs no package. Old `.xls` is refused. | architect (new packages allowed: owner, 2026-12-16) |
| D-3 | One migration, 0034: a nullable unique column with no default and no backfill, and a new table. No existing row changes; reversible. | architect; approval of the migration: coordinator or owner (owner rule, 2026-12-16) |
| D-4 | Not stored: the files, the instrument list suggestions, the figures, any upload history (AC-05a, AC-10). | brief |
| D-5 | New endpoints only, all in one new router `routers/bookit_usage.py`; existing responses (`InstrumentOut`, `/reliability`, `/reports/{id}`) do not change, so the Asset ID is read through `/bookit/matches`. | architect |
| D-6 | `bookit_reservations.instrument_id` is a copy of the match, set on upload from the current matches and updated in the same transaction when a match is confirmed or cleared; `asset_id` stays the source. `ON DELETE SET NULL`, and no relationship collection on `Instrument`, so instrument loading and deleting are unchanged. | architect |
| D-7 | AC-02 upsert: `INSERT ... ON CONFLICT (bookit_id) DO UPDATE WHERE` the incoming `Last Modified At` is newer; a blank incoming date never updates; a stored blank is updated by a dated row. Same `ID` twice in one file: the newest wins. Safe under two concurrent uploads. | architect |
| D-8 | Times are stored without a time zone, as the Israel wall-clock time the export holds (R-5). Months, covered dates and downtime windows are all local, so no conversion and no `tzdata` dependency. Text dates are day first. | architect |
| D-9 | Roles (R-6): none exist today, so nothing is refused for a role. The write endpoints are listed in `EDITOR_ONLY_PATHS` in the router for the later per-user sign-in. | architect |
| D-10 | Hours per month (AC-06): a reservation's `Duration (H)` goes wholly to the month of its start. The covered range is from the earliest start to the latest end of the instrument's reservations, any status. | architect |
| D-11 | Booked hours in downtime (AC-08): the window is the report's downtime span (same known rule as its downtime), in calendar time, from 00:00 or 12:00 of the fault date to 12:00 or 24:00 of the service date by half; a reservation adds its hours in proportion to its overlap. The answer also gives `not_counted_hours` (cancelled, rejected, no-show in the window), since those show what a repair took away; the lead may drop the field before SL-238 starts. | architect |
| D-12 | Instrument list headings, checked by the lead against the owner's heading row (2026-12-31): `Bookitlab Asset ID`, `Name`, `Brand barcode number`; nothing else is read (people columns never). | architect, lead |
| D-13 | "Status not seen before" (R-4): a status value that no reservation stored before the upload had. Every upload lists all its status values with counts and whether each counts, so the first upload shows the whole list. | architect |
| D-14 | Limits: 10 MB body, 50 000 data rows. The size cap reuses the capped-body pattern of `routers/report_templates.py` in the new router, with its own limit, so `report_templates.py` is not touched. | architect |
| D-15 | Repairs per 100 hours (AC-07): each instrument with usage counts its finalized repairs (Reliability filter) dated inside its own covered period, over its counted hours. Withheld below `MIN_REPAIRS` (3) or with no hours; the instruments without usage are listed as the note. | architect |
| D-16 | Build order within SL-238 follows Q3: AC-06, then AC-07, then AC-08. | lead (Q3, 2026-12-31) |

### Waits for the new UI

The upload dialogs for the reservation export and the instrument list, with the counts and status values (AC-01 to AC-03); the match review screen with confirm, change and clear per suggestion, and the unmatched list (AC-04, AC-05, AC-05a); the instrument page's hours-per-month chart next to repairs and downtime (AC-06); the model page's repairs-per-100-hours figure and note (AC-07); the report page's booked-hours line (AC-08). The lead files one issue for these.

### Contract change requests

| Date | From | Change | Status |
|---|---|---|---|

## Admin groups and the instrument timeline (issues #675, #677)

Owner requests of December 31, 2026 (voice call), queued after the BookitLab usage upload and started on January 1, 2027 with about 750k tokens allowed for both. No backend, contract or migration change; both are UI tasks checked in the running app at phone, tablet and desktop widths. They are built in order because four browser test files overlap.

| ID | Title | Owner | Wave | Depends on | Acceptance | Status |
|---|---|---|---|---|---|---|
| SL-240 | Admin in three groups (Intake, Setup, General); Templates and Instruments only under Admin; Help and About; no Appearance | frontend-dev, then e2e-tester | 1 | none | `docs/tasks/SL-240.yml` (issue #675) | unverified: merged in #687; CI browser tests green at phone, tablet and desktop widths, but nobody has looked at the screenshots or the running screen (the build environment can't download CI files) |
| SL-241 | The instrument page's work timeline lists undated reports, opens a report from its row and shows photo counts; Report history removed | frontend-dev, then e2e-tester | 2 | SL-240 | `docs/tasks/SL-241.yml` (issue #677) | unverified: merged in #689; CI browser tests green at 390 and 1280 px, but nobody has looked at the screenshots or the running screen |

## Local model provider (SL-214)

| ID | Title | Owner | Wave | Depends on | Acceptance | Status |
|---|---|---|---|---|---|---|
| SL-214 | Local selectable model provider and per-task routing | backend-dev / frontend-dev | 1 | none | docs/tasks/SL-214.yml; Setup placement prepared on provisional SL-240; refresh merged main before publication | unverified: merged in #408 on the owner's word ("Merge now, test later"); the live Claude API and Claude Code CLI reads are #694 |

## Drop the server face check (SL-242)

Owner request of January 1, 2027: the server no longer checks report photos for faces; the browser's blur before upload stays. OpenCV and NumPy leave the image.

| ID | Title | Owner | Wave | Depends on | Acceptance | Status |
|---|---|---|---|---|---|---|
| SL-242 | Report photos: drop the server face check, with OpenCV and NumPy; the browser blur stays | lead | 1 | none | `docs/tasks/SL-242.yml` | blocked: PR #695 parked as a draft until SL-176 (the browser also blurs faces on screens); owner, Jan 2: "Keep holding" |

## Flaky phone test and review suggestions (SL-243, SL-244)

Owner pick of January 2, 2027 ("Flaky test, then badge"), each its own PR.

| ID | Title | Owner | Wave | Depends on | Acceptance | Status |
|---|---|---|---|---|---|---|
| SL-243 | Flaky phone test: Home after the top-bar name opens the report the test seeded | lead | 1 | none | `docs/tasks/SL-243.yml` (issue #674) | done: merged in #697; the phone test passed in CI |
| SL-244 | No "checked" badge on a field nobody marked; Delete banners scroll into view again | lead | 1 | none | `docs/tasks/SL-244.yml` (issue #634) | unverified: merged in #698; component tests green, nobody has looked at the badge or the banners in the running app |

## Email polling, day-first dates, iPad layout (SL-245 to SL-247)

Owner pick of January 2, 2027 ("Yes, in that order"), each its own PR. UI fixes on the current app are now the team's to build (owner, January 2).

| ID | Title | Owner | Wave | Depends on | Acceptance | Status |
|---|---|---|---|---|---|---|
| SL-245 | Email intake: say why automatic checks stopped; the setup script names the cause | lead | 1 | none | `docs/tasks/SL-245.yml` (issue #627) | unverified: merged in #701; the cause is on Azure, so the owner runs `setup-email-intake.sh sl-test status` and the command it names; nobody has looked at the new line on the screen |
| SL-246 | Dates day-first across the app (13/08/2026); the API keeps ISO | lead | 1 | none | `docs/tasks/SL-246.yml` (issue #360) | unverified: merged in #702; unit and browser tests green, nobody has looked at the dates on the running screen; the receipt email and PDF exports are #704 |
| SL-247 | iPad and phone layout fixes | lead | 1 | SL-246 | `docs/tasks/SL-247.yml` (issues #626, #647, #648, #651, #652, #653) | unverified: merged in #703; a browser test measures each fix at iPad mini and phone sizes in Chromium, nobody has looked on an iPad; the New report gap (#626) was already gone |

## Admin home page of cards (SL-248)

Owner request of January 2, 2027: make Admin more user friendly, for example cards for each group; "Build it" to the coordinator's proposal (a home page of cards, one section per group, live status, attention first, About as a footer line).

| ID | Title | Owner | Wave | Depends on | Acceptance | Status |
|---|---|---|---|---|---|---|
| SL-248 | Admin opens on a page of cards, one section per group, a card per tool with its live status | lead | 1 | none | `docs/tasks/SL-248.yml` | unverified: merged in #707 after a UX review from the code; browser tests measure the cards at phone, iPad and desktop widths, nobody has looked at the running screen |
| SL-249 | Instrument page: a Summary column in the Work dates table under the timeline | lead | 1 | none | `docs/tasks/SL-249.yml` (issue #708) | unverified: merged in #710; backend, component and browser tests green at phone, iPad and desktop widths, nobody has looked at the running screen |
| SL-250 | Admin > Instruments on a phone: the four tabs no longer run together | lead | 1 | none | `docs/tasks/SL-250.yml` (issue #712) | todo |

