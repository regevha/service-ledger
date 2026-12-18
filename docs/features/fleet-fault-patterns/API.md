# Fleet fault patterns: API

The [product brief](PRODUCT.md) is the source of the acceptance criteria (`AC-nn`) and rules (`R-n`). The [data model](DATA_MODEL.md) and the feature's section in [`docs/PLAN.md`](../../PLAN.md#fleet-fault-patterns) go with this file. Draft by the architect, 2026-12-16; frozen during a wave like every feature contract.

**Nothing is stored (R-7, AC-08).** Every endpoint below works the patterns out on each request from the finalized repair reports as they are now. There is no table, no cache, no job and no Claude call (R-11, AC-19). Changing or un-finalizing a report, or moving an instrument to another model, shows up on the next request.

**No screens in this feature** (lead decision 2026-12-16). The API returns everything the model page part, the Home card and the summary preview would show (AC-09, AC-10, AC-12, AC-13, AC-14, AC-16), so the later UI only lays it out.

All endpoints sit behind the same sign-in as the rest of the app (today the shared password).

## Rules the engine follows

Constants in `services/fault_patterns.py`, fixed (R-3, no setting):

| Name | Value | Meaning |
|---|---|---|
| `MIN_UNITS` | 2 | N: different instruments needed (AC-01) |
| `WINDOW_DAYS` | 90 | D: the window, and how long a pattern stays active (AC-01, AC-05) |
| `NEW_DAYS` | 14 | "New" on Home (AC-13, R-6) |
| `HOME_LIMIT` | 5 | rows on Home (AC-12) |

`today` is the server's date (`date.today()`, as `GET /home/summary` does). The service functions take `today` as an argument so tests can fix it.

**Which repairs count** (AC-03, AC-06, AC-07, R-2, R-4). A report counts when its status is `finalized`, its `template_snapshot.report_type` is `repair` (the same filter as the Reliability section, `services/model_reliability.py`), its instrument's current `model_id` is the model, and its `report_date` is between `today - 2 × WINDOW_DAYS` and `today`, both included (the "lookback": the furthest back an active pattern can reach). Every institution and place counts (AC-07). A repair with no report date, or dated after today, never counts; they are counted as left out.

**Keys.** A repair feeds:
- one **fault category** key per category in `extracted_fields.fault_category` (read with `field_values.as_choice_list`, exactly as Reliability does; categories compared as stored). A repair with no category feeds none.
- one **part** key per distinct part in `extracted_fields.components_replaced` (a list of `{part_name, part_number, qty}` rows; rows that are not objects or have no `part_name` are skipped, as the fleet analytics does). The same part twice in one report is one repair for that key (quantities still add up in the summary). A repair whose `components_replaced` is missing or not a list has "no parts table" and feeds no part key; an empty list is a table with no parts.

**Same part** (AC-02, R-5). Names and numbers are compared after removing all whitespace and ignoring case (`casefold`). A row with a part number has the key `part-number:<normalized number>`. A row with no number joins a numbered key when, among the lookback rows of that model, the rows with the same normalized name carry exactly one normalized number; otherwise its key is `part-name:<normalized name>`. Different spellings are never merged. The pattern shows the part name as written on its newest row, and its number (or `null`).

**Pattern** (AC-01, AC-04, AC-05). For one model and one key, take the repairs that feed it, oldest first. A repair is an **anchor** when the repairs dated within `WINDOW_DAYS` before it (its own date included, the gap counted in whole days, `<= 90`) are on at least `MIN_UNITS` different instruments. The key has an **active pattern** when at least one anchor is dated within the last `WINDOW_DAYS` (`today - date <= 90`). The pattern starts at the oldest repair in the window of its oldest active anchor and ends at the key's newest repair; it lists every repair of that key on the model between the two dates. So:
- each key has at most one active pattern: a further unit or repair grows its counts, it never appears twice (AC-05);
- two repairs on one instrument count as one unit but are both listed (AC-04);
- a pattern reaches back at most `2 × WINDOW_DAYS` days.

`new` is `true` when `today - newest_date <= NEW_DAYS` (AC-13).

**Order.** Patterns: `newest_date` newest first, then `unit_count` most first, then fault categories before parts, then `label` A to Z. Units in a pattern: by name, then serial number. Repairs in a unit: oldest first.

**Institution of a unit.** The place chain from `instruments.place_id` up to the place of kind `institution` (a room, a faculty or the institution itself, as `services/places.text_of` reads it). A unit with no place, or whose chain has no institution, is in the group "no institution recorded" (`institution_id: null`).

## Endpoints

### `GET /instrument-models/{model_id}/fault-patterns`
The active patterns of one model, with their evidence and the left-out counts (AC-01 to AC-10, AC-23 pre-pick). A separate endpoint from `/reliability`, whose response does not change (AC-11).

`200` → `ModelFaultPatternsOut`:

```jsonc
{
  "min_units": 2,
  "window_days": 90,
  "new_days": 14,
  "today": "2026-12-16",
  "lookback_from": "2026-06-19",          // today - 2 × window_days
  "repairs_considered": 12,               // finalized repairs of the model dated lookback_from..today
  "left_out": {                           // AC-06
    "without_date": 1,                    // finalized repairs of the model with no report date (all time)
    "after_today": 0,                     // dated after today
    "without_fault_category": 3,          // of repairs_considered
    "without_parts_table": 2              // of repairs_considered
  },
  "patterns": [ /* FaultPatternOut, order above; [] when none (AC-10) */ ]
}
```

`FaultPatternOut`:

```jsonc
{
  "key": "category:Laser",                // stable while the pattern lasts; names it for the summary endpoints
  "kind": "fault_category",               // or "part"
  "fault_category": "Laser",              // kind fault_category only, else null
  "part_name": null,                      // kind part only: as written on the newest row
  "part_number": null,                    // kind part only, null when the key is by name
  "label": "Laser",                       // what to show: the category, or "<part name> (<part number>)" / "<part name>"
  "unit_count": 2,
  "repair_count": 3,
  "first_date": "2026-10-01",
  "newest_date": "2026-12-10",
  "new": true,                            // newest_date within new_days
  "units": [
    {
      "instrument_id": "uuid",
      "name": "Unit A",
      "serial_number": "TST-0001",
      "institution_id": "uuid or null",
      "institution": "Invented University or null",
      "repairs": [ { "report_id": "uuid", "report_date": "2026-10-01" } ]   // each links to its report page (AC-09)
    }
  ],
  "institutions": [                       // affected units per institution, unit_count most first, then name; for the summary picker
    { "institution_id": "uuid or null", "name": "Invented University or null", "unit_count": 2 }
  ]
}
```

Errors: `404` `Model not found`.

### `GET /home/fault-patterns`
The active patterns of every model for the Home card (AC-12, AC-13, AC-14). Same engine and order; instruments with no `model_id` are skipped.

`200` → `HomeFaultPatternsOut`:

```jsonc
{
  "min_units": 2,
  "window_days": 90,
  "new_days": 14,
  "total": 7,                             // active patterns in all
  "more": 2,                              // total - len(items); the "N more" line
  "items": [                              // the first HOME_LIMIT (5) in the order above; [] when none (AC-14)
    {
      "model_id": "uuid",                 // the row opens that model's page at its Fault patterns part
      "model_name": "Invented Model 100",
      "key": "part-number:p-100",
      "kind": "part",
      "label": "Pump seal (P-100)",
      "unit_count": 2,
      "repair_count": 2,
      "newest_date": "2026-12-10",
      "new": true
    }
  ]
}
```

No errors besides the app's usual ones.

### Vendor summary (AC-16 to AC-20, AC-23)
Three endpoints share one query and one builder (`services/fault_pattern_summary.py`), so the preview shows exactly what the files hold:

- `GET /instrument-models/{model_id}/fault-patterns/summary` → `200` `FaultPatternSummaryOut` (JSON, the preview, AC-16)
- `GET /instrument-models/{model_id}/fault-patterns/summary.pdf` → `200` `application/pdf` (AC-19)
- `GET /instrument-models/{model_id}/fault-patterns/summary.csv` → `200` `text/csv; charset=utf-8` (AC-19)

Query parameters:

| Name | Required | Meaning |
|---|---|---|
| `pattern` | yes | the pattern's `key` from `GET .../fault-patterns` |
| `institution` | when the pattern's units are in more than one institution group | an institution place id, or `none` for the units with no institution recorded. When every affected unit is in one group it may be left out and that group is used (AC-23 pre-pick). |

Both are query parameters, never stored; the summary is built in memory and nothing is written (AC-19).

`FaultPatternSummaryOut`:

```jsonc
{
  "title": "Fault pattern summary",
  "model_name": "Invented Model 100",
  "manufacturer": "Invented Maker",       // the model record's manufacturer, or null
  "pattern_kind": "part",
  "pattern_label": "Pump seal (P-100)",   // scrubbed like the free text
  "rule": "The same part on 2 or more units of this model within 90 days.",
  "institution": "Invented University",   // or null: shown as "No institute recorded"
  "first_date": "2026-10-01",             // of the rows listed here only, never of units elsewhere
  "newest_date": "2026-12-10",
  "units_listed": 2,
  "repairs_listed": 3,
  "units_elsewhere": 2,                   // affected units in other institution groups; only counted (AC-23)
  "made_on": "2026-12-16",
  "rows": [                               // report_date oldest first, then serial number
    {
      "serial_number": "TST-0001",
      "report_date": "2026-10-01",
      "fault_categories": ["Laser"],
      "parts": [ { "part_name": "Pump seal", "part_number": "P-100", "qty": 1 } ],   // every parts row of the report
      "fault_description": "text or null",
      "root_cause": "text or null"
    }
  ],
  "left_out_note": "Left out on purpose: people's names and contact details, email sender details, contract and work-order numbers, prices, report documents and page images, and links into the app."
}
```

**What goes in** (AC-17, AC-21, R-9): only the fields above, read from the stored, approved values of the listed finalized reports (`report_date`, `extracted_fields.fault_category`, `components_replaced`, `fault_description`, `root_cause`), the instrument's serial number, the model record's name and manufacturer, and the institution's name. Nothing is read from documents.

**What never goes in** (AC-18): instrument names (they can hold internal room or person words), report ids, links or URLs into the app, lab manager, technician, issuer or any other person field, email source or sender data, work-order and contract numbers as fields, prices, labor hours, attachments, scans or page images.

**Scrub, again** (AC-18). Every free-text value written into the summary (each fault category, part name, `fault_description`, `root_cause`, and the pattern label) goes through `services/privacy.scrub_text` at build time, even though it was scrubbed when stored. After that, the serial numbers of the pattern's units in other institution groups, and the names of those institutions, are removed from the text wherever they appear (whole value, case ignored), so free text cannot leak what AC-23 counts only. A value that ends up empty is `null`.

**Units elsewhere** (AC-23, R-10). Only `units_elsewhere` is given: no serial number, date, count of repairs or institution name of another group appears anywhere in the preview or the files.

**PDF** (`reportlab`, built like `services/pdf_report.py`: the same page size, styles and `_safe` escaping). One pattern per file, laid out to fit one page: the title, the model and maker, the pattern and the rule line, the institute name (or "No institute recorded"), the dates, "Made on <date>", the rows as a table (serial number, report date, fault category, parts, fault description, root cause), the line "<n> more units elsewhere" when `units_elsewhere > 0`, and `left_out_note` as a small footer. A pattern with many rows continues the table on the next page rather than dropping rows. Same fonts as the report PDF (so text in a script the default font lacks prints as it does there today).

**CSV.** A header row, then one row per entry of `rows`, same order. Columns: `model`, `manufacturer`, `pattern`, `institute`, `serial_number`, `report_date`, `fault_category` (`; `-joined), `parts` (`<name> (<number>) x<qty>` joined with `; `), `fault_description`, `root_cause`. Every cell goes through the same formula guard as the reports export (`_csv_cell` in `routers/reports.py`). The "more units elsewhere" line and the left-out note are not in the CSV (rows only, R-8).

Download headers: `Content-Disposition: attachment; filename="fault-pattern-summary-<made_on>.pdf"` (or `.csv`; no model or institution name in the file name), `Cache-Control: no-store`.

Errors, checked in this order (the same for all three):

| Code | When | Detail |
|---|---|---|
| 422 | `pattern` missing (FastAPI's own validation) or blank | FastAPI's body / `Say which fault pattern.` |
| 404 | model not found | `Model not found` |
| 422 | `institution` given but neither a UUID nor `none` | `institution must be an institute id or "none".` |
| 404 | no active pattern of this model has that key (ended, changed, or never was) | `No active fault pattern matches this. It may have ended or changed; reload the patterns.` |
| 422 | `institution` left out and the pattern's units are in more than one group | `Pick the institute for the summary: this pattern has units at more than one.` |
| 409 | `institution` given and none of the pattern's units is in that group (including an id that is not an institution) | `None of this pattern's units are at that institute.` |

## Changes to existing endpoints

None. `GET /instrument-models/{model_id}/reliability` keeps its response and values (AC-11); the only change behind it is that its repairs query moves into a shared helper.
