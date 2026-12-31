# BookitLab sample export files (invented)

Invented files under the exact headings of a BookitLab export, to try the usage uploads. No real person, group, budget, contact or account appears in them. Regenerate them with `python docs/features/bookit-usage/demo/make_samples.py` (needs `openpyxl`, which is in the backend's requirements). The CSV files come out byte for byte the same; the `.xlsx` differs only in its saved time.

| File | What it holds |
| --- | --- |
| `bookitlab-export.xlsx` | Both sheets as BookitLab exports them: `Sheet1` is the instrument list, `Sheet2` the reservations. Times are date cells. |
| `instrument-list.csv` | The instrument list alone (all 49 headings). |
| `reservations.csv` | The reservations alone (all 21 headings, `Booked By` twice), times written day first (`DD/MM/YYYY HH:MM`). |

## The instruments
They fit the demo seed (`python -m app.seed_bookit_usage_demo`). The seed already links TST-A001 to TST-U001 and TST-A002 to TST-U002, so after the seed those two show as already matched; the last column is what a database without those links suggests:

| BookitLab asset | Name in BookitLab | Brand barcode number | Expected suggestion |
| --- | --- | --- | --- |
| TST-A001 | Invented Usage Unit 1 | TST-U001 | TST-U001, by serial number |
| TST-A002 | Usage demo unit 2 | (blank) | TST-U002, by name |
| TST-A003 | Invented Spare Unit | TST-U003 | TST-U003, by serial number |
| TST-A099 | Invented Unmatched Unit | TST-X999 | no match |

## The reservations (December 2026)
14 rows: 8 Completed (one of them the invalid row) and 2 Approved (counted as use), 1 Cancelled, 1 Rejected and 1 No Show (not counted), 1 with a status the app has not seen before (`Waiting for approval`, listed by the upload), 2 on the unmatched asset TST-A099, 1 invalid row (ends before it starts), and 1 duration written as `2:15`. The people, group, budget, remark and billing columns hold placeholders such as `Invented Booker 1`, so an upload shows that they are dropped and never stored. The `.xlsx` holds the same 14 reservations, so uploading it after `reservations.csv` finds every valid row unchanged.
