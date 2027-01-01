# Repeat repair flag: API

The [product brief](PRODUCT.md) is the source of the acceptance criteria (`AC-nn`) and rules (`R-n`). The [data model](DATA_MODEL.md) and the feature's section in [`docs/PLAN.md`](../../PLAN.md#repeat-repair-flag) go with this file. Draft by the architect, 2026-12-16; frozen during a wave like every feature contract.

**Nothing is stored (R-6, AC-08).** Every endpoint below works the repeat repairs out on each request from the finalized repair reports as they are now. No table, no cache, no job, no Claude call (AC-24). Changing a finalized report's fault category, parts, dates, template or instrument, reopening it, or deleting it shows up on the next request.

**No screens in this feature** (owner decision, plan D-1). The API returns everything the instrument notice, the history mark, the report lines, the model figures and the Home card would show (AC-02, AC-03, AC-06, AC-07, AC-09 to AC-11, AC-13 to AC-15), so the later UI only lays it out.

**Existing endpoints do not change** (plan D-5): `GET /instrument-models/{id}/reliability`, `GET /home/summary`, `GET /instruments/{id}`, `GET /reports/{id}` and the fleet fault pattern endpoints keep their responses and values.

All endpoints sit behind the same sign-in as the rest of the app (today the shared password). They live in one new router, `backend/app/routers/repeat_repairs.py`.

## Settings and constants

| Name | Where | Value | Meaning |
|---|---|---|---|
| `REPEAT_REPAIR_WINDOW_DAYS` | environment (`Settings.repeat_repair_window_days`, `backend/.env.example`) | default `365`; a whole number of at least 1, else the app refuses to start | the window (R-2) |
| `HOME_DAYS` | `services/repeat_repairs.py` | 30 | Home lists repeats whose later repair was finalized this recently (AC-13, R-9) |
| `HOME_LIMIT` | `services/repeat_repairs.py` | 6 | rows on Home (AC-13) |
| `MIN_REPAIRS` | `services/model_reliability.py` (existing) | 3 | the share is withheld below this (AC-09) |

The routers read the window from the settings and pass it, with `today` (`date.today()`), to the service functions, so tests can fix both.

## Rules the engine follows

**Which repairs take part** (AC-16, AC-18, AC-20, R-5, R-13, R-14). A report takes part when its status is `finalized` and its `template_snapshot.report_type` is `repair`: the same filter as the Reliability section and fleet fault patterns (`model_reliability.finalized_repairs_query`'s base). Preventive maintenance, installation or upgrade reports, drafts and reports in review never make or complete a pair and are not counted anywhere below. A report with no instrument is ignored.

**Not checked** (AC-11, AC-21, R-4). A taking-part repair is *not checked*, and never part of a pair, when:
- it has no `report_date` (`without_date`); or
- it has nothing to compare (`nothing_to_compare`): no fault category and no usable parts row (see below). An empty, missing or non-list `components_replaced` counts as no parts.

Every other taking-part repair is *checked*.

**Dates** (AC-01, R-2). A repair's *service date* is its `report_date`. A later repair's *start* is its `fault_noticed_date` when that is filled in and not after its `report_date`; otherwise its `report_date`. `days_between` is always the later service date minus the earlier service date, in whole days (what the screens show).

**Candidates** (AC-01, AC-05, R-7). For a later repair L on one instrument, an earlier repair E on the same instrument is a candidate when E's service date is before L's service date (strictly: two repairs on the same day are never a pair), E's service date is on or before L's start, and L's start minus E's service date is at most the window. A fault noticed before the earlier repair's service date therefore does not pair with it (that fault was already there).

**Match rule** (AC-01, R-3, R-11). Two repairs match when they share a fault category, or a part:
- fault categories are read with `model_reliability.fault_categories_of` and compared as stored, exactly as fleet fault patterns does;
- parts are the usable rows of `extracted_fields.components_replaced`, read with the fleet engine's row reader (`fault_patterns.part_rows`: rows that are not objects or have no `part_name` are skipped); names and numbers are compared after removing all whitespace and ignoring case (`fault_patterns.normalized`). Two rows are the same part when both have a part number and the numbers are equal; when either has no number, when their names are equal. Different spellings are never merged.

How this fits fleet fault patterns' rule (plan D-7 of that feature): the reading, the normalization and the "same number, else same name" rule are shared. Fleet patterns group many repairs under one key, so a row with no number joins a numbered key only when its name has exactly one number on the model; a repeat compares exactly two reports, so no grouping is needed and R-3 is applied to the two rows directly. The two give the same answer except for a numberless row whose name carries two or more numbers elsewhere on the model: a repeat matches it by name, a fleet pattern keeps it apart. Recorded as plan decision D-6.

**Pairing** (AC-05, R-7). Each checked later repair L is paired at most once: with the nearest matching checked candidate (latest service date; a tie is broken by the later `created_at`, then the larger id). L is then a *repeat repair* and E its *earlier repair*. An earlier repair can be the earlier repair of more than one repeat (two later repairs that each match it and not each other); a chain A, B, C gives the pairs A-B and B-C.

**Could not compare** (AC-23, R-4). A taking-part, dated later repair L that is not paired, and has at least one candidate, is listed once as *could not compare* when L has nothing to compare, or when one of its candidates has nothing to compare. The listed earlier repair is the nearest such candidate (any candidate when L itself has nothing to compare). `missing` says which side had nothing: `later`, `earlier` or `both`.

**What matched** (`MatchOut`, AC-02). The shared fault categories in the later report's order, then the matching parts in the later report's row order, each part once (by its normalized number, else normalized name). A part shows its name and number as written on the later report's row.

```jsonc
// MatchOut
{
  "kind": "fault_category",      // or "part"
  "fault_category": "Fluidics",  // kind fault_category only, else null
  "part_name": null,             // kind part only: as written on the later report
  "part_number": null,           // kind part only; null when that row has none
  "label": "Fluidics"            // the category, or "<part name> (<part number>)" / "<part name>" as fleet patterns label parts
}
```

**Privacy** (AC-22, R-8). Responses hold report and instrument ids, dates, day counts, fault categories, part names and numbers, counts, and (model figures and Home only) the instrument's name or model text and serial number as other screens already show them. Never a person (lab manager, technician, sender), vendor, issuer, contract, work order or price.

## Endpoints

### `GET /instruments/{instrument_id}/repeat-repairs`
The instrument's repeat repairs, for the notice and the history mark (AC-01 to AC-05, AC-21, AC-23).

`200` → `InstrumentRepeatRepairsOut`:

```jsonc
{
  "window_days": 365,
  "repairs": 7,                    // taking-part repairs of the instrument
  "repairs_checked": 5,
  "not_checked": { "without_date": 1, "nothing_to_compare": 1 },
  "repeats": [                     // RepeatPairOut, later_date newest first, then later_report_id; [] when none (AC-04)
    {
      "earlier_report_id": "uuid",
      "earlier_date": "2026-03-02",
      "later_report_id": "uuid",   // the report history marks this one "Repeat repair" (AC-03)
      "later_date": "2026-05-20",
      "later_start_date": "2026-05-12",
      "later_start_from": "fault_noticed",   // or "report_date"
      "days_between": 79,
      "matched": [ /* MatchOut */ ]
    }
  ],
  "could_not_compare": [           // CouldNotCompareOut, same order; [] when none
    {
      "earlier_report_id": "uuid",
      "earlier_date": "2026-01-10",
      "later_report_id": "uuid",
      "later_date": "2026-02-01",
      "days_between": 22,
      "missing": "earlier"         // "earlier" | "later" | "both"
    }
  ]
}
```

Errors: `404` `Instrument not found`.

### `GET /reports/{report_id}/repeat-repair`
The lines on one report's page (AC-06, AC-07). Works for any report, so the page can always call it.

`200` → `ReportRepeatRepairOut`:

```jsonc
{
  "window_days": 365,
  "checked": true,
  "not_checked_reason": null,      // when checked is false: "not_a_finalized_repair" | "no_instrument" | "without_date" | "nothing_to_compare"
  "repeat_of": {                   // RepeatLinkOut or null: this report is the later repair (AC-06)
    "report_id": "uuid",           // the earlier report
    "report_date": "2026-03-02",
    "days_between": 79,
    "matched": [ /* MatchOut */ ]
  },
  "followed_by": [                 // RepeatLinkOut list: this report is the earlier repair (AC-07); the later reports, oldest first; [] when none
    { "report_id": "uuid", "report_date": "2026-05-20", "days_between": 79, "matched": [ /* MatchOut */ ] }
  ]
}
```

When `checked` is false, `repeat_of` is `null` and `followed_by` is `[]`.

Errors: `404` `Report not found`.

### `GET /instrument-models/{model_id}/repeat-repairs`
The model's repeat-repair figures (AC-09, AC-10, AC-11). A separate endpoint, so the Reliability response cannot change (plan D-5).

`200` → `ModelRepeatRepairsOut`:

```jsonc
{
  "window_days": 365,
  "min_repairs": 3,
  "repairs": 12,                   // taking-part repairs of the model's instruments (equals Reliability's repair_count)
  "repairs_checked": 9,            // n in "r of n repairs came back"
  "repeat_count": 2,               // r: repeat repairs (later repairs) among them
  "enough_data": true,             // repairs_checked >= min_repairs
  "share": 0.2222,                 // repeat_count / repairs_checked; null when not enough_data
  "not_checked": { "without_date": 2, "nothing_to_compare": 1 },   // AC-11
  "could_not_compare": 1,          // later repairs listed as could not compare on the model's instruments
  "units": [                       // every instrument of the model, by name then serial number (as Reliability)
    { "instrument_id": "uuid", "name": "Unit A", "serial_number": "TST-0001", "repeat_count": 1 }   // AC-10
  ]
}
```

A model's instruments are those whose current `model_id` is the model; an instrument moved to another model takes its repairs with it.

Errors: `404` `Model not found`.

### `GET /home/repeat-repairs`
The Home card (AC-13, AC-14, AC-15), separate from `/home/fault-patterns` (R-15).

Repeat pairs on every instrument (with or without a model) whose later repair's `finalized_at` is on or after the start (00:00 UTC) of `today - HOME_DAYS`, the same way `/home/summary` counts finalized reports. A repair with no `finalized_at` is never listed.

Query parameter `all` (boolean, default `false`): `true` returns every pair of the period in `items` (and `more: 0`), for the "see all" link (AC-13).

`200` → `HomeRepeatRepairsOut`:

```jsonc
{
  "window_days": 365,
  "days": 30,
  "total": 8,                      // pairs in the period
  "more": 2,                       // total - len(items): the "see all" line
  "items": [                       // first HOME_LIMIT (6) unless all=true; later_finalized_at newest first, then later_date newest, then later_report_id; [] when none (AC-14)
    {
      "instrument_id": "uuid",
      "model": "Invented Model 200",   // the instrument's model text
      "serial_number": "TST-0001",
      "later_report_id": "uuid",       // the row opens this report
      "later_date": "2026-12-01",
      "later_finalized_at": "2026-12-03T09:12:00Z",
      "earlier_report_id": "uuid",
      "earlier_date": "2026-09-14",
      "days_between": 78,
      "matched": [ /* MatchOut */ ]
    }
  ]
}
```

No errors besides the app's usual ones.

## Changes to existing endpoints

None.
