# Lab manager on the instrument: screen notes

Short notes for issue #450 ([brief](PRODUCT.md), [API](API.md)). Use the wording the screens use today: the label is "Lab manager" everywhere, and an empty value is "—" in lists. Nothing new is designed beyond what the decisions need.

## Instrument editor (Admin > Instruments, new and edit; `InstrumentForm.tsx`)

- A new text box labelled **Lab manager**, placeholder "Name (optional)", in the row with Institute, Room name and Distributor, after Distributor. On a phone the row stacks like the others.
- Not required; not in "Still needed". Saved trimmed; saving it empty clears it (AC-01).
- Not added to the quick "add instrument" panel in intake (`AddInstrumentPanel.tsx`): the lab manager is set later in the editor.

## Instrument page (`InstrumentDetailScreen.tsx`)

- The header line under the name ends with " · Lab manager: Dana Example" when set (after the distributor part), nothing when not (AC-02).
- The report history rows keep their "Lab manager" cell; it now shows the same instrument value on every row.

## Review screen and report page (`ReviewScreen.tsx`, `review/ReviewHeader.tsx`; used by intake and by the report page)

- Under the heading (below the instrument line when there is one), one plain, muted line: **Lab manager: Dana Example**, `data-testid="review-lab-manager"`. Text only: no box, no link, no Change button (AC-06).
- No line at all when the report's instrument has none, or before an instrument is chosen (AC-05).
- It shows the value from the report (`technician_name`), so after the instrument is chosen or changed it follows the report the server returns.

## Intake and batch upload

- Remove the "Your name (optional)" box from the intake screen (`intake/IntakeScreen.tsx`) and the "Technician" box from batch upload (`BatchIntake.tsx`), with their now unused CSS (`.intake-name`, `.batch-tech`). Reports are started without a name.

## Unchanged screens (value now comes from the instrument)

Reports list row and its "Lab manager" sort, the model page and work timeline lists, duplicate and serial notices ("… by Dana Example"), the Lab manager filter box on Reports and Analytics, its chip "Lab manager: …", saved filters and the kept search, CSV and PDF. No wording changes.
