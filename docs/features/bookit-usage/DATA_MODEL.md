# BookitLab usage upload: data model

The [product brief](PRODUCT.md) is the source of the acceptance criteria (`AC-nn`) and rules (`R-n`); the [API](API.md) and the feature's section in [`docs/PLAN.md`](../../PLAN.md#bookitlab-usage-upload) go with this file. Draft by the architect, 2026-12-31; `db-engineer` owns it after (task SL-236). Frozen during the wave.

## Migration

`backend/alembic/versions/0034_bookit_usage.py`, revision `0034_bookit_usage`, down revision `0033_inferred_by_model`.

- **Adds** one column to `instruments` and one new table, `bookit_reservations`. Nothing else.
- **No existing row changes**: the new column is nullable with no default and no backfill, so every existing instrument gets `NULL`; the new table starts empty. No data migration.
- **Reversible**: `downgrade()` drops `bookit_reservations` (its indexes and foreign key with it), then the unique constraint and the column on `instruments`. A downgrade loses only data this feature added (matches and uploaded reservations).
- Approval: a migration, so the lead brings it to the coordinator (or the owner) before merging, with these three facts: tables and columns added, no existing row altered, reversible. Tested by the db-engineer with upgrade, downgrade, upgrade on a fresh database and `alembic check`.

## `instruments.bookit_asset_id` (new column, AC-04, AC-05a)

| Column | Type | Null | Notes |
|---|---|---|---|
| `bookit_asset_id` | `String(64)` | yes | BookitLab's `Asset ID` for this unit, stored trimmed; `NULL` = not matched. Unique (`uq_instruments_bookit_asset_id`; Postgres allows many `NULL`s). Set or cleared only by a person's confirmation (`PUT`/`DELETE /bookit/matches/{instrument_id}`); never by an upload. |

The ORM attribute is `Instrument.bookit_asset_id` in `backend/app/models/instruments.py`. Not a person's data, so no `info["sensitive"]` tag. Existing instrument responses (`InstrumentOut`) do not gain the field (plan D-5); the match endpoints return it.

## `bookit_reservations` (new table, AC-01, AC-02, AC-05, R-2)

One row per BookitLab reservation (BookitLab `ID`). Holds only the R-2 columns; the people, group, budget, remark and billing columns of the export have no column here and are never stored (AC-09, R-3). ORM class `BookitReservation` in a new module `backend/app/models/bookit.py`, imported in `models/__init__.py`.

| Column | Type | Null | From the export | Notes |
|---|---|---|---|---|
| `id` | `UUID` pk | no | | as other tables (`_uuid_pk`) |
| `bookit_id` | `String(64)` | no | `ID` | unique (`uq_bookit_reservations_bookit_id`); the upsert key (AC-02) |
| `asset_id` | `String(64)` | no | `Asset ID` | trimmed; indexed; matched against `instruments.bookit_asset_id` |
| `instrument_id` | `UUID` FK `instruments.id` | yes | | the instrument whose `bookit_asset_id` equals `asset_id`; `NULL` = unmatched (AC-05). `ON DELETE SET NULL`, so deleting an instrument never fails on its reservations and leaves them unmatched. Indexed together with `start_at` (`ix_bookit_reservations_instrument_start`) |
| `equipment_id` | `String(64)` | yes | `EquipmentId` | reference only (R-2) |
| `instrument_name` | `String(255)` | no | `Instrument Name` | as BookitLab spells it; shown in the unmatched list |
| `service_group` | `String(255)` | yes | `Service Group` | |
| `service_group_id` | `String(64)` | yes | `Service Group ID` | |
| `start_at` | `DateTime` (no time zone) | no | `Start Time` | Israel wall-clock time as exported (R-5, plan D-8) |
| `end_at` | `DateTime` (no time zone) | no | `End Time` | same; not before `start_at` (check constraint `ck_bookit_reservations_end_after_start`) |
| `record_date` | `DateTime` (no time zone) | yes | `Record Date` | |
| `status` | `String(64)` | no | `Status` | trimmed, as written; counted or not by the setting (R-4) |
| `cancelled_before` | `String(32)` | yes | `Cancelled Before (hh:mm:ss)` | kept as written (reference only) |
| `usage_count` | `Integer` | yes | `Number of Usages` | |
| `duration_hours` | `Numeric(8, 2)` | no | `Duration (H)` | at least 0 (check constraint `ck_bookit_reservations_duration_not_negative`) |
| `last_modified_at` | `DateTime` (no time zone) | yes | `Last Modified At` | `NULL` when the cell is blank; decides updates (AC-02) |
| `created_at` | `DateTime(timezone=True)` | no | | `server_default=now()` |
| `updated_at` | `DateTime(timezone=True)` | no | | `server_default=now()`, set on every update |

`instrument_id` is kept in step with the match: the upload sets it from the current matches, and confirming or clearing a match updates the rows with that `asset_id` in the same transaction (plan D-6). It is a copy for fast joins; `asset_id` stays the source.

No relationship collection on `Instrument` (so instrument loading and deleting are unchanged); `BookitReservation.instrument` may be a plain many-to-one.

## Not stored

- The uploaded files (AC-10): read in memory from the request and dropped; nothing is written to attachment storage or disk by the app.
- Instrument list suggestions (AC-05a): worked out per request from the uploaded instrument list and the current instruments; only a confirmed match is stored, in `instruments.bookit_asset_id`.
- Figures (AC-06 to AC-08): worked out per request from `bookit_reservations`, `instruments` and `reports`.
- Upload history: no table of uploads. The answer's counts are returned once and not kept.

## Demo seed (task SL-236)

`backend/app/seed_bookit_usage_demo.py`, run by hand (`python -m app.seed_bookit_usage_demo`), never on startup or in deploy scripts; idempotent. Invented data only: model "Invented Usage Model" by "Invented Maker", instruments `TST-U001` to `TST-U003` (two with asset IDs `TST-A001`, `TST-A002`; `TST-U003` without, to show "no usage data"), about six months of reservations with mixed statuses (including cancelled and no-show), one unmatched asset `TST-A099`, and finalized repairs with fault and service dates, one of them overlapping bookings. No person, group, budget or remark anywhere.

As built (SL-236): 51 reservations (`TST-B1001` to `TST-B1024` on `TST-A001`, `TST-B2001` to `TST-B2024` on `TST-A002`, each asset 12 Completed, 6 Approved, 3 Cancelled, 3 No Show, four a month from June to November 2026; `TST-B9001` to `TST-B9003` on `TST-A099`: 2 Completed, 1 Cancelled), the service group left empty, and five finalized repairs (two on `TST-U001`, one of them from 8 to 12 August 2026 over a booking on 10 August; two on `TST-U002`; one on `TST-U003`). `updated_at` is set by the ORM on an ORM update only; an `INSERT ... ON CONFLICT DO UPDATE` must set it itself (`updated_at = now()`).
