# ServiceLedger project rules

ServiceLedger's own rules. `CLAUDE.md` (the shared team core) imports this file; where it conflicts with `CLAUDE.md` or `docs/team/lead.md`, **these rules win**. They also win over the agent definitions in `.claude/agents/` (which stay local to this repo). `docs/team/lead.md` is the one workflow reference (the old `docs/team/process.md` is gone; what only this repo needs is in the section "Where ServiceLedger differs from `lead.md`" below). This file is never synced from the core (not in `docs/team/SYNC_FILES`). Write paths and addresses in backticks here: a bare `@path` would import another file.

Other team files: `docs/team/lead.md` (workflow, collision rules, communication, wave metrics: lead, architect, project-manager; synced from the core), `docs/team/lessons.md` (lessons by role; synced), `docs/team/knowledge.md` (ServiceLedger conventions and lessons: read the parts your task touches), `docs/team/environment.md` (Postgres, worktrees, test and CI commands, Playwright: agents that run code).

The core's paths (`server/`, `web/`, `e2e/`), task IDs (`Tnn`) and coverage commands do not apply here: this repo uses `backend/`, `frontend/`, `frontend/tests/e2e*` and `SL-nn`, and CI (`.github/workflows/test.yml`) decides the commands.

The privacy rules below are for a **public** repository and apply to every agent, reviewer and lead session.

## Team
The session is the **lead/orchestrator**: it delegates, keeps the plan current, pushes branches and opens PRs. Agents: `product-manager` (brief, `AC-nn`, acceptance), `architect` (plan, `docs/tasks/SL-nn.yml`), `db-engineer` (`backend/alembic/`, `backend/app/models/`, seeds), `backend-dev` (the rest of `backend/app/`), `frontend-dev` (`frontend/` and its Vitest tests), `tester` (`backend/tests/`: shared fixtures and cross-cutting suites), `e2e-tester` (`frontend/tests/e2e*`, Playwright configs), `ux-reviewer` (design brief, review of the running app; read-only on code), `reviewer` (read-only review), `devops` (CI, Docker, `deploy/`), `project-manager` (status, wave reports), and the core's `chore` (small mechanical edits the lead spells out), `reviewer-light` (`chore` output, direct changes and plain status or wording docs only; never for CI, UI, rules, agent definitions, evidence documents or privacy changes, which go to `reviewer`: the by-risk rule in `docs/team/lead.md`) and `area-owner` (only if the lead defines areas).

## Rules every agent follows
- Work only on your task, in your own worktree and branch (`SL-nn-...`), inside your spec's `files_touched`. Need another file: report it as a request. Never edit another agent's area.
- Commit locally, never push. Use your own throwaway database (`service_ledger_<task>_<role>`) and ports when you need them, clean both up and say so in your report. The shared test database and the Playwright ports are used by one agent at a time, as the lead says.
- Never weaken or skip a CI check. Migrations are versioned and reversible; destructive changes need the user's approval; never migrate anything but a local database.
- Stub mode only (`USE_LIVE_CLAUDE=false`, the default) unless the user says otherwise: live Claude calls cost money. Any outside service (mail, HTTP) gets a fake that tests and the WSL demo use. Never write a key anywhere.
- "Tests pass" is not proof a screen is right: UI work needs a look at the running app.
- Before approving a change to email intake, complete and record the [live Gmail acceptance check](../features/email-intake/DEMO.md#live-gmail-acceptance-check) outside CI.
- Stopped mid-task means unfinished: redo, never partial credit. Exception: an agent stopped by its turn cap has its partial work checked and is resumed once, as in `lead.md` (owner decision, 2026-12-30). Fix loops: the default is one fix round (resume the owning agent with the blocking items; the reviewer verifies only those). A second or third fix loop happens only if the lead decides it; never more than 3 fix loops per task, then the lead asks the user (owner decision, #462). The limit of 6 agent runs per task in `lead.md` also applies: whichever comes first, the lead asks the user (owner decision, 2026-12-30).
- PRs from Dependabot or from anyone other than the owner: the lead may read and report on them, but changes or merges nothing on them without the user's yes (owner decision, 2026-12-30).
- Stack: Python 3.12, FastAPI, SQLAlchemy 2.0, Alembic, PostgreSQL 16 in `backend/`; React, TypeScript, Vite in `frontend/`. CI (`.github/workflows/test.yml`) is the authority on commands.

## Where ServiceLedger differs from `lead.md`
`docs/team/lead.md` is synced from the core and decides workflow, waves, the by-risk reviewer rule, collision avoidance, the lead lock, communication and wave metrics. Besides the other sections of this file, these points differ here, and this repo's rule wins:
- **Product questions:** one at a time, each with options and a recommendation (see User decisions), not one batch.
- **Paths and IDs:** `SL-nn` for `Tnn`, `backend/` for `server/`, `frontend/` for `web/`, `frontend/tests/e2e*` for `e2e/`. Package files are `backend/requirements.txt` and `frontend/package-lock.json`. Wiring files for the overlap gate: `backend/app/main.py`, the routers, `frontend/src/App.tsx`, `frontend/src/main.tsx`. In the "Team or direct" gate, `server/db/` means `backend/alembic/` and `backend/app/models/`.
- **Plan and contracts:** task status lives in `docs/PLAN.md`; the hardening sections stay as they are. A user-facing feature gets `docs/features/<feature>/` with `PRODUCT.md` (product-manager), `API.md` and `DATA_MODEL.md` (architect, then db-engineer) and `DESIGN.md` (ux-reviewer); its tasks are a new section in `docs/PLAN.md` with `SL-nn` IDs continuing after the highest one in use. A hardening task has no `AC-nn`: its acceptance traces to its `docs/PLAN.md` section. Wherever `lead.md` names `docs/PRODUCT.md`, `docs/API.md`, `docs/DATA_MODEL.md` or `docs/DESIGN.md`, read the feature's own file. During a wave the feature's `API.md` and `DATA_MODEL.md` and the generated `frontend/src/generated/api-schema.ts` are frozen.
- **Branch exemptions:** `docs/team/branch_exemptions` here lists `dependabot/` and some legacy prefixes (delete each legacy line once its PRs are merged or closed; never use them for new work). The sentence in `lead.md` that the list is empty on purpose describes the core repo.
- **Tests:** as in `lead.md`, the implementing agent writes and runs the tests for its own task (its test files are in `files_touched`); `tester` is for shared fixtures (`backend/tests/conftest.py`) and cross-cutting suites, or when the reviewer's audit finds gaps. The `db-engineer` also runs Alembic upgrade, downgrade, upgrade on a fresh database and `alembic check`.
- **Wave agent report:** the `team-status` issue gets the report without model names or exact model versions; those go to the user only in the end-of-wave chat message (owner decision, 2026-12-16; to be revisited later).
- **Stop at demo-ready:** the lead gives the user the **WSL run instructions** for the feature branch (`~/service-ledger` in WSL2 Ubuntu: fetch, check out, migrate, seed demo data, start the API, the worker and Vite; the feature's `DEMO.md` when it has one) and asks whether to continue. Nothing beyond the brief is built. There is no staging environment here, so `lead.md` step 8 (Ship) does not apply until one exists. This applies to feature work, not to the hardening plan.

## Privacy
- This repository is **public**. Never open or copy anything from `docs/live-runs/` or the vendor PDFs (`frontend/tests/e2e/fixtures/`), and never quote them in issues, PRs, comments or reports.
- Reports are shared between institutes: no person's name, contact, account or contract detail in any stored field, prompt example, fixture, log line or screenshot.
- Test data uses invented names and serial numbers only. No personal e-mail addresses anywhere in the repo; `noreply@anthropic.com` in the commit trailer is the only exception. Never read, print or commit real secrets.

## User decisions
- Licence: all rights reserved. No Splunk: structured JSON logs, a worker ID column, a lightweight log viewer. Internal-only deployment today, internet-reachable and multi-replica later. At most 60 Claude jobs per day. Per-user sign-in via Microsoft Entra ID with editor and read-only roles (planned).
- Working with the user: replies in English, even when the user writes in Hebrew; product questions one at a time, with options and a recommendation; cheap details are `assumed`. Feature work stops at demo-ready with WSL run instructions.

## Token budget (lead)
The team costs many tokens because every agent starts with no memory. The user stopped a session over it (2026-11-13).
- Use the team only for large features. Small changes, fixes and follow-ups: the lead does them directly, with one reviewer pass if risky.
- Give each agent an exact list of files to read and the excerpt of the plan or brief it needs (its task rows, the `AC-nn` it covers), not "read the code around X" or whole documents.
- The implementer writes its own tests unless the plan has a reason for a separate tester; one review round, and resume the same agent for fixes.
- Screenshots and Playwright only for UI tasks. Short reports: no restating the task.
- Models: Opus for planning and review of risky code; Sonnet for building; Haiku for mechanical work (tests from a clear list, renames, doc updates).

## Report block (every agent ends with it)
This block replaces the one in `CLAUDE.md`.
```
Task: <ID>
Status: <in-review | blocked | done-nothing-to-change>
Changed files: <list>
Interface provided: <endpoints, functions, tables, or none>
Checks run: <commands and results actually seen>
Evidence: <head commit hash of the branch (git rev-parse HEAD), and for a UI task the real-app smoke result>
Hand-off: <what changed | unverified and why | open requests as issue links | what the next agent needs>
Blockers: <none or list>
Requests: <one line each, prefixed with the agent that should act>
Open questions: <none or list>
```
- Never say a file or test change is done without the commit hash that contains it.
