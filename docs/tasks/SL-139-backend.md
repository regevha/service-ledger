# SL-139 backend hand-off

`GET /instrument-models/{id}/reliability` now also returns:
- `repairs_with_downtime` (int): finalized repairs with a computed downtime. `repair_count` is the "of M".
- `downtime_months` (list of `{month: "YYYY-MM", working_days: float}`): ascending, every month from the first to the last with a counted half day, zero months included; `[]` when none.

How: `services/downtime.py::report_slots` gives each repair's set of (date, half) slots (None when downtime is unknown, same rule as `report_downtime`). `model_reliability.py` unions them per instrument (overlaps count once), sums per month across units, value = 0.5 * slots. A repair spanning a month end adds each half day to the month of its slot date.

Cap: for the chart only, a span is cut to the 3660 days before the service date (a mistyped year cannot walk centuries). The report's own downtime is unchanged. A cut report still shows a long run of months; the frontend may want to scroll or limit the axis.

Tests: `backend/tests/test_model_downtime.py`. Codegen regenerated `frontend/src/generated/api-schema.ts`.
