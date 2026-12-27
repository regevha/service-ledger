# Email intake: design brief

Owner: ux-reviewer (SL-63). Date: 2026-11-13.
Inputs: `PRODUCT.md` (AC-01 to AC-33), `API.md`, `PLAN.md` (SL-76, SL-81, SL-84, SL-85), the design system rules (`docs/design-system/README.md` and `tokens.json`, branch SL-58), `frontend/src/index.css` and `frontend/src/styles/`, the Admin screen (`AdminScreen.tsx`) and the "Reading accuracy" and "Glossary" sections of PR #305.
Conflict rule: `PRODUCT.md` wins over this brief, and this brief wins over `PLAN.md`. Where this brief goes further than the plan, the plan's own wording is kept word for word inside the longer text, so tests written to the plan still pass.

This brief was written from the code and the documents. I did not run the app for it.

## 0. Summary

| What | Where | Task |
|---|---|---|
| Allowed addresses with a team or role and receipt preference | Admin > Email intake > Allowed senders, `#/admin/email/allowed` | SL-76 |
| PDFs held for review | Admin > Email intake > Held PDFs, `#/admin/email` (the default tab) | SL-84 |
| Email log and mailbox health | Admin > Email intake > Email log, `#/admin/email/log`; the Mailbox panel sits above all three views | SL-84 |
| Source line ("Received by email" or "Uploaded in the app") | Report page (drafts and read reports) and the top of the Continue flow | SL-81 |
| "By email" marker | Reports list rows, phone cards and the "Not read yet" group | SL-81 |
| Read states: "Needs a report type", "Waiting for the daily limit", "Being read", "Not read yet" | Report page of a draft that is not read yet | SL-81 (banners), SL-85 (Continue) |
| Continue an unread draft | Report page "Continue" button, then the New report flow at the right step | SL-85 |

No new design tokens. One new CSS file, `frontend/src/styles/NN-email-intake.css` (the next free number at build time), imported last from `App.css`.

## 1. Where it lives

### 1.1 Admin navigation

- One new item in the Admin side menu (`admin-nav`, `admin-nav-item`): **Email intake**. Place it after "Field aliases" and before "Appearance" (Appearance is a personal setting and stays last). With PR #305 merged the order is: Data export, Reading accuracy, Glossary, Field aliases, Email intake, Appearance.
- When files are held, the item shows a count: `Email intake` followed by a small count badge (`ei-count`, see 3.3), for example "Email intake 2". The badge has `aria-hidden="true"` and the button gets an `sr-only` text " (2 files to check)". No badge when the count is 0 or the held list could not be loaded.
- Admin is reached from the Admin tab on wide screens, from the top bar More menu when the tabs do not fit (SL-56), and from More > Admin on a phone. Nothing new is added to the top bar or the bottom tab bar.

### 1.2 Inside Email intake

Below the Mailbox panel, three links switch the view. The current link is underlined and has `aria-current="page"`.

| Label | Route | Shows |
|---|---|---|
| Held PDFs (first, default) | `#/admin/email` (`#/admin/email/held` also opens it) | 5 |
| Allowed senders | `#/admin/email/allowed` | 4. A badge on Held PDFs appears when files are waiting |
| Email log | `#/admin/email/log` | 6 |

- These are links between pages (they change the address, the Back button works, each can be bookmarked), not tabs. Do not use `role="tab"`.
- `AdminScreen` today matches the section by exact name (`SECTIONS.find(s => s === section)`). It must treat `email`, `email/held`, `email/allowed` and `email/log` as the Email intake section. An unknown `email/...` route shows Held PDFs.
- The page title is **Email intake**. Each view has its own heading: **Allowed senders**, **PDFs to review**, and **Email log**.

### 1.3 Mailbox (all three views)

The Mailbox panel uses `GET /email-intake/status`. It groups the intake address, PDF limits, **Copy address** and **Check for new mail** above three independent status summaries.

- **Automatic polling** shows Working, No recent check, Failed, No checks yet, or Off. **Edit schedule** opens the on/off switch and the 1–60 minute interval inside the automatic polling card. Pausing keeps the saved interval, and manual checks stay available when the mailbox is configured.
- **Manual check** and **Receipts** show their own results. Each summary displays the last success and a separate attempt only when their timestamps differ.
- Folder mode shows **Test mailbox**. When the receipt sender uses folder mode, it explains that replies are saved to a folder and marks successful receipts as **Saved**.
- The mailbox shows **Mailbox setup required** when deployment configuration is incomplete and **Email intake is off** when intake is disabled. Receipts indicate whether the configured report URL can be included. A failed status request shows a warning and keeps the management links available.

## 2. User flows

### 2.1 Admin sets up who may send (AC-20, AC-21)

1. Admin > Email intake. Allowed senders is shown.
2. Choose **Add a sender**, enter the address and team or role, set **Send automatic receipts**, and save.
3. Toast "Sender added". The new row is in the list.
4. Use **Edit** to change the label or receipt preference. To remove the address, choose **Remove** and confirm.

Failure paths: a typo or a person's name in the label is caught in the form (4.1); the address is already listed (409, the API's sentence); the network fails (form keeps what was typed, banner says try again).

### 2.2 A sender emails a report; someone checks it (AC-01, AC-03, AC-10, AC-28)

1. The sender emails PDFs to the intake address and gets one reply (not designed here; SL-77 owns the reply text).
2. In the app, the report appears on Reports with the "By email" marker (7). A recognised form is read on its own and lands as "Needs review" like a web upload.
3. The person opens it. The report page shows the source line: "Received by email · Flow core team · 13 Nov 2026, 09:14" and "Sent from lab-team@example.org" (8).
4. They check the fields and finalize, exactly as today. Nothing about approval changes.

Branches:
- **Needs a report type** (outcome 2): the report stays in "Not read yet". Its page says so and offers **Continue** (9.2). Continue opens the Classify step, where they pick the instrument and report type, or make a new form from this report with the existing template suggestion. Then it is read and reviewed as usual (10).
- **Not read on its own** (the reading was unsure, the report is in Hebrew, or reading failed): same as above, with the "Not read yet" text (9.2), Continue lands on the step that needs a person.
- **Waiting for the daily limit**: the page says it will be read after the limit resets. Nothing to do (9.2).
- **Held** (outcome 4): nothing appears on Reports. It is in Admin > Email intake > Held PDFs (2.3).
- **Refused, unknown sender, duplicate**: nothing appears on Reports. One line in the Email log (2.4).

### 2.3 Admin checks a held file (AC-26)

1. Open **Admin → Email intake → Held PDFs** to see what is waiting.
2. Choose **Review PDF** on a file. The in-app preview opens with the filename, verified sender, and hold reason. Page and zoom controls stay available during review.
3. After the page loads, select **Create draft** to open the new draft. Use the browser's Back action to return to the queue.
4. Choose **Close** to return to the same queue item, or **Delete PDF** and **Confirm delete** to remove it.

### 2.4 Admin finds out why an email did nothing (AC-11, AC-12)

1. Admin > Email intake > Email log.
2. Newest first: time, who sent it (the team and the address for allowed senders; "Not on the list" for others), what happened, the files, the reply.
3. "Older" and "Newer" page through 50 at a time. "Refresh" reloads the first page.

## 3. Shared rules for these screens

### 3.1 Reuse

| Need | Use |
|---|---|
| Section layout | `admin-screen`, `admin-nav`, `admin-nav-item`, `admin-title`, `admin-lead` |
| Forms | `admin-form` (label above field), `btn`, `btn primary`, `btn small`, `hint-text` |
| Tables | `trend-table` inside a `trend-table-wrap` with `tabIndex={0} role="region" aria-label="..."` (axe rule from CLAUDE.md); left-aligned text columns as in the Glossary (`ei-table`, 3.3) |
| Messages | `Notice` / `banner banner-info`, `banner banner-warn`, `banner banner-crit` |
| Confirm before delete or remove | The inline `banner banner-crit` with `role="alertdialog"` used by Places, Models and the report page, with `btn small danger solid` "Confirm ..." and `btn small` "Cancel". Not `window.confirm` |
| Loading | `working-panel` with `spinner` and a text |
| Short success messages | the existing toast (`showToast`) |
| Pills | `status-pill` shape (12px, weight 600, pill radius) |
| Hidden text for screen readers | `sr-only` |
| Links that look like text | `link-button` |

### 3.2 Dates and sizes

- Received time on Admin screens and the source line: the browser's locale, day, short month, year, hours and minutes, for example "13 Nov 2026, 09:14": `toLocaleString(undefined, { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' })`. Put it in `<time dateTime={iso}>`. Local time, as everywhere else in the app.
- On the Reports list the date stays in the list's own ISO style ("received 2026-11-13"), to match "uploaded 2026-11-13" next to it.
- Sizes: under 1 MB in KB with no decimals ("179 KB"); from 1 MB with one decimal ("4.2 MB"). Pages: "1 page", "2 pages".

### 3.3 New CSS (file `NN-email-intake.css`, existing variables only)

| Class | What it does |
|---|---|
| `ei-section` | Column of the part, `display: flex; flex-direction: column; gap: var(--space-4); min-width: 0`. No `max-width` (the tables need the room; `admin-card` stays 560px for the forms) |
| `ei-subnav` | Three links with a visible underline on the current view |
| `ei-status` | Mailbox panel with controls first and three status cells that stack when space is limited |
| `ei-state-on` | `status-pill` shape, `background: var(--good-soft); color: var(--good)` (green means healthy, allowed by the design system) |
| `ei-state-off` | `status-pill` shape, `background: var(--surface-2); color: var(--text-muted)` |
| `ei-count` | Badge in the side menu and nothing else: `status-pill` shape, `background: var(--flag-soft); color: var(--text); border: 1px solid var(--flag)` (amber means "needs a second look") |
| `ei-table` | On `trend-table`: text cells left-aligned in `var(--font-ui)`, `white-space: normal`, `vertical-align: top`; number cells keep mono and right alignment (class `num`); email addresses `overflow-wrap: anywhere` |
| `ei-sub` | Second line in a cell: `display: block; color: var(--text-muted); font-size: var(--text-sm)` |
| `ei-addr` | Email address: `font-family: var(--font-mono); overflow-wrap: anywhere` |
| `ei-actions` | Row buttons: `display: flex; flex-wrap: wrap; gap: var(--space-2); justify-content: flex-end` |
| `ei-field-error` | Error under a field: `color: var(--crit); font-size: var(--text-sm)`, text always starts with the problem in words (never colour alone) |
| `source-line` | The source line (8): `font-size: 0.82rem; color: var(--text-muted)`, same as `report-heading-meta`; long text wraps |
| `source-pill` | "By email" marker (7): `status-pill` shape, `background: var(--surface-2); color: var(--text-muted)`, `text-transform: none` |
| `unread-panel` | Report page of an unread draft (9): `display: flex; flex-direction: column; gap: var(--space-3)` |
| Phone rules | See 12 |

- The base input rule (`01-shell-forms-intake.css`) does not include `input[type='email']`. The address field uses `type="email"` (right phone keyboard), so this file adds `input[type='email']` to the same look: font, padding, radius, `--input-border`, `--surface`, `--text`, `width: 100%`, and the focus outline.
- Keep the braces balanced after the merge into `App.css` (CLAUDE.md).

### 3.4 Contrast (existing pairs, checked with the WCAG formula)

| Text on background | Light | Dark | Where |
|---|---|---|---|
| `text-muted` on `surface-2` | 5.6:1 | 5.7:1 | "By email" marker, "Off" pill |
| `text-muted` on `surface` / `bg` | 5.8:1 | 7.6:1 | status line, second lines, source line |
| `text-faint` on `surface` | 5.2:1 | 5.5:1 | table header labels (existing `trend-table th`) |
| `good` on `good-soft` | existing pair | existing pair | "On" pill (already used for "Finalized") |
| `text` on `flag-soft` | 14.8:1 | 11.3:1 | count badge, warning banners |
| `crit` on `surface` | 6.5:1 | 4.9:1 | field errors, "Not sent" in the log |
| `accent-strong` on `accent-soft` | 8.1:1 | 7.5:1 | info banners |
| `accent` on `surface` | 7.0:1 | 6.8:1 | links |

All pass 4.5:1. The light `--input-border` gap (1.9:1, SL-57) applies here as everywhere; do not work around it in this file.

### 3.5 Who may change things

- Today Admin is open to everyone past the shared password (PLAN Open question A). Every control in this brief is shown.
- After SL-42 (editor and read-only roles): a read-only person sees the lists without Add, Change, Remove, Load as draft and Delete, and one `hint-text` under the `h2`: "You can look at this list. Only editors can change it." If the GET routes become editor-only (CCR-E01) and a read-only person opens the section, show `banner banner-info`: "Only editors can see email intake." and nothing else.

## 4. Allowed senders (`#/admin/email/allowed`, SL-76)

### 4.1 Add a sender

- Enter one email address and a team or role. The address is trimmed and stored in lowercase. The form shows field errors for invalid and duplicate addresses.
- **Send automatic receipts** is on by default. Turn it off to accept reports from the address without sending receipts. A sender's unsubscribe preference also suppresses receipts.
- Add and Edit open a centered dialog on desktop and a bottom sheet on narrow screens. On desktop focus starts on the first field. On phones it starts on the dialog heading so the keyboard stays closed until the user selects a field. Cancel and Escape restore focus to the button that opened the dialog.
- While saving, the form disables its controls. If save fails, the fields retain their values. The receipt setting explains what the selected state does.

### 4.2 Manage an address

The table is ordered by email address and shows the address, team or role, receipt setting, date added, and actions. At phone widths, the rows use the same labels in a stacked layout.

- **Edit** opens the team or role and receipt settings. Saved labels apply to new reports. If receipts are turned off, pending receipts are suppressed at the next check.
- **Remove** asks for confirmation. New mail from the address is dropped. Existing reports stay available.
- Legacy whole-domain entries grant no access. Replace any intended domain-wide access with individual allowed addresses.

## 5. PDFs to review (`#/admin/email`, SL-84)

### 5.1 Queue

The queue is ordered oldest first. Each desktop row or mobile card starts with the original filename. Legacy rows use the original attachment number. The verified sender, team or role, received time, hold reason, page count, and size help identify the file. Each item has one action, **Review PDF**.

### 5.2 Review

On wide screens, the centered dialog sizes the preview around a fitted portrait page, with file details, page and zoom controls, and decisions in a side panel. On phones, the viewer fills the screen with controls above the PDF and decision buttons below. Multi-page PDFs support direct page selection and adjacent-page buttons. The decisions stay reachable while scrolling. A page render unlocks draft creation for that file. **Open in browser** opens the protected original. A preview failure offers **Retry preview** and keeps draft creation disabled. Closing the dialog or pressing Escape restores focus to the opener.

### 5.3 Decisions and recovery

- **Create draft** removes the item and opens the new draft with a confirmation toast. Returning to the queue shows the remaining files.
- **Delete PDF** opens an inline confirmation inside the dialog. **Cancel** receives focus first. Confirming removes the PDF and saved filename. The intake log retains the outcome. Canceling returns focus to **Delete PDF**.
- A failed create or delete keeps the preview open and shows the error. If another reviewer handled the file, refresh the queue and explain the result.
- The queue has a loading state, an empty state, and a **Refresh** action on failure.

## 6. Email log (`#/admin/email/log`, SL-84)

### 6.1 Layout

1. **Email log**, with the 90-day retention note and a **Refresh** action.
2. The table, or the empty or loading state.
3. When results span multiple pages, the count and **Newer** and **Older** controls appear below the table. **Newer** is disabled on the first page and **Older** on the last.

### 6.2 The table

`trend-table ei-table` in a `trend-table-wrap` with `tabIndex={0} role="region" aria-label="Email log"`, `<caption className="sr-only">Email log, newest first</caption>`.

| Column header | Cell |
|---|---|
| "Received" | "13 Nov 2026, 09:14" |
| "From" | Allowed sender: the label, then the address in `ei-sub ei-addr`. Others: "Not on the list" in `ei-sub` style (no address exists to show, AC-12). `sender_not_verified`: "Sender could not be confirmed" |
| "What happened" | The outcome words from 6.3, then the API's `reason` in `ei-sub` when there is one |
| "Files" | From the counts (6.4) |
| "Reply" | `none`: "None"; `pending`: "Waiting to send"; `sent`: "Sent"; `failed`: "Not sent" in `--crit` with `ei-sub` "Tried 3 times" |

### 6.3 Outcome words (`emailLog.ts`, with a Vitest test per value)

| `outcome` | Shown |
|---|---|
| `processed` | "Handled" |
| `unknown_sender` | "Dropped: sender not on the list" |
| `sender_not_verified` | "Dropped: sender could not be confirmed" |
| `rate_limited` | "Dropped: too many emails in an hour" (the hourly number is a server setting the screen does not know) |
| `no_pdf` | "No PDF attached" |
| `too_large` | "Email too large to open" |
| `auto_reply_ignored` | "Ignored: automatic reply" |
| `error` | "Could not be handled" (in `--crit`) |
| anything new | The raw value, so a new outcome is never hidden |

### 6.4 Files cell

- Build it from the counts, leaving out the zero parts: "3 PDFs: 1 loaded, 1 held, 1 refused"; "1 PDF: loaded"; "12 PDFs: 10 loaded, 2 skipped (over 10 per email)".
- `file_count` 0: "No PDFs".
- "loaded" covers drafts, drafts that need a report type and released files (API.md). "refused" covers duplicates. The cell does not say which; the reply to the sender did.

### 6.5 States

| State | What is shown |
|---|---|
| Loading (first time) | `working-panel`: "Loading the email log…" |
| Loading another page | The table stays, the paging buttons are disabled, the count line reads "Loading…" |
| Empty | `hint-text`: "No email received yet." When intake is off, add: "Email intake is off, so nothing is received." |
| Error loading | `banner banner-crit`, `role="alert"`: "Could not load the email log. Check your connection and try again." with **Try again** |
| Page past the end (rows were pruned) | Go back to the first page silently |

## 7. "By email" marker in the Reports list (SL-81)

- In `ReportRow`, inside the "Status" cell, after the status pill, when `source_channel === 'email'`: `<span className="status-pill source-pill"><span aria-hidden="true">By email</span><span className="sr-only">Received by email</span></span>`. Web uploads have no marker; that is the normal case.
- The phone card shows the same cell, so the marker comes along.
- In the "Not read yet" group, the date cell says "received 2026-11-13" for email and keeps "uploaded 2026-11-13" for web.
- The label and the address are never in the list (a list can be screen-shared or shown on a wall screen).
- The marker uses grey (`surface-2`), not a status colour: where a report came from is not a problem.

## 8. Source line (report page and the Continue flow, SL-81)

### 8.1 Text

| Source | Line 1 | Line 2 |
|---|---|---|
| Email | "Received by email · Flow core team · 13 Nov 2026, 09:14" | "Sent from lab-team@example.org" |
| Web (`source` is `null`) | "Uploaded in the app · 13 Nov 2026, 09:14" (the report's `created_at`) | none |
| Web, after sign-in exists (AC-31, later) | "Uploaded in the app by Flow core team · 13 Nov 2026, 09:14" | none |

- `<p className="source-line" data-testid="source-line">`. Line 2 is a separate `<span className="ei-addr">` on its own line, so a long address wraps and does not push the date off screen.
- "Received by email" and the label are plain text; the time is a `<time>`.
- The label and address are the ones recorded at intake (AC-30). Do not look them up again in the allow list.

### 8.2 Where

- **Report page** (`ReportDetailScreen`), every status: directly under the heading's meta line ("2026-11-02 · Draft"), inside the heading block passed to the review header, so it sits with the other facts about the report. Not inside the field list, not in the PDF, not in the CSV (AC-29).
- **Report page of an unread draft** (9): at the top of the unread panel.
- **Continue flow** (10): in the info banner at the top.
- AC-28 asks for the sender, label and time on the draft and on the report page. A draft is opened on its report page, so the address is shown there for drafts too. It is not shown in the list (7), the held list (5) or toasts.

## 9. Report page of a draft that is not read yet (SL-81 text, SL-85 Continue)

The unread panel (`unread-panel`) applies to emailed reports with status `draft` or `classified` and no extracted fields. Web uploads retain their existing report page, including the template preview when a template has been selected.

1. Heading (`section-title`): "Not read yet" (the same words as the Reports group).
2. The source line (8).
3. One banner by state (table below).
4. The buttons: **Continue** (`btn primary`) where the table says so; **View original scan** (`btn small`, as now); **Delete report** stays where it is today.

| Condition (from `ReportOut.source` and the report) | Banner | Continue |
|---|---|---|
| `needs_report_type` is true | `Notice tone="warn"`: "**Needs a report type.** The app did not recognise this kind of report, so it has not read it. Choose Continue to pick the instrument and report type. If there is no form for it yet, you can make one from this report." | Shown |
| `read_state` = `waiting_for_limit` | `Notice tone="info"`: "**Waiting for the daily limit.** The app has read as many reports today as it may. This report will be read after the limit resets. Nothing for you to do." | Not shown |
| `read_state` = `queued` | `Notice tone="info"`: "**Being read now.** This usually takes under a minute." with `btn small` **Check again** (reloads the report) | Not shown |
| `read_state` = `needs_person` | `Notice tone="warn"`: "**Not read yet.** The app could not finish reading this report on its own. Choose Continue to check the instrument and report type, then read it." | Shown |

- **Continue** has `aria-describedby` pointing to the banner text, so its purpose is announced.
- The texts do not name the daily number (60): the screen does not get it from the API, and it may change.
- Once the report is read, the page is the normal report page with the source line under the heading.

## 10. Continue an unread draft (SL-85)

### 10.1 Route

**Continue** opens the New report flow for that report. Recommended address: `#/new/<report-id>`, with the New report tab shown as current. A reload must land in the same place (the step is worked out again from `GET /reports/{id}/intake-state`). The frontend may choose another address if it keeps these two properties.

### 10.2 What the flow shows

- At the top, `Notice tone="info"`:
  - Email: "Continuing a report received by email from Flow core team on 13 Nov 2026, 09:14 (lab-team@example.org)."
  - Web: "Continuing a report uploaded on 13 Nov 2026, 09:14."
  - With a `link-button` **Back to the report** (to `#/reports/<id>`; the existing unsaved-changes guard applies).
- The step bar shows "Upload" as done (✓). The file chooser and the drop zone are not shown: the file is already there.
- The working panel shows the generated file name ("emailed-report-1.pdf") if it shows one at all; there is no original name.

### 10.3 Which step

Worked out from `intake-state` in `intakeResume.ts` (Vitest for each row):

| State | Step shown |
|---|---|
| Translation running or queued | Working panel "Translating the report…" (wait for it; do not start another) |
| Translation done, needs review | The existing translation review |
| Classify running or queued | Working panel "Reading the instrument and visit type…" (the existing text; wait) |
| `needs_report_type`, classify unsure, or classify failed | Classify step (the existing confirm-classification screen). For `needs_report_type` add `Notice tone="warn"` above it: "The app did not recognise this kind of report. Choose the instrument and the report type. If there is no form for it yet, choose Make a form from this report." (Use the existing template-suggestion button and its own label; replace "Make a form from this report" in this text with that label.) |
| Classify done, extract running or queued | Working panel "Reading the fields from the document…" (existing text; wait) |
| Extract failed | The existing error step with **Try again** |
| Extract done | Review & finalize, as for a web upload |
| `waiting_for_limit` | `Notice tone="info"` with the "Waiting for the daily limit" text from 9, and only **Back to the report**. (Continue is not offered then, but a bookmarked address can still land here) |

### 10.4 Failure paths

| Case | What is shown |
|---|---|
| The report was finalized or read in the meantime | Go to `#/reports/<id>` and show the toast "This report is already read." |
| The report does not exist (404) | `banner banner-crit`: "This report no longer exists. Someone may have deleted it." with `btn` **Go to Reports** |
| `intake-state` fails to load | `banner banner-crit`: "Could not open this report. Check your connection and try again." with **Try again** and **Back to the report** |
| The person leaves half way | Nothing is lost: the draft stays in "Not read yet" and can be continued again |

## 11. Accessibility

- **Names.** Every field has a visible `<label>`. Row buttons carry `aria-label`s that name the row (4.5, 5.2). The "Actions" header cells are `sr-only`. Tables have a `caption` (`sr-only`) and `scope="col"` headers.
- **Scrolling tables.** Every table wrapper is `tabIndex={0} role="region" aria-label="..."` with the label from this brief (axe).
- **Focus order.** Side menu, mailbox controls, management links, then the current view. Focus moves are listed with each action (4.1, 4.2, 5.3, 5.4). Every control shows the 2px `accent` focus outline.
- **Messages.** Errors: `role="alert"`. Success banners: `role="status"`. Confirm banners: `role="alertdialog"` with an `aria-label`; Escape cancels. Toasts are the existing live region.
- **Never colour alone.** "Not sent", "Could not be handled", the amber count and the "Off" pill all carry words.
- **Keyboard.** Everything works with Tab, Enter and Space; there are no hover-only controls and no drag.
- **Contrast.** 3.4; every text pair is at least 4.5:1 in light and dark.
- **Reduced motion.** Nothing new moves.

## 12. Phone (up to 620px) and tablet (621 to 900px)

- **Navigation.** Bottom tab bar More > Admin > Email intake. The Admin menu is a grid. The three management links share one row, with room for labels to wrap. Each link is at least 44px tall.
- **Inputs at 16px.** The base input rule is 0.88rem (about 14px), which makes a phone browser zoom in. In this file, at `max-width: 620px`, set `font-size: 1rem` on the inputs of these screens (`.ei-section input`, including `type="email"`). Inputs and selects are already 44px tall at this width.
- **Touch targets.** Buttons are 44px tall (existing rule). "Open the draft", "Back to the report" and "Copy address" are at least 44px tall too (`link-button` already is on phones).
- **Tables become cards.** At `max-width: 620px` for Allowed senders, and at `max-width: 900px` for the Email log (five columns are too tight on a tablet): each row is a block with `border-bottom: 1px solid var(--border)` and `padding: var(--space-3) 0`; the header row is hidden (keep it in the markup for screen readers: `sr-only` look, not `display: none`); each cell is on its own line with its column name before it in `text-faint` (`data-label` attribute and `::before`, the same way the Reports cards do it). No sideways scrolling.
- **Row buttons on a card.** Held PDFs uses a full-width **Review PDF** action. In the preview, keep both decision buttons reachable while scrolling.
- **Confirm banners.** Buttons full width, stacked, "Confirm …" first, as on the report page.
- **Long text.** Addresses (up to 254 characters) and labels (up to 60) wrap anywhere; nothing is cut off with "…".
- **Report page.** The source line wraps; line 2 (the address) stays on its own line. The unread panel's **Continue** is full width.

## 13. Privacy rules for these screens

- The sender address appears in exactly four places: the Allowed senders list, its remove confirmation, the Email log (allowed senders only), and the source line on the report page and the Continue banner. Nowhere else: not in the Reports list, the held list, toasts, the page title (`document.title`), the address bar, console output or error messages built by the frontend.
- No subject, body text or original file name appears anywhere: none is stored.
- A team or role label is never a person's name (R-18). The form says so; the API cannot check it.
- Screenshots, tests and demo data use invented `example.org` and `example.com` addresses and invented team names (CLAUDE.md, AC-32). The examples in this brief ("lab-team@example.org", "Flow core team", "Imaging core") are invented.

## 14. Not in this brief (later or other tasks)

- The text of the reply email (SL-77).
- A filter on the Reports list by source or team (deferred in PLAN.md).
- A Home screen tile for "files to check" or "reports waiting for the daily limit" (no task touches Home; see Open questions).
- The uploader of web reports, after sign-in (AC-31).

## 15. Checks for the review after the build

Screenshots at 1400, 768 and 390px, light and dark, of: Allowed senders (empty, with receipts on and off, a 254-character address and a 60-character label, form errors and remove confirmation); Held (empty, 2 rows, preview, draft created, the delete confirmation, and retry); Email log (one row per outcome, two pages); status line on and off; the report page of an emailed report (read and each unread state) and of a web report; a Reports list with an emailed row, on a phone card too; the Continue flow from "Needs a report type". Keyboard-only run through add, change, remove, load and delete. axe on each Admin part.

## Open questions

- Q2 (assumed): no paging on the held list. If it can grow past about 50 files, the API needs paging (an API change).
- Q3 (later, product-manager): should Home show "N files to check" and "N reports waiting to be read"? Not in the brief, not planned.
- Q4 (assumed): "Open PDF" for a held file whose stored file is missing shows the browser's 404 page in the new tab. Acceptable for the demo; a nicer page needs backend work.

## Notes for the lead (outside this feature)

- Seen in the code, not checked in a browser: the app has no rule that makes inputs 16px on phones (the base rule is 0.88rem). This brief adds it for the email intake screens only; the rest of the app may zoom on iPhones when a field is tapped. Worth its own small frontend task.
- `input[type='email']` has no base style in the app today (3.3).
