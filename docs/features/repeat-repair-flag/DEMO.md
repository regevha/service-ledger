# Repeat repair flag: demo data

The repeat repair flag has no screens yet (plan D-1: they wait for the new UI). These steps put invented
repairs into a local database and show each of the four states through the API (`/docs` on the running
backend works too).

## Seed the demo data

From `backend/`, with the virtual environment active and `DATABASE_URL` pointing at your own local
database (never a shared or Azure one):

```bash
alembic upgrade head
python -m app.seed_templates            # the generic repair template; without it the next step adds nothing
python -m app.seed_repeat_repair_demo
```

The seed is run by hand only: never on startup and never by a deploy script. A second run adds nothing.
It adds one model, **Invented Repeat Model** by **Invented Maker**, four instruments (`TST-R001` to
`TST-R004`) and eight finalized repair reports with a placeholder PDF each. No lab manager, technician,
issuer, vendor, contract or price is written. The report dates are fixed; each report's finalized time is
the time of the run, so Home's card lists the two repeats for 30 days after seeding.

| Instrument | Repairs | State |
| --- | --- | --- |
| `TST-R001` | fluidics on 2026-08-03, fluidics on 2026-09-22 | repeat by fault category, 50 days |
| `TST-R002` | electronics with part `INV-SV-0001` on 2026-06-15; fluidics with the same part on 2026-10-12, fault noticed 2026-10-05 | repeat by part only, 119 days, starts from the fault noticed date |
| `TST-R003` | electronics on 2024-11-04 and on 2026-04-20 | no repeat: 532 days apart, outside the default 365-day window |
| `TST-R004` | nothing recorded on 2026-10-26; optics on 2026-11-25 | could not compare: the earlier repair had nothing to compare |

## Where each state shows

Find the ids with `GET /instruments` (the four `TST-R` serial numbers) and `GET /instrument-models`
(Invented Repeat Model).

- `GET /instruments/{id}/repeat-repairs` on `TST-R001`: one entry in `repeats`, `matched` is the
  fault category `fluidics`.
- The same on `TST-R002`: one entry in `repeats`, `matched` is the part `Invented Sheath Valve
  (INV-SV-0001)`, `later_start_from` is `fault_noticed`.
- The same on `TST-R003`: `repeats` and `could_not_compare` are both empty; both repairs are checked.
- The same on `TST-R004`: one entry in `could_not_compare` with `missing: "earlier"`;
  `not_checked.nothing_to_compare` is 1.
- `GET /reports/{id}/repeat-repair` on a later report from `TST-R001` or `TST-R002`: `repeat_of` names the
  earlier report; on the earlier report, `followed_by` names the later one.
- `GET /instrument-models/{id}/repeat-repairs` on Invented Repeat Model: 2 repeats of 7 checked repairs
  (share 0.2857), 8 repairs in all, 1 not checked (nothing to compare), 1 could not compare.
- `GET /home/repeat-repairs`: the two repeats (`TST-R002` and `TST-R001`), for 30 days after seeding.

`REPEAT_REPAIR_WINDOW_DAYS` changes the window: at 532 or more, `TST-R003` becomes a repeat too.
