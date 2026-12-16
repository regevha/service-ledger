# Repeat repair flag: product brief

Status: questions answered 2026-12-13; ready for the architect. No open product questions.
Owner: product-manager. Date: 2026-12-13.

## Problem and users

The idea as agreed with the user on 2026-12-12: "spot the same fault on the same instrument within, say, 30 days of a repair. That's an early sign of a bad fix, and it adds to the reliability figures per model." The user asked for this brief ("Create also a brief for the: repeat repair flag"). The 30 days was a placeholder; the user set the window to one year on 2026-12-13 (Q3).

Today a repeat repair is invisible unless someone remembers the last visit. The model page (Instruments > model > Reliability) tags a fault category "repeat fault" when any one unit has two or more repairs in that category, at any distance in time. It says nothing about which repair came back, how soon, or on which unit, and nothing shows on the instrument, the report or Home.

Users:
- **Lab manager** (core facility manager): keeps the service history of their instruments. Wants to know, soon after it happens, that a repair did not hold, so they can call the vendor back while the visit is fresh and before any warranty on the work runs out.
- **Approver**: checks and approves reports. Sees the flag on the report they are looking at.
- **Anyone comparing models**: reads the reliability figures per model, now including how often repairs come back.

## Goals

- When a finalized repair on one instrument matches a repair on the same instrument a short time before, both reports show it, and the instrument shows it.
- The lab manager sees new repeat repairs on Home without opening each instrument.
- The model page counts repeat repairs, so models can be compared on how well repairs hold.
- The flag says why it matched (same fault category, same part) and what could not be compared, in the same honest way the reliability page does today.

## Non-goals (not built in the first version)

- The same fault across several units of one model. That is the sibling brief, fleet fault patterns (`docs/features/fleet-fault-patterns/PRODUCT.md`). This brief is about one instrument whose repair came back.
- Email, digest or push alerts. The flag shows inside the app only. An alert can come later together with the maintenance-due alerts idea.
- A fault soon after a preventive-maintenance or installation visit. Only repair after repair is checked (later, if asked).
- Reading the free-text narrative (fault description, work performed, root cause) to decide whether two faults are the same. No new Claude calls: the flag is worked out from fields already stored.
- Telling the vendor, opening a ticket or changing a report's fields.
- Judging a person or vendor. The flag names no engineer, lab manager or vendor.
- A window per model or per institute, or one changed in the app's screens (one value for the whole app, set in the environment file, R-2).
- Export of repeat repairs to CSV or Excel (later, with issue #397).

## User stories and acceptance criteria

### US-1 See a repeat repair on the instrument (must)
As a lab manager, I open an instrument and see at once that a repair came back.

- AC-01 (must): A finalized repair report is a **repeat repair** when the same instrument has an earlier finalized repair whose service date is at most the window (default 365 days, R-2) before the later repair's start, and the two match under the match rule (R-3). The later repair's start is its fault-noticed date when filled in, otherwise its report date.
- AC-02 (must): The instrument page shows a "Repeat repairs" notice above the report history when the instrument has at least one repeat repair. Each line gives the earlier and the later service date, the days between them, what matched (for example "same fault category: fluidics", "same part: 1234-56 flow cell"), and opens either report.
- AC-03 (must): In the report history table, the later report of each pair is marked "Repeat repair". The earlier one is not marked.
- AC-04 (must): An instrument with no repeat repair shows no notice and no empty section.
- AC-05 (must): A chain (repair B comes back after A, then C after B) shows each later repair once, linked to the nearest earlier repair it matches. Two repairs with the same service date are not a pair (R-7).

### US-2 See it on the report (must)
As an approver or lab manager, I open a repair report and see that it is a repeat, or that it was followed by one.

- AC-06 (must): The report page of a repeat repair shows one line: "Repeat of the repair on <date>, <n> days earlier: <what matched>", with a link to the earlier report.
- AC-07 (must): The report page of the earlier repair shows one line: "Followed by a repeat repair on <date>, <n> days later", with a link.
- AC-08 (must): The flag follows the stored data. Changing a finalized report's fault category, parts, dates or instrument, or deleting a report, changes or removes the flag on the next page load. Nothing is kept from before.

### US-3 Repeat repairs in the reliability figures (must)
As someone comparing models, I see how often repairs on a model came back.

- AC-09 (must): The model page's Reliability section shows "Repeat repairs: <r> of <n> repairs came back within <window> days", and the share, from finalized repairs of that model. The share is withheld below the existing minimum of 3 repairs, as the other averages are.
- AC-10 (must): The Instruments table on the model page adds a "Repeat repairs" count per unit.
- AC-11 (must): The page says how many repairs could not be checked: repairs with no report date, and repairs that have neither a fault category nor parts (R-4). The wording matches the existing notes ("2 repairs have no report date and are left out").
- AC-12 (must): The existing all-time tag on the "Common fault categories" rows is relabelled "recurring on one unit", so it is not confused with a repeat repair. Its rule does not change (R-10).

### US-4 New repeat repairs on Home (must)
As a lab manager, I see new repeat repairs without opening every instrument.

- AC-13 (must): Home lists repeat repairs whose later repair was finalized in the last 30 days, newest first, at most 6 rows with a link to see all. Each row shows the instrument (model and serial number, as the waiting list does), the days between the repairs and what matched, and opens the later report.
- AC-14 (must): With none in that period Home shows nothing for it, not an empty card.
- AC-15 (must): Repeat repairs have a Home card of their own, separate from the fleet fault patterns card (R-15). Its exact look is for `DESIGN.md`.

### US-5 Planned visits never count (must)
As a lab manager, I don't want a planned visit to show up as a bad fix. The report type tells planned from unplanned (R-13).

- AC-16 (must): Preventive-maintenance reports are left out of the repeat check altogether. A PM visit never starts a window and never counts as a repeat, whatever it found or replaced, and it is not counted in the model's repeat repairs.
- AC-17 (must): A repair report is an unplanned visit. There is no manual "planned" mark: every later repair that matches is flagged, including a second repair visit to fit a part that was on order.
- AC-18 (must): An installation or upgrade report neither makes nor completes a pair (R-14).

### US-6 Hint while reviewing a new repair (later)
- AC-19 (later): On the review screen of a repair draft, a hint says the instrument had a finalized repair <n> days before, with its fault category and parts, so the approver can pick the fault category with that in mind. It never blocks approval.

### US-7 Honest limits, privacy and demo (must)
- AC-20 (must): Only finalized repair reports take part. Drafts, reports in review, and preventive-maintenance or installation reports never make or complete a pair.
- AC-21 (must): A repair with no report date is never part of a pair and is counted as "not checked" (AC-11).
- AC-22 (must): No flag, line, row or count names a person, vendor, issuer, contract or price. It shows dates, days, fault categories and parts only, the same fields other people already see on the shared reports.
- AC-23 (must): The demo seed has, with invented instruments and serial numbers, one repeat repair matched by fault category, one matched by part only, one repair outside the window, and one pair that cannot be compared, so every state can be shown and tested.
- AC-24 (must): No new Claude call and no change to reading or the daily cap of 60 jobs.

## Product rules

| # | Rule | Status |
|---|------|--------|
| R-1 | A repeat repair is a later finalized repair on the same instrument within the window of an earlier finalized repair, matched by R-3. | assumed (from the agreed idea) |
| R-2 | Window: one value for the whole app, set in the environment file (`REPEAT_REPAIR_WINDOW_DAYS`, like `JOB_RETENTION_DAYS`), default 365 days (one year). It is measured from the earlier repair's service date to the later repair's fault-noticed date, or its report date when no fault-noticed date was entered. | decided 2026-12-13 (Q3: "the duration can be up to one year"; "the one year window should be a parameter in the ENV file"); the setting's name and the dates used are assumed |
| R-3 | Match rule: same fault category (any shared choice) or the same part replaced (same part number when both have one, otherwise the same part name ignoring case and spacing). | decided 2026-12-12 (Q1: same category or same part) |
| R-4 | A pair where one report has neither a fault category nor parts is not flagged; it is counted as "could not compare". | assumed (follows the reliability page's honest-limits style) |
| R-5 | Only finalized repair reports count (AC-20). | assumed |
| R-6 | Worked out on every read from stored reports; nothing is stored. | assumed (same as maintenance and reliability today) |
| R-7 | A chain counts each later repair once, linked to the nearest matching earlier repair. Same-day pairs are not flagged (likely one visit or a duplicate upload). | assumed |
| R-8 | The flag shows dates, days, categories and parts only: no person, vendor, issuer, contract or price (AC-22). | decided (privacy rule in `docs/team/project-rules.md`) |
| R-9 | Home lists repeat repairs finalized in the last 30 days, up to 6 rows. | assumed |
| R-10 | The model page's existing all-time "repeat fault" tag keeps its rule and is relabelled "recurring on one unit". | assumed (cheap wording change; tell me to keep the old label) |
| R-11 | The match rule (categories, parts) is the same one fleet fault patterns uses. If the two briefs end up with different rules, the lead reconciles them before the architect plans either. | assumed |
| R-12 | English UI. | decided |
| R-13 | Planned or not is decided by the report type: preventive maintenance is planned and never counts; a repair is unplanned and can count. No manual mark. | decided 2026-12-13 (Q2: "any preventive maintenance is planned, any other type is not planned"; "should not cover preventive maintenance at all") |
| R-14 | An installation or upgrade visit is not a fault coming back, so it neither makes nor completes a pair. | assumed (tell me if a repair soon after an installation should count) |
| R-15 | Repeat repairs get their own Home card; fleet fault patterns get a separate one. | decided 2026-12-13 (Q4: "each one should have a card of its own") |

## Open questions

None. Q1 to Q4 were answered by the user on 2026-12-12 and 2026-12-13:
- Q1, what counts as the same fault: same fault category or the same part replaced (R-3).
- Q2, planned visits: the report type decides; preventive maintenance is left out of the repeat check altogether, with no manual mark (R-13, US-5).
- Q3, the window: one year, as a parameter in the environment file (R-2).
- Q4, Home: a card of its own, separate from fleet fault patterns (R-15, AC-15).

## Cheap details, assumed (tell me to change any)
R-2's choice of dates, R-4, R-5, R-6, R-7, R-9, R-10, R-11, R-14; the 6-row Home limit; the review-screen hint left as `later` (US-6).

## Changes

- 2026-12-12: First draft.
- 2026-12-12: User answered Q1 ("Category or part"): a repeat matches on the same fault category or the same part replaced. R-3 marked decided; AC-01 updated. No build had started, so no tasks are affected.
- 2026-12-13: User answered Q2 ("any preventive maintenance is planned, any other type is not planned"): planned visits are told apart by the existing report type, with no manual mark. US-5 rewritten (AC-16 to AC-18), R-6 now stores nothing, R-13 decided, R-14 assumed. No build had started, so no tasks are affected. The user added the same day that the repeat check "should not cover preventive maintenance at all" (AC-16).
- 2026-12-13: User answered Q3 ("the duration can be up to one year"): the window is 365 days. R-2 decided; AC-01 updated. Home still lists repeats finalized in the last 30 days (R-9), which is a separate figure. The user added that the window "should be a parameter in the ENV file": R-2 now names an environment setting with a default of 365 days; AC-09 shows whatever the setting is.
- 2026-12-13: User answered Q4 ("each one should have a card of its own"): repeat repairs get their own Home card. AC-15 updated, R-15 decided. No open product questions remain. No build had started, so no tasks are affected.
