# BookitLab usage upload: product brief

Status: product questions decided 2026-12-31 (see Changes); ready for the architect. No building until the user says so.
Owner: lead (product-manager role). Date: 2026-12-31. Task: SL-233.

## Problem and users

The user picked this direction on 2026-12-30 ("Bookit link"), confirmed that the labs book instruments in **BookitLab** (bookit-lab.com), and chose a **usage file upload** for the first version, with BookitLab's API later ("Usage file upload").

Service Ledger knows each instrument's repairs, downtime and parts, but not how much the instrument is used. Usage lives in BookitLab, where most users book instrument time. Without it, a model that fails twice a year cannot be told apart from one that fails twice a year while running four times the hours, and nobody can see how many booked hours a repair took away.

Users:
- **Lab manager** (core facility manager): uploads a BookitLab usage export now and then, and reads usage next to repairs for their instruments.
- **Anyone comparing models**: reads failures per hour of use on the model page, not only failures per year.

## Goals

- An editor uploads a BookitLab reservation export (the "Sheet2" layout the user sent on 2026-12-31) and Service Ledger keeps the hours each instrument was booked and used.
- The API returns each instrument's hours of use per month next to its repairs and downtime.
- The API returns repairs per 100 hours of use per model, for the Reliability figures.
- The API returns how many booked hours fell inside a repair's downtime.

## Non-goals (not in the first version)

- BookitLab's API or webhooks (later, once the facility has API access).
- Writing anything back to BookitLab, such as blocking bookings while an instrument is under repair.
- Who booked, which group, which budget, prices or billing. These columns are dropped on reading and never stored (US-4).
- Screens: the endpoints come first; the screens go to the external UI developer, as for the other recent features.
- Keeping the uploaded file. It holds people's names, so only the kept columns are stored (R-3).

## User stories and acceptance criteria

### US-1 Upload a usage export (must)
- AC-01 (must): An editor can upload a BookitLab reservation export as `.xlsx` or `.csv` with the headings `ID, Instrument Name, Service Group, Start Time, End Time, Status, Record Date, Cancelled Before (hh:mm:ss), Booked By, User Group, Remarks, Number of Usages, Last Modified At, Acc.Service, Duration (H), BudgetID, EquipmentId, AD Group, Booked By, Asset ID, Service Group ID`. Column order does not matter. The needed columns are `ID`, `Asset ID`, `Instrument Name`, `Start Time`, `End Time`, `Status`, `Duration (H)` and `Last Modified At`; a file missing one is refused with a message that names it. The other R-2 columns are kept when present.
- AC-02 (must): Uploading the same reservation again (same BookitLab `ID`) updates it when `Last Modified At` is newer and otherwise leaves it as it is. Overlapping exports never double-count.
- AC-03 (must): The upload answers with counts: rows read, added, updated, skipped, and rows whose instrument is not matched (US-2), without naming any person.

### US-2 Match BookitLab instruments to Service Ledger instruments (must)
- AC-04 (must): Each Service Ledger instrument can carry its BookitLab Asset ID. A reservation belongs to the instrument with that Asset ID.
- AC-05 (must): Reservations whose Asset ID matches no instrument are kept and listed as unmatched by BookitLab instrument name, so they count once the match is set.
- AC-05a (must): An editor uploads BookitLab's instrument list export (the "Sheet1" layout) once. Service Ledger suggests a match for each BookitLab instrument, by serial number against `Brand barcode number` first and by name second, and lists the rest as unmatched. A person confirms or changes each suggestion; only then is the Asset ID stored on the instrument. Nothing is matched without a confirmation (Q1).

### US-3 See usage next to repairs (must)
- AC-06 (must): Per instrument: hours of use per month, and the date range the uploaded data covers.
- AC-07 (must): Per model (Reliability): repairs per 100 hours of use over the period the data covers, withheld below the existing minimum sample, with a note when some instruments have no usage data.
- AC-08 (must): Per repair: booked hours that fell inside its downtime (fault noticed to service ended), when both are known.

### US-4 Privacy (must)
- AC-09 (must): `Booked By` (both columns), `User Group`, `AD Group`, `BudgetID`, `Remarks` and `Acc.Service` are dropped while reading and never stored, logged or returned. A test proves an upload with these filled in stores none of them.
- AC-10 (must): Neither uploaded file (the reservation export or the instrument list) is kept after reading.

## Product rules

| ID | Rule | State |
| --- | --- | --- |
| R-1 | Source is the BookitLab reservation export; the instrument list export (the "Sheet1" layout) is used only to set matches (AC-05a). | decided (Q1, user, 2026-12-31) |
| R-2 | Kept per reservation: BookitLab ID, Asset ID (used for matching, AC-04), EquipmentId (kept for reference only), Instrument Name, Service Group, Service Group ID, Start Time, End Time, Record Date, Status, Cancelled Before, Number of Usages, Duration (H), Last Modified At. | assumed |
| R-3 | People, groups, budgets, remarks and billing columns are never stored (AC-09, AC-10). Instrument list columns naming people (Instrument expert/s, Contact person/s) are never read. | decided (user, 2026-12-30: "only instrument, times and hours") |
| R-4 | A reservation counts as use unless its `Status` is a cancelled, rejected or no-show value; hours are `Duration (H)`. The status values that do not count live in one setting, and the upload answer lists any status value it has not seen before, so the list can be corrected (Q2). | decided (lead, under the user's standing instruction, 2026-12-31) |
| R-5 | Times are read as Israel time (the BookitLab export has no time zone). | assumed |
| R-6 | Only editors upload; read-only users can see the figures (when per-user sign-in exists; today everyone behind the shared password). | assumed |

## Open questions
None. Q1 to Q3 were decided on 2026-12-31 (see Changes).

## Changes
- 2026-12-31: First draft from the user's picks of 2026-12-30 and the export headings sent on 2026-12-31 (headings only, no data).
- 2026-12-31: Q1 decided by the coordinator under the user's standing instruction of 2026-12-16 (the coordinator answers the lead's questions with a recommendation, the lead continues, both logged): suggest, then confirm. A one-time instrument list upload suggests matches by serial number first and name second; a person confirms each; the BookitLab Asset ID is stored on the instrument (AC-05a). That needs a new nullable column on instruments; the migration comes to the coordinator or the user before merging.
- 2026-12-31: Q2 decided by the lead under the same instruction: every reservation counts as use except cancelled, rejected or no-show statuses, kept in one setting; hours from `Duration (H)`; unknown status values are reported by the upload (R-4).
- 2026-12-31: Q3 decided by the lead under the same instruction: build order is hours per month per instrument (AC-06) first, then repairs per 100 hours per model (AC-07), then booked hours inside a repair's downtime (AC-08). All three stay must.
- 2026-12-31: The user confirmed Q1 in their own words: "Ok, fine with option 1".
