# ServiceLedger demo script

Use this walkthrough with the sample files below. See [report intake and review](features/report-intake/PRODUCT.md) for the workflow and recovery cases. The older `service-ledger-demo-script.md` is historical.

About 25 minutes for everything. The **10-minute cut** is Parts 1, 2, 3 and 6. Part 2 (the flagged path) is the one to keep whatever else goes.

Everything runs on the deterministic stub reader (no API key, same result every time, works offline). Say so once near the top, so nobody wonders why extraction is instant. Where the live model behaves differently, the part says so.

## Before you start

- **Postgres running** (`pg_ctlcluster 16 main start`, or `service postgresql start`).
- **Backend:** from `backend/`, `uvicorn app.main:app` (port 8000). On start it seeds the fleet and templates. If you have run the app before, run `alembic upgrade head` first.
- **Worker, second terminal:** `python -m app.worker`. Without it, uploads sit at "pending" forever.
- **Frontend:** from `frontend/`, `npm run dev` (port 5173); have `http://localhost:5173` open.
- **Seed data:** `python -m app.seed_demo_reports` (three finalized reports, so the Reports tab is not empty) and `python -m app.seed_trend_demo` (five Aria PM reports for the trend chart).
- **Files to upload** (in `frontend/tests/e2e/fixtures/`): `confident-scan.pdf` and `sample-work-order.pdf`. **Renaming is not enough.** The app refuses a file whose bytes it has already read (409, "This exact file is already on file"), so every copy needs one different byte at the end. From the fixtures folder:
  ```
  cp sample-work-order.pdf sample-work-order-2.pdf   && printf '\n%%2\n' >> sample-work-order-2.pdf
  cp confident-scan.pdf scan_R900002A0093.pdf        && printf '\n%%3\n' >> scan_R900002A0093.pdf
  cp confident-scan.pdf hebrew-visit.pdf             && printf '\n%%4\n' >> hebrew-visit.pdf
  cp confident-scan.pdf othermaker-ZZ1234.pdf        && printf '\n%%5\n' >> othermaker-ZZ1234.pdf
  echo "just notes" > notes.txt
  ```
  The names matter, because the stub reads them: the serial in `scan_R900002A0093.pdf` (Part 3), "hebrew" in `hebrew-visit.pdf` gets the translation fixture, and "othermaker-" in `othermaker-ZZ1234.pdf` is read as another company's instrument that is not in the fleet (Part 7).
- **Reset between runs.** The instruments and templates you add stay in the database, and a second unit of a model changes how later uploads behave.

The seeded fleet has five instruments: FACSAria III, LSRFortessa, FACSDiscover S8, Cytek Aurora and CytoFLEX S.

## Part 1: The fast path (2 min)

A report that just works. Most uploads land here, and it should be boring.

1. On **Home** or **New report**, choose `confident-scan.pdf` or drop it anywhere on the page. On a phone, **Take photo** is also available.
2. Click **Upload**. A confident instrument and report type match takes you straight to review.
3. Compare the service date and other values with the original excerpts above them. Fields without a reliable excerpt share a searchable original when document text is available. Check the actual scan before trusting a value, especially when the demo uses placeholders.
4. Correct a value and wait for **Saved**. Reopen the draft from **Reports** and verify the correction. On a phone, move through sections with **Next** and **Back**. On desktop, scroll through one continuous list.
5. Check flagged fields and choose **Confirm & finish**. Show the completion message before starting another upload.

**Optional recovery demo.** In an isolated demo browser, take the tab offline after loading a draft. Change a field and wait for **Not saved**. Show that the correction is still present. Restore the connection, choose **Retry** and wait for **Saved** before leaving.

**Optional queue demo.** Select two distinct, previously unused PDFs together. When reviewing photos, group pages that belong to the same report before starting. Finalize one report and choose **Review next report** when the next one is ready. Finish the queue and return home or upload more. Refreshing can recover reports already uploaded. Files that never left this device must be selected again. Upload HTML reports individually.

## Part 2: The flagged path, the centerpiece (4 min)

A real ambiguity, handled honestly instead of guessed past.

1. Choose `sample-work-order.pdf` and click **Upload**.
2. Before extraction, rows appear: the model and serial the document shows (each with a badge), the **Instrument** it resolves to, and the **Report type**. The report type has an amber badge.
3. *Say:* "Repair, preventive maintenance and installation look almost the same on this vendor's forms, so the system says it is unsure instead of picking silently."
4. **Confirm & continue**. (The same button lets you override a confident wrong guess.)
5. Compare **Work performed** with the original. For an unsupported or missing value, open the full document. If document text is available, search for the relevant section.
6. Check **Root cause** against the source. Leave it blank if the cause is unknown. Address any remaining flagged fields and choose **Confirm & finish**.

*Say:* "The flags help me decide where to look first. I can still compare a high-confidence value with the original and correct it."

## Part 3: Upload checks and serial matching (3 min)

1. Drop `notes.txt`. The picker explains which formats are supported. Choose a PDF, HTML file or supported image to continue.
2. **Instruments** → **+ New instrument**: name "LSRFortessa Annex", model LSRFortessa, serial `R900002A0093`, manufacturer BD → **Create instrument**. There are now two LSRFortessas.
3. Upload `sample-work-order.pdf` again. The app points to the report already read. Now upload `sample-work-order-2.pdf`, the same form with one byte changed. Show how the reviewer can choose the correct instrument when the model alone matches more than one unit.
4. Start another report and upload `scan_R900002A0093.pdf`. Check that the review header identifies the correct unit by serial number.
5. Finalize it. You will find it under the Annex unit in Part 4.

*Say:* "Serials are compared ignoring case and punctuation. A serial that belongs to a different model is flagged as a conflict, never auto-resolved."

## Part 4: Finding reports (4 min)

1. **Reports** tab. Click column headers to sort (instrument, type, lab manager, report date, status); a second click reverses, a third clears. Open a report and come back: the sort stays.
2. Filters: instrument, report type, status, from/to dates, lab manager. They all narrow together. Pick the Annex instrument to show the report from Part 3.
3. **Search report text**: type a word from a finalized report (for example "valve" or a part name). Results come best match first, with an excerpt, and the matched words are highlighted when you open the report. Say that search covers **finalized reports only**: choosing another status with a search shows a message, not a silent empty list.
4. **Save this filter**: set a combination (or just a search word), click **Save this filter**, give it a name. The picker shows "1 of 5". Clear the filters, pick the saved one, and everything comes back. Mention the limit of five and that a filter whose instrument was deleted is marked as stale.
5. Open a finalized report. It opens read-only. Choose **Edit** and confirm to make changes, then use **Save corrections**. **Download PDF** produces a formatted report. Back on the list, **Export CSV** exports exactly the filtered rows on screen.

## Part 5: Analytics (3 min)

1. **Analytics** tab. The note says only finalized repair and preventive maintenance reports are counted, and a line shows "Based on N finalized reports".
2. Stat tiles: total labor hours, units replaced, reports counted. Below: most replaced parts, labor hours by instrument, labor hours by fault category, pass/fail rate.
3. **Filters on top** apply to the whole page: manufacturer, instrument, report type, from/to dates. Pick a manufacturer: the instrument list narrows to that maker's units and the basis line updates. Enter a "from" date after the "to" date to show the explanation.
4. **Same-model comparison**: for a model with several units, the units side by side. Open an instrument (Reports → **View instrument details**, FACSAria III) for the **Trend** chart: `labor_hours` as a line with a tooltip and **View as table**. The list of chartable fields comes from the data, not a fixed list.

## Part 6: Templates, and comparing them (5 min)

**Templates** tab. A template is the instruction set sent to the model at extraction, and it drives the review screen, the PDF and Analytics.

1. Show the list: one row per report type and model, with a field count.
2. **+ New template**. Use **Start from** to copy the closest existing template; add a field of type **enum** (type a value, press Enter for each choice) and one **object[]** with **+ Add column**. **Create template**, then **Delete** (two steps, with a true Cancel).
3. **Compare templates** (or a row's **Compare** action). Choose *Malfunction / repair · (any model)* and *Malfunction / repair · CytoFLEX S*. The summary says "7 of 10 fields shared". Fields only on one side are marked, and the differing words are highlighted. Tick **Show only the differences**.
   - *Say:* "This is advice for a person. Nothing is merged or renamed. Only templates of the same instrument type can be compared."
4. **Field aliases**: open the screen and show the two seeded groups (for example *Result of the check after the work*: `retest_result`, `verification_result`). Compare a template that uses one name with a template that uses the other: they appear as a dashed **Possible match** with both names and the differences. Say that aliases are used only by the comparison, never by extraction or Analytics, and that a name can be in one group only.
5. Optional: **+ New group**, add two names, **Create group**. It needs at least two names.

## Part 7: Foreign forms and Hebrew documents (4 min)

1. **Another company's form.** Upload `othermaker-ZZ1234.pdf`. The confirm screen says "<maker> <model> (not in your fleet)" and offers a pre-filled add-instrument panel. Check the name and the **Kind of instrument** (it can default to the wrong kind: set it to Flow cytometer), click **Add instrument & classify again**, and the document is classified again and matched by serial.
2. **No template for the model.** If the new instrument's report type has only the generic template, the review screen shows a notice (*Create a <model> template* / *Not now*). The button opens the Templates tab with **Start from** set to the closest template. Save it and you return to the waiting report, which is read again with the new template. *Say:* "It suggests the closest existing template; a person still decides."
3. **Hebrew.** For this demonstration, use a test environment with translation review enabled. Upload `hebrew-visit.pdf`. Compare the original with the editable English translation. Point out:
   - the **ignored pages** (the daily QC printouts, here pages 2 and 3), with **Include page 2** if wanted;
   - the **identifier check**: serials, order numbers and part numbers in the original must appear in the English;
   - **durations** such as 01:25 shown as decimal hours (1.42 h).
   Edit the English and choose **Accept my edits & continue**. The accepted text supplies classification and extraction. **Discard and use the original** follows the original-document path instead. When translation review is disabled, a new translation can be accepted automatically.

   With a genuine Hebrew sample, compare a proposed field with its original-language excerpt. If the source is missing or incomplete, use the full original. The renamed stub fixture demonstrates the decision flow only.

Without a key a Hebrew text layer is refused with a clear message; the stub serves a fixed translation for file names containing "hebrew". With a live key the translation is real.

## Part 8: Instruments (2 min)

1. **Instruments** tab → **+ New instrument**. There is no Status field on create. Choose or add an **instrument type** (**+ Add a type**); the type decides which templates apply.
2. Fill in name, model, serial, manufacturer, an optional **distributor**, and room name.
3. **Edit** it: now Status appears. Set **In maintenance** and save; it updates in place. A duplicate serial shows a real error banner.
4. The new instrument is already in the Reports and Analytics filters without a reload.

## What to say about trust and limits

- **Duplicate handling.** An exact file already read under another report is blocked. A different file with a matching work order can trigger a warning.
- **Live reading.** With `USE_LIVE_CLAUDE=true`, some documents can be classified from their own text. Model output can vary. Compare identifiers and free text with the original before finalizing.
- **Not done yet:** sign-in and roles (anyone with the URL can edit templates and instruments; the work is parked on purpose), a production build and deployment (it runs as a dev server on a local Postgres), object storage for attachments (local disk today), HEIC photos, and cross-type template comparison or an export of the comparison.
- **Historical material.** The standalone HTML demos predate unified intake and review. Use the running app to demonstrate the queue, autosave and source excerpts.
