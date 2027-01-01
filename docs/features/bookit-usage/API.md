# BookitLab usage upload: API

The [product brief](PRODUCT.md) is the source of the acceptance criteria (`AC-nn`) and rules (`R-n`). The [data model](DATA_MODEL.md) and the feature's section in [`docs/PLAN.md`](../../PLAN.md#bookitlab-usage-upload) go with this file. Draft by the architect, 2026-12-31; frozen during the wave.

**No screens in this feature** (plan D-1): the API returns what the later screens show. **Existing endpoints do not change** (plan D-5): `InstrumentOut`, `/instrument-models/{id}/reliability`, `/reports/{id}` and the rest keep their responses.

All endpoints live in one new router, `backend/app/routers/bookit_usage.py` (one include line in `main.py`), behind the same sign-in as the rest of the app (today the shared password). **Editors only** (R-6): the two upload endpoints (reservations, instrument-list suggestions) and the two match endpoints (PUT and DELETE) are the write endpoints; the router lists them in one constant, `EDITOR_ONLY_PATHS`, so per-user sign-in can guard them later. Today there are no roles, so nothing is refused for a role (plan D-9).

## Settings and constants

| Name | Where | Value | Meaning |
|---|---|---|---|
| `BOOKIT_NOT_COUNTED_STATUSES` | environment (`Settings.bookit_not_counted_statuses`, `backend/.env.example`) | default `Cancelled,Canceled,Rejected,No Show,No-Show,NoShow`; comma separated, each value trimmed, blanks dropped, compared ignoring case | the `Status` values that are not use (R-4). Read by the service through an argument, so tests can set it |
| `MAX_UPLOAD_BYTES` | `services/bookit_import.py` | 10 MB (`10 * 1024 * 1024`) | larger bodies get `413` |
| `MAX_ROWS` | `services/bookit_import.py` | 50 000 data rows | more gets `422` |
| `MIN_REPAIRS` | `services/model_reliability.py` (existing) | 3 | repairs per 100 hours is withheld below this (AC-07) |

## Reading the files (AC-01, AC-09, AC-10, R-3, R-5)

- **Format** by content: a body starting with the zip signature (`PK\x03\x04`) is read as `.xlsx` with `openpyxl` (`read_only=True`, `data_only=True`; plan D-2); anything else is read as `.csv`: UTF-8 (a BOM is dropped), else Windows-1255; delimiter `,`, `;` or tab, sniffed from the heading line. A file that is neither (unreadable zip, binary, undecodable) gets `415`. `.xls` (old Excel) is not read: `415` with "Save the export as .xlsx or .csv". **For now only `.csv` is accepted** (owner decision 2027-01-01): a body with the zip signature gets `415` asking to save the export as `.csv`, before anything parses it, because a crafted `.xlsx` can make openpyxl use gigabytes of memory; the `.xlsx` reader stays in the code, switched off, until #681. A required `ID`, `Asset ID` or `Status` longer than 64 characters makes the row `missing_value`.
- **Sheet**: in an `.xlsx`, the first worksheet whose heading row has every needed heading for that upload; if none has, `422` naming the headings missing from the first worksheet. So a workbook holding both the instrument list ("Sheet1") and the reservations ("Sheet2") works for both uploads.
- **Heading row**: the first non-empty row within the first 10 rows. Headings are matched after trimming and collapsing spaces, ignoring case; column order does not matter (AC-01). A needed heading that appears twice gets `422` naming it. `Booked By` appears twice in the export; it is dropped, so that is fine.
- **Allowlist reading** (AC-09, R-3): the reader takes only the columns of the allowlist below, by heading. Every other column (`Booked By` both times, `User Group`, `AD Group`, `BudgetID`, `Remarks`, `Acc.Service`, and in the instrument list `Instrument expert/s`, `Contact person/s` and anything else) is never copied out of the row, never stored, logged or returned. In an `.xlsx` the reader asks openpyxl only for the allowlisted column indexes.
- **Times** (R-5, plan D-8): Israel wall-clock time, stored without a zone. `.xlsx` date cells are used as they are; text cells accept `DD/MM/YYYY HH:MM[:SS]`, `DD.MM.YYYY HH:MM[:SS]` and `YYYY-MM-DD[ T]HH:MM[:SS]` (day first: never month first). Anything else makes the row invalid.
- **Numbers**: `Duration (H)` is a number (a `,` decimal mark is accepted) or `H:MM[:SS]`; at least 0 and at most 744 (a month), else the row is invalid. `Number of Usages` is a whole number or blank (blank or unreadable is stored as `NULL`, the row stays valid). IDs read from numeric `.xlsx` cells lose a trailing `.0` (`1234.0` becomes `1234`).
- **The file is not kept** (AC-10): the body is read into memory by the capped route, parsed, and dropped when the request ends. Nothing is written to attachment storage, a temp directory of the app's own, or the jobs table. (The multipart parser's own spooled temp file, if any, is closed and removed by the framework at the end of the request.)
- **Logs** (AC-09): one structured line per upload with the upload kind, the byte size and the counts. Never a cell value, a heading other than the needed ones, a row, a file name, or a parser exception's text (parser errors are caught and turned into the `422` messages below, which name headings and row numbers only).

### Reservation export allowlist (R-2)

Needed (a file missing one gets `422` naming each missing heading, AC-01): `ID`, `Asset ID`, `Instrument Name`, `Start Time`, `End Time`, `Status`, `Duration (H)`, `Last Modified At`.
Kept when present: `EquipmentId`, `Service Group`, `Service Group ID`, `Record Date`, `Cancelled Before (hh:mm:ss)`, `Number of Usages`.

A data row is **invalid** (counted under `skipped_invalid`, with its reason and sheet row number) when `ID`, `Asset ID`, `Instrument Name` or `Status` is blank, a time or the duration cannot be read, or `End Time` is before `Start Time`. An entirely empty row is ignored and not counted.

### Instrument list allowlist (AC-05a)

Needed: `Bookitlab Asset ID` and the BookitLab name under the heading `Name` (the owner's heading row of 2026-12-31). Read when present: `Brand barcode number`. Nothing else is read; in particular `Instrument expert/s` and `Contact person/s for Instrument` are never read (R-3). Headings are matched after trimming and ignoring case (plan D-12).

## Endpoints

### `POST /bookit/reservations/upload` (AC-01 to AC-03, AC-05, R-4)

Multipart form, one field `file`. Editors only.

Rows are upserted by `bookit_id` in one transaction, with `INSERT ... ON CONFLICT (bookit_id) DO UPDATE ... WHERE` the incoming `last_modified_at` is newer than the stored one (AC-02), so overlapping exports never double-count and two uploads at once cannot overwrite a newer row with an older one. A stored row with `NULL` `last_modified_at` is updated by any row with a date; an incoming blank `Last Modified At` never updates a stored row. The same `ID` twice in one file: the one with the newest `Last Modified At` is used (the others count as `skipped_unchanged`). Each stored row gets `instrument_id` from the instrument whose `bookit_asset_id` equals its `asset_id`, else `NULL`.

`200` → `ReservationUploadOut`:

```jsonc
{
  "rows_read": 1200,            // data rows (empty rows not counted)
  "added": 1100,
  "updated": 40,
  "skipped": 60,                // skipped_unchanged + skipped_invalid
  "skipped_unchanged": 55,      // same ID, Last Modified At not newer (AC-02)
  "skipped_invalid": 5,
  "invalid_rows": [             // at most 50, in sheet order; row = the sheet's row number
    {"row": 17, "reason": "end_before_start"}   // reasons: missing_value, unreadable_time, unreadable_duration, end_before_start
  ],
  "unmatched_rows": 80,         // stored rows of this file whose Asset ID matches no instrument (AC-03, AC-05)
  "unmatched_assets": 3,        // distinct such Asset IDs (see GET /bookit/unmatched)
  "covers_from": "2026-01-01T08:00:00",  // earliest Start Time in the file's valid rows
  "covers_to": "2026-12-30T18:00:00",    // latest End Time
  "status_values": [            // every Status in the file's valid rows (R-4)
    {"status": "Approved", "rows": 1100, "counted": true, "new": true},
    {"status": "Cancelled", "rows": 95, "counted": false, "new": true}
  ]
}
```

`new` is true when no reservation stored before this upload had that status value (ignoring case), so the not-counted list can be corrected (R-4). No person, group, budget or remark appears (AC-03, AC-09).

### `POST /bookit/instrument-list/suggestions` (AC-05a)

Multipart form, one field `file` (the instrument list export). Editors only. **Stores nothing**: no column, no table, no cache.

For each BookitLab instrument (one per distinct `Asset ID`; a repeated Asset ID uses its first row):
1. **Already matched**: an instrument already has this `bookit_asset_id`: `state: "matched"`, that instrument, no suggestion.
2. **By serial**: `Brand barcode number`, trimmed, all whitespace removed, ignoring case, equals exactly one unmatched instrument's `serial_number` normalized the same way: `state: "suggested"`, `by: "serial"`.
3. **By name**: else the BookitLab name, trimmed, spaces collapsed, ignoring case, equals exactly one unmatched instrument's `name` normalized the same way: `state: "suggested"`, `by: "name"`.
4. Otherwise `state: "unmatched"`, with `reason`: `"several"` when step 2 or 3 found more than one instrument, else `"none"`.

An instrument suggested for two Asset IDs keeps only the serial suggestion; with two of the same kind, both become `unmatched`/`several`. "Unmatched instrument" means one whose `bookit_asset_id` is `NULL`.

`200` → `InstrumentListSuggestionsOut`:

```jsonc
{
  "rows_read": 42,
  "skipped_invalid": 1,          // blank Asset ID or name
  "items": [                     // order: suggested, then unmatched, then matched; by BookitLab name within each
    {
      "asset_id": "A-1017",
      "bookit_name": "Cytometer room 3",
      "brand_barcode_number": "TST-0001",   // null when the column or cell is blank
      "state": "suggested",                 // suggested | unmatched | matched
      "by": "serial",                       // serial | name | null
      "reason": null,                       // several | none | null
      "instrument": {"id": "…", "name": "…", "serial_number": "TST-0001"}   // the suggestion or the current match; null when unmatched
    }
  ],
  "counts": {"suggested": 30, "unmatched": 10, "matched": 2}
}
```

### `PUT /bookit/matches/{instrument_id}` (AC-04, AC-05a)

Body `{"asset_id": "A-1017"}` (trimmed; 1 to 64 characters). Editors only. The person's confirmation: sets `instruments.bookit_asset_id` and, in the same transaction, sets `instrument_id` on every reservation with that `asset_id` and clears it on reservations of the instrument's previous Asset ID, if any (plan D-6). Setting the value it already has is a no-op `200`. The Asset ID need not appear in any reservation yet (the instrument list may come first).

`200` → `MatchOut`: `{"instrument_id", "name", "serial_number", "asset_id", "reservations": 120, "hours": 310.5}` (`hours` counted per R-4; `reservations` counts every status). As built the schema is named `BookitMatchOut` (`MatchOut` was taken).
Errors, in this order: `404` unknown instrument; `422` blank or too long; `409` the Asset ID is on another instrument: `{"detail": "…", "instrument_id": "<that instrument>"}` (clear that match first).

### `DELETE /bookit/matches/{instrument_id}` (AC-04)

Editors only. Clears the instrument's `bookit_asset_id` and the `instrument_id` of its reservations (they become unmatched and are kept, AC-05). `204`, also when it had none; `404` unknown instrument.

### `GET /bookit/matches` (AC-04)

`200` → `list[MatchOut]`: every instrument with a `bookit_asset_id`, by instrument name.

### `GET /bookit/unmatched` (AC-05)

Reservations whose `asset_id` matches no instrument, one row per `asset_id`, most counted hours first:

`200` → `list[UnmatchedAssetOut]`: `{"asset_id", "instrument_name", "reservations", "hours", "first_start", "last_end"}`. `instrument_name` is the name on that asset's reservation with the newest `last_modified_at` (else the latest `start_at`). `hours` counted per R-4; `reservations` counts every status.

### `GET /instruments/{instrument_id}/usage` (AC-06)

Hours of use per month next to repairs and downtime. A reservation counts as use unless its status is in `BOOKIT_NOT_COUNTED_STATUSES` (R-4); its hours are its `duration_hours`, all in the month of its `start_at` (plan D-10).

`200` → `InstrumentUsageOut`:

```jsonc
{
  "instrument_id": "…",
  "asset_id": "A-1017",          // null when not matched
  "has_usage": true,             // false: not matched, or no reservations; months is then []
  "covers_from": "2026-01-01",   // date of the earliest start_at of the instrument's reservations (any status)
  "covers_to": "2026-12-30",     // date of the latest end_at
  "total_hours": 1450.25,
  "months": [                    // every month from covers_from to covers_to, oldest first, zero months included
    {"month": "2026-01", "hours": 120.5, "reservations": 41, "repairs": 1, "downtime_days": 2.5}   // reservations here: only those that count as use (R-4)
  ]
}
```

`repairs`: finalized repair reports (the Reliability filter, `model_reliability.finalized_repairs_query` base) on this instrument with `report_date` in that month. `downtime_days`: working days of those and other repairs' downtime that fall in that month, from `downtime.report_slots` (half days, as the model page's downtime months). `404` unknown instrument.

### `GET /instrument-models/{model_id}/usage-reliability` (AC-07)

Repairs per 100 hours of use per model, over the period the data covers. A new endpoint; `/reliability` does not change (plan D-5).

For each instrument of the model with usage (`has_usage` above), its covered period is `covers_from` to `covers_to`. `hours` = the sum of counted hours of those instruments; `repairs` = their finalized repairs (Reliability filter) whose `report_date` falls inside that instrument's own covered period; `repairs_per_100_hours = round(repairs / hours * 100, 2)`.

`200` → `ModelUsageReliabilityOut`:

```jsonc
{
  "model_id": "…",
  "instruments": 5,
  "instruments_with_usage": 3,
  "instruments_without_usage": [{"id": "…", "name": "…", "serial_number": "TST-0003"}],  // the note (AC-07)
  "covers_from": "2026-01-01",   // earliest covers_from of the instruments with usage; null when none
  "covers_to": "2026-12-30",
  "hours": 4200.0,
  "repairs": 7,
  "repairs_per_100_hours": 0.17,  // null when withheld
  "withheld": null,               // "too_few_repairs" (repairs < MIN_REPAIRS) | "no_usage" (hours == 0) | null
  "min_repairs": 3
}
```

`404` unknown model.

### `GET /reports/{report_id}/booked-hours` (AC-08)

Booked hours that fell inside the repair's downtime, for any report (so the report page can always call it).

Downtime window (plan D-11): from the fault-noticed date at 00:00 (`am`) or 12:00 (`pm`) to the service-end date at 12:00 (`am`) or 24:00 (`pm`), using the same known-or-unknown rule as the report's downtime (`downtime._span`, made public as `downtime.downtime_span`, behaviour unchanged). Calendar time, not working days. A reservation's share of its hours inside the window is `duration_hours × overlap ÷ (end_at − start_at)`; a zero-length reservation counts whole when its start is inside the window.

`200` → `ReportBookedHoursOut`:

```jsonc
{
  "report_id": "…",
  "known": true,
  "reason": null,          // when known is false: not_a_repair_or_no_downtime | no_instrument | no_usage | not_covered
  "window_from": "2026-03-02T00:00:00",
  "window_to": "2026-03-06T00:00:00",   // end, not included: service end pm = the next day's 00:00
  "booked_hours": 6.5,     // counted reservations (R-4)
  "booked_reservations": 3,
  "not_counted_hours": 12.0,    // cancelled, rejected or no-show reservations in the window (plan D-11)
  "partly_covered": false       // true when the window starts before covers_from or ends after covers_to
}
```

`not_covered`: the window lies wholly outside the instrument's covered period. `no_usage`: the instrument has no matched reservations. `404` unknown report.

## Errors (upload endpoints), in this order

| Code | When | Message names |
|---|---|---|
| `413` | body over `MAX_UPLOAD_BYTES` (checked on the declared length and while reading a chunked body, as the template upload does) | the limit |
| `422` | no `file` field, or an empty file | the field |
| `415` | not `.csv` (for now also any `.xlsx`; also `.xls`, undecodable text) | the accepted formats, or for an `.xlsx` a message to save it as `.csv` |
| `422` | no heading row, a needed heading missing (all of them listed), or a needed heading twice | the headings |
| `422` | more than `MAX_ROWS` data rows (nothing stored) | the limit; "split the export" |
| `200` | otherwise; invalid rows are skipped and counted, the rest stored | |

A `422` or `415` stores nothing. Messages never quote a cell value.

## Privacy (AC-09, AC-10)

- Stored: only the R-2 columns of each reservation, and an Asset ID on a confirmed instrument. Returned: those, counts and hours, instrument names and serial numbers as other screens show them.
- Never stored, logged or returned: `Booked By` (both), `User Group`, `AD Group`, `BudgetID`, `Remarks`, `Acc.Service`; in the instrument list, `Instrument expert/s`, `Contact person/s` and every other column outside the allowlist.
- Files are not kept (see Reading the files).
- Tests (SL-237): an upload with every dropped column filled with invented, recognisable values (for example `Invented Booker 7`) stores none of them in any text column of `bookit_reservations` or `instruments`, returns none in the response, and logs none (`caplog`); the `BookitReservation` model has no column for them; nothing is written to the attachment storage directory.
