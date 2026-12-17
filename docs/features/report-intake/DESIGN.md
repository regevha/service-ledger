# Designing report review

The reviewer needs to answer two questions quickly. Which visit is this?
Does the proposed value agree with its source? Keep the instrument identity,
the original evidence and the editable value close together.

[Workflow and acceptance cases](PRODUCT.md) · [API](API.md) · [Data model](DATA_MODEL.md)

## Make the next action clear

Home and New report share a compact picker. The drop target doubles as a
file chooser. Page-wide drop handling means the target can stay small.
Camera capture is useful on phones. A queue appears when there is work to
resume. A reviewer handling one file does not need to choose an intake mode.

Use the upload action to describe the user's intent. Reading, translation
and identification can follow automatically. Stop for choices that affect
the result, such as resolving two instruments of the same model.

## Keep the source above the input

Place an available excerpt above the editable value. On a phone the
keyboard opens below the input and can hide a reference placed beneath it.
Showing the source immediately also saves a tap per field. A shared excerpt
can serve several values when their relationship is clearer together.

For example, a time sheet may show the service date in the first column
and rounded labor hours in the last. Keep the LABOR heading, column labels
and row alignment visible. A divider marks a gap between selected columns.
This helps distinguish labor from a similar travel table.

For translated reports, show the original language so the reviewer can
check a translated reading. When a passage spans pages, preserve reading
order and page identity. If an excerpt is insufficient, open the original.
Fields without a match share a viewer. Zoom helps with small print. Search
depends on available document text and may be unavailable for a photograph.

### Boundaries to check when changing crops

- Include the identifying label and both ends of the relevant line.
- Prefer a complete passage over a smaller crop. If a heading is stranded
  on the preceding page, the reviewer may need both pages.
- Keep wrapped part names, numbers and quantities aligned. Exclude unrelated
  sections that could be mistaken for the source.
- Check the rendered result with a deliberately incorrect proposed value.
  The evidence should let the reviewer find and correct the discrepancy.

These are review criteria. Current crops can omit headings, include a
neighboring section or miss a parts table. Translated scans can have very
few matches. Keep the full source reachable in every such case.

## Adapt navigation to the screen

On phones, show the current section and progress. **Back** and **Next**
keep the user in the report. A section may offer **Confirm & next**.
The final action belongs at the end of the review. Desktop uses one
continuous field list so the reviewer can compare sections by scrolling.

Show confidence on the field where it can guide attention. A high percentage
describes the reading and says nothing about the completeness of a crop.
Use text and visible states for fields requiring a manual check. Display
editable service dates as `DD/MM/YYYY` to match day-first source forms.

## Recovery and accessibility checks

- Keep the save indicator beside the review actions. During a failed save,
  show **Not saved** and **Retry** with the user's correction still present.
  If another session changed the report, reconcile against the latest draft.
- Test opening the original, navigating the viewer and returning by keyboard.
  Check focus, icon names and the action to jump to an unchecked field.
- At phone width, open the keyboard and verify that the active input and
  navigation remain reachable. Check the bottom navigation for overlap.
- After finalization, display the result before offering another report.
  A deliberate transition makes the change of document clear.

See [content and control conventions](../../design-system/README.md) and
[focused browser checks](../../../frontend/README.md#report-intake-and-review).
