# BookitLab usage upload: demo

The feature has no screens yet (plan D-1: they wait for the new UI). These steps put invented usage data into a
local database and show the uploads and the three figures through the API (`/docs` on the running backend works
too). Everything here is invented: `TST-` serial numbers and asset IDs, "Invented ..." names, fixed dates. No real
export, person or key is needed, and nothing calls BookitLab, an outside service or Claude.

## Run it in WSL

In WSL2 Ubuntu, in `~/service-ledger`, with Postgres running and `backend/.env` pointing `DATABASE_URL` at your own
local database (never a shared or Azure one) and `USE_LIVE_CLAUDE=false`:

```bash
cd ~/service-ledger
git fetch origin
git checkout SL-238-bookit-usage-figures     # the feature branch; main once it is merged
git pull
cd backend
source .venv/bin/activate
pip install -r requirements.txt               # openpyxl and defusedxml are new for this feature
alembic upgrade head                          # adds migration 0034 (BookitLab Asset ID column, reservations table)
python -m app.seed_templates                  # the generic repair template; without it the next step adds nothing
python -m app.seed_bookit_usage_demo          # invented instruments, reservations and repairs; a second run adds nothing
uvicorn app.main:app --reload                 # the API on http://127.0.0.1:8000
```

In a second terminal, from `~/service-ledger`, find the ids:

```bash
B=http://127.0.0.1:8000
curl -s $B/instruments | python3 -c 'import json,sys; [print(i["serial_number"], i["id"], i["model_id"]) for i in json.load(sys.stdin) if i["serial_number"].startswith("TST-U")]'
curl -s "$B/reports?limit=200" | python3 -c 'import json,sys; [print(r["instrument_serial_number"], r["report_date"], r["id"]) for r in json.load(sys.stdin) if (r["instrument_serial_number"] or "").startswith("TST-U")]'
```

The first line prints the three instruments and their model's id (the same for all three); the second the five
repair reports. Put them in shell variables (`U1=...`, `U2=...`, `U3=...`, `M=...`) for the steps below. If your
`backend/.env` sets `SHARED_PASSWORD`, add `-u demo:<that password>` to every `curl` (any user name works).

## What the seed holds

One model, **Invented Usage Model** by **Invented Maker**, with three instruments:

| Instrument | BookitLab asset | Reservations (June to November 2026) | Finalized repairs (fault noticed to service end) |
| --- | --- | --- | --- |
| `TST-U001` Usage demo unit 1 | `TST-A001` | 24: 12 Completed, 6 Approved, 3 Cancelled, 3 No Show | 8 to 12 August, 14 to 16 October |
| `TST-U002` Usage demo unit 2 | `TST-A002` | 24, same statuses, half an hour longer each | 7 to 9 July, 2 to 5 November |
| `TST-U003` Usage demo unit 3 | none | none | 1 to 2 September |

and three reservations on `TST-A099`, an asset no instrument is matched to.

## The figures on the seed

**Hours per month** (AC-06): `curl -s $B/instruments/$U1/usage`

- `TST-U001`: `has_usage` true, covers 2026-06-03 to 2026-11-24, 54 hours in all; six months, each with 3
  counted reservations (the Cancelled and No Show ones do not count) and 7 to 10 hours; August has 1 repair and 4
  downtime days, October 1 repair and 2.5 days.
- `TST-U002` (`$U2`): 63 hours; July 1 repair and 3 days, November 1 repair and 4 days.
- `TST-U003` (`$U3`): `asset_id` null, `has_usage` false, no months.

**Repairs per 100 hours** (AC-07): `curl -s $B/instrument-models/$M/usage-reliability`

3 instruments, 2 with usage, `TST-U003` listed under `instruments_without_usage`; covers 2026-06-03 to
2026-11-24, 117 hours, 4 repairs (the `TST-U003` repair is left out: no usage), `repairs_per_100_hours` 3.42,
`withheld` null (4 is at least `min_repairs` 3).

**Booked hours in a repair's downtime** (AC-08): `curl -s $B/reports/<report id>/booked-hours`

| Report | What it shows |
| --- | --- |
| `TST-U001`, 2026-08-12 | window 2026-08-08 00:00 to 2026-08-13 00:00; `booked_hours` 2.0 (the booking on 10 August), 1 reservation |
| `TST-U002`, 2026-11-05 | window 2026-11-02 00:00 to 2026-11-06 00:00; `booked_hours` 4.5, 1 reservation |
| `TST-U001`, 2026-10-16 and `TST-U002`, 2026-07-09 | known, `booked_hours` 0.0: no booking in the window |
| `TST-U003`, 2026-09-02 | `known` false, `reason` `no_usage` (the window is still given) |

## Try the uploads with the sample files

The invented sample files are in `docs/features/bookit-usage/demo/` (see its `README.md`). From `~/service-ledger`:

```bash
curl -s -F "file=@docs/features/bookit-usage/demo/reservations.csv" $B/bookit/reservations/upload
```

14 rows read, 13 added, 1 invalid (row 15, `end_before_start`), 3 unmatched rows on 2 assets (`TST-A099` and
`TST-A003`), covering 1 to 22 December 2026. `status_values` lists every status; `Rejected` and
`Waiting for approval` come back `new: true`, and `Waiting for approval` is counted (it is not in
`BOOKIT_NOT_COUNTED_STATUSES`). No person, group, budget or remark appears.

```bash
curl -s -F "file=@docs/features/bookit-usage/demo/reservations.csv" $B/bookit/reservations/upload
```

The same file again: 0 added, 13 `skipped_unchanged`, 1 invalid (AC-02: nothing is counted twice).

```bash
curl -s -F "file=@docs/features/bookit-usage/demo/bookitlab-export.xlsx" $B/bookit/reservations/upload
```

Excel files are not accepted for now (owner decision, 2027-01-01): `415` with a message to save the export as
`.csv`, and nothing is stored. The workbook stays in the folder for when Excel uploads come back (#681).

```bash
curl -s -F "file=@docs/features/bookit-usage/demo/instrument-list.csv" $B/bookit/instrument-list/suggestions
```

`TST-A003` suggested for `TST-U003` by serial number, `TST-A099` unmatched (`none`), `TST-A001` and `TST-A002`
already matched. Nothing is stored. The workbook gets `415` here too while Excel uploads are off.

After the reservation upload the figures grow into December: `TST-U001` covers to 2026-12-15 with 65.75 hours
(December 11.75 hours, 4 reservations), `TST-U002` to 2026-12-22 with 75 hours, and the model shows 140.75 hours
and 2.84 repairs per 100 hours. `GET /bookit/unmatched` lists `TST-A099` (5 reservations, 11 hours) and
`TST-A003` (1 reservation, 1.5 hours).

Confirm the suggestion:

```bash
curl -s -X PUT -H 'Content-Type: application/json' -d '{"asset_id": "TST-A003"}' $B/bookit/matches/$U3
```

`TST-U003` now has usage (1 reservation, 1.5 hours, covering 2026-12-07 only), the model has 3 instruments with
usage, none listed without, 142.25 hours and 2.81 repairs per 100 hours (the September repair on `TST-U003` is
outside its covered period, so it is still not counted), and that repair's booked hours turn to `known` false with
`reason` `not_covered`. `curl -s -X DELETE $B/bookit/matches/$U3` undoes the match; the reservation stays, unmatched.

## Start again

The seed and the uploads only add rows. To start again, drop and recreate your local database, then run the steps
above from `alembic upgrade head`.
