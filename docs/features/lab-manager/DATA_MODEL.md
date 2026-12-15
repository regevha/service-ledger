# Lab manager on the instrument: data model

Contract for issue #450 ([brief](PRODUCT.md), [API](API.md)). Two migrations, because they merge at different times: the column is added first, the old one is dropped last and only after the owner's yes.

## `instruments.lab_manager` (added, SL-177)

| Column | Type | Null | Notes |
|---|---|---|---|
| `lab_manager` | `String` (VARCHAR, no length, like `distributor`) | yes | Free text, the instrument's current lab manager. NULL means none. The API stores it trimmed, blank as NULL. No index (the only query is `ILIKE '%text%'` over a small table). No foreign key, no lab managers table, no history. |

Model: `Instrument.lab_manager: Mapped[str | None] = mapped_column(String, nullable=True, comment=LAB_MANAGER_COMMENT, info={"sensitive": True})` in `backend/app/models/instruments.py`, beside `distributor`.

Sensitive tag (owner, 2026-12-15): the column holds a person's name, so it is tagged as possibly sensitive in two places: the database column comment `Possibly sensitive: a person's name (issue #450)` and the SQLAlchemy `info={"sensitive": True}` flag. Nothing reads the tag yet; it marks the column for later access or export rules.

Migration `0032_instrument_lab_manager`, `down_revision = "0031_report_photos"`:
- upgrade: `op.add_column("instruments", sa.Column("lab_manager", sa.String(), nullable=True, comment="Possibly sensitive: a person's name (issue #450)"))`. No data is copied (owner: no lab manager was ever entered on a report).
- downgrade: `op.drop_column("instruments", "lab_manager")`. Values entered since are lost; say so in the docstring.

## `reports.technician_name` (dropped, SL-181) — DESTRUCTIVE

**Destructive migration: its PR merges only after the owner's explicit yes on that PR (project rules).** The owner said yes to the idea on 2026-12-15 (issue #450, question 2); the yes on the PR is still needed.

Migration `0033_drop_report_technician_name`, `down_revision = "0032_instrument_lab_manager"`:
- upgrade: `op.drop_column("reports", "technician_name")`. There is no index or constraint on the column (checked: only `0001_baseline` names it), so nothing else is dropped.
- downgrade: `op.add_column("reports", sa.Column("technician_name", sa.String(), nullable=True))`. It comes back empty: **the dropped values cannot be restored.** Say so in the docstring.

Model: remove `Report.technician_name` from `backend/app/models/reports.py`. SL-181 starts only after SL-178 has removed every read and write of the column in `backend/` (app, seeds, scripts and tests), so the drop needs no other code change. Check before starting: `grep -rnE "Report\.technician_name|\.technician_name\b|technician_name=|reports\.technician_name|technician_name[,)] *VALUES" backend --include=*.py` finds only the output schema fields, `services/report_views.py`/router code that sets them from the instrument, and `0001_baseline.py`.

## What reads it, and what changes (no schema change)

- `Report.search_text` and its `before_flush` listener (`services/report_search.py`): never included the lab manager (decision 2026-10-14) and does not read `technician_name`; unchanged. The GIN index on `search_text` is unchanged.
- Indexes: none on `reports.technician_name`; none added on `instruments.lab_manager`.
- Saved filters (`saved_report_filters`): rows store the `technician` key as JSON; nothing to migrate.
- Privacy (`services/privacy.py`): its role-label pattern ("Technician: <name>") scrubs names out of extracted document text; it never applied to the typed lab manager and still does not. The lab manager is a name an editor types on purpose (as `technician_name` was); it is never sent to the model or logged (API.md).

## Seeds (SL-177)

Four demo seeds used `technician_name` as a demo label and as their "already seeded?" key: `seed_demo_reports.py`, `seed_trend_demo.py`, `seed_accuracy_demo.py` and `seed_demo_photos.py` (which finds the demo reports by that label). SL-177 stops writing it and keys each seed on values the seed already writes (for example the instrument plus the report date, or a fixed text in `extracted_fields`; never a new column), keeping every seed idempotent. The demo-report seeds set an invented lab manager ("Dana Example", "Alex Example") on the instruments they put reports on, only where none is set. `seed_instruments.py` (run by the tests and the e2e server) sets none, so the test fleet has no lab manager.

Keys as built (SL-177), each the file name of the placeholder attachment the seed already writes, so a dev database seeded before this change is found too:
- `seed_demo_reports`: instrument model plus attachment `demo_seed_placeholder.pdf` (`find_demo_report`; `seed_demo_photos` uses the same function, by the demo report's label in `DEMO_REPORTS`).
- `seed_trend_demo`: instrument plus `report_date` plus attachment `trend_seed_placeholder.pdf`.
- `seed_accuracy_demo`: any attachment `accuracy_demo.pdf` means it already ran.
- The lab manager: `seed_demo_reports.give_demo_lab_managers`, used by all three, sets "Dana Example" and "Alex Example" in turn (instruments ordered by name) on the instruments that have demo reports, only where none is set.

## Ledger

Checked 2026-12-15 on `main` @ 34ebc4b: `backend/alembic/versions/` ends at `0031_report_photos` (one head, the `down_revision` of `0031` is `0030_job_worker_id`); no open PR adds a 0032 or later (open PRs #371 and #305 carry stale `0017_*` files and renumber when they merge). The ledger in `docs/PLAN.md` reserved 0032 to 0034 for SL-38, SL-44 and SL-49 (wave C, not started); by the ledger's own rule ("takes the next free number at that time, and every later row moves up by one", as report photos did with 0031), this feature takes 0032 and 0033 and those rows move to 0034 to 0036.
