# Fleet fault patterns: product brief

Status: questions answered 2026-12-12; ready for the architect. No open product questions.
Owner: product-manager. Date: 2026-12-12.

## Problem and users

The user picked "Fleet fault pattern: spot the same fault showing up on several units of one model, which is worth raising with the vendor" from a list of ideas ("2 sounds interesting", 2026-12-12), then asked for this brief ("Write the brief") after four directions were proposed: a time window, parts as a signal, an alert on Home, and a short summary to send to the vendor.

Part of this exists. The model page's Reliability section (`services/model_reliability.py`, `ModelReliabilitySection.tsx`) already lists, from a model's finalized repair reports, each fault category with its number of repairs and of instruments, a "repeat fault" label when one instrument had the category twice, and the parts replaced most. What it does not do:
- It counts all time, so a fault that hit three units last month looks the same as one spread over ten years.
- Its parts list comes from the fleet analytics, which counts every report type (a planned part in a maintenance kit counts like a repair) and counts reports, not instruments.
- Nobody sees anything unless they open that model's page.
- There is nothing to hand to the vendor.

Users:
- **Facility manager**: keeps the service history of a group of instruments and talks to the vendor. Wants to know early that a model has a recurring problem, and to have the evidence ready when raising it.
- **Approver**: checks and approves reports. Today anyone behind the shared password; per-user sign-in is planned (SL-38 onward) and not built.

## Goals

- When the same fault category, or the same part, shows up in repairs on several units of one model within a recent period, the app says so on its own.
- The person sees it on Home without opening the model page, and can open the evidence (the affected units and repairs) in one step.
- The person can download a short summary of one pattern, safe to send outside, to raise with the vendor.
- The app is honest about what it could not count (repairs with no fault category, no parts table or no date).

## Non-goals (not built in the first version)

- Sending anything to the vendor. The person downloads the summary and sends it themselves.
- Any new Claude call. Patterns come from fields already read and approved, so they never use the 60-a-day cap.
- Filling in missing fault categories by reading reports again (possible `later`, uses the cap).
- Repeated repairs on one unit. That is the separate "repeat repair flag" brief; the existing "repeat fault" label stays as it is here.
- Patterns across models (for example all models of one maker), across instrument types, or predictions of the next failure.
- Email, push or other notifications outside the app.
- Marking a pattern as seen, dismissed or "sent to vendor" (`later`, Q2).
- Excel export with charts (open issue #397, separate).
- Sign-in, roles and per-user views (separate plan).
- Changes to the existing Reliability figures.
- A setting to change the pattern threshold (R-3 is fixed).

## User stories and acceptance criteria

### US-1 A pattern is found (must)
As a facility manager, I want the app to find a fault that hits several units of one model in a short time.

- AC-01 (must): A fault category pattern exists for a model when finalized repair reports on at least **N different instruments** of that model carry the same fault category, with report dates within **D days** of each other. N = 2 and D = 90, fixed (R-3). So two units of one model with "Laser" repairs 40 days apart make a pattern; the same two repairs 120 days apart do not.
- AC-02 (must): A part pattern exists for a model when the same part appears in the parts replaced table of finalized repair reports on at least N different instruments of that model within D days. The same part means the same part number when both rows have one, otherwise the same part name ignoring case and spacing (R-5).
- AC-03 (must): Only finalized **repair** reports count. Drafts, reports in review and other report types (preventive maintenance, installation and so on) never make or grow a pattern, so a part in a planned maintenance kit is never flagged. A tester checks this with a maintenance report that replaces the same part on three units.
- AC-04 (must): Units are counted once each. Two repairs on the same instrument count as one unit toward N (they are still listed as evidence).
- AC-05 (must): A pattern is "active" while its newest repair is within the last D days. An active pattern that gains a repair on a further unit, or a further repair, shows the new count; it is not shown twice.
- AC-06 (must): A repair with no report date is left out of patterns. A repair with no fault category does not feed category patterns, and one with no parts table does not feed part patterns. The model page says how many of the model's repairs in the window were left out for each reason, as the Reliability section does today.
- AC-07 (must): Patterns are computed from all units of the model in the app, whichever institution or place they belong to.
- AC-08 (must): Changing or un-finalizing a report, or moving an instrument to another model, changes the patterns the next time they are shown. Nothing about a pattern is stored (R-7).

### US-2 See the pattern on the model page (must)
- AC-09 (must): The model page shows a "Fault patterns" part inside Reliability, above "Common fault categories", listing each active pattern: what it is (the fault category, or the part name and number), how many units and repairs, the first and newest report date, and the affected units (name and serial number). Each repair links to its report page.
- AC-10 (must): When the model has no active pattern, the part says so in one line and names the window ("No fault on 2 or more units in the last 90 days").
- AC-11 (must): The existing figures (days between repairs, Common fault categories, Parts replaced most, Downtime, the "repeat fault" label) show the same values as before for the same data. A tester compares them on the demo data before and after.

### US-3 See new patterns on Home (must)
As a facility manager, I want to see a new pattern without opening each model page.

- AC-12 (must): Home shows a "Fault patterns" card listing active patterns, newest repair first, at most 5, each with the model, what the fault is and how many units. Each row opens that model's page at its Fault patterns part. When there are more, the card says how many more.
- AC-13 (must): A pattern whose newest repair is within the last 14 days is marked "New" on Home. This is worked out from dates, not from who has looked (R-7).
- AC-14 (must): When there is no active pattern, the card shows one line ("No fault patterns in the last 90 days").
- AC-15 (later): A person can mark a pattern as seen or as sent to the vendor; it then leaves Home until a further unit is affected (needs stored pattern state, deferred by Q2).

### US-4 Summary for the vendor (must)
As a facility manager, I want a short summary of one pattern that I can send to the vendor.

- AC-16 (must): Each active pattern has "Download summary for vendor". Before the download, a preview shows exactly what the file holds, with a line saying what is left out.
- AC-17 (must): The summary holds: the model and maker, what the pattern is (fault category, or part name and number), the window, and one line per repair: instrument serial number, report date, fault category, parts replaced (name, number, quantity), and the fault description and root cause text when present. It lists the units of one institution only (R-10).
- AC-23 (must): The person picks the institution for the summary; when all affected units belong to one institution it is pre-picked. The institution's name is shown in the summary. Affected units at other institutions are counted in one line ("2 more units elsewhere") with no serial number, date or name of the other institution. A tester makes a pattern across two invented institutions and finds the second one's serial numbers and name absent from the first one's summary.
- AC-18 (must): The summary never holds: a person's name or contact (technician, engineer, sender, approver), the email sender or label of an email-sourced report (R-15 of the email intake brief), contract or work-order numbers, prices, the report PDFs or page images, internal report ids or any link into the app. Free text is passed through the same privacy scrub as stored values (`services/privacy.py`) again before it is written. A tester makes a pattern from invented reports whose text holds an invented engineer name with a role label, an email address and a contract number, and finds none of them in the file.
- AC-19 (must): The summary is a one-page-per-pattern PDF and the same rows as a CSV (R-8). Making it uses no Claude call and stores nothing.
- AC-20 (must): A tester exports a summary and checks every value in it against the reports it lists.

### US-5 Privacy and sharing (must)
- AC-21 (must): Patterns and the summary use only approved field values already stored on finalized reports. Nothing new is read from documents.
- AC-22 (must): No fixture, test, seed or screenshot for this feature uses a real serial number, model, vendor or person; tests use invented names and serial numbers only.

## Product rules

| # | Rule | Status |
|---|------|--------|
| R-1 | Scope is the four directions: a time window, parts as a signal, an alert on Home, and a vendor summary. | decided (user asked for this brief after the four were proposed, 2026-12-12) |
| R-2 | Patterns are within one model record (instrument `model_id`), never across models. | assumed |
| R-3 | A pattern needs 2 units within 90 days. Fixed, with no admin setting. | decided 2026-12-12 (Q3: "2 in 90 days") |
| R-4 | Only finalized repair reports count; the report date is the date used. | assumed |
| R-5 | Same part = same part number when both have one, else the same name ignoring case and spacing. Different spellings of one part are not merged. | assumed |
| R-6 | "New" on Home = newest repair in the last 14 days. | assumed |
| R-7 | Nothing about a pattern is stored; it is worked out each time from the reports. Seen and sent to vendor come `later`. | decided 2026-12-12 (Q2: "Not yet") |
| R-8 | The vendor summary is a PDF plus a CSV with the same rows. | assumed |
| R-9 | The summary carries serial numbers, dates, fault categories, parts and scrubbed fault text; no person, contact, contract or work-order detail, no email provenance, no documents, no links. | assumed (privacy rules in `docs/team/project-rules.md`; work-order numbers left out to be safe, cheap to add) |
| R-10 | A vendor summary lists the units of one institution, picked by the person, and names it. Other institutions' units are only counted. Patterns themselves still count every institution's units (AC-07). | decided 2026-12-12 (Q1: "One institution") |
| R-11 | Patterns never use the daily Claude cap. | decided (60-a-day cap, user decision) |
| R-12 | English UI and summary. | decided |

## Open questions

None. Q1 to Q3 were answered by the user on 2026-12-12 (see Changes).

## Cheap details, assumed (tell me to change any)
R-2, R-4, R-5, R-6, R-8, R-9 (work-order numbers left out); the 5 rows on Home (AC-12); the place of the Fault patterns part on the model page (AC-09).

## Related
- Separate brief in progress: repeat repair flag (repeated repairs on one unit).
- Open issue #397: Excel export of filtered reports and analytics (title only read).

## Changes

- 2026-12-12: First draft.
- 2026-12-12: User answered Q1 ("One institution"). R-10 decided; AC-17 updated; AC-23 added. No build had started, so no tasks are affected.
- 2026-12-12: User answered Q2 ("Not yet"). R-7 decided; AC-08, AC-13 and AC-15 reworded to point at R-7. No tasks affected.
- 2026-12-12: User answered Q3 ("2 in 90 days"). R-3 decided as fixed; AC-01 states the numbers; a threshold setting added to the non-goals. No tasks affected.
