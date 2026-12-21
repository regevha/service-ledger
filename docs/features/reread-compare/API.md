# Re-read a report with compare-first review: API

Contract for issue #643. The acceptance criteria are the issue's numbered list, called AC-643-1 to AC-643-8 here and in `docs/PLAN.md`. Frozen during the build waves; changes only through the lead.

**Shape (architect):** no new table or column. A re-read is two ordinary jobs on the report's existing attachment, each started with a flag: a translate job with `reread: true` (only when the attachment has an accepted translation in force) and then an extract job with `preview: true`. The preview reading is kept on its job (`extraction_jobs.params`, see [DATA_MODEL](DATA_MODEL.md)); one new endpoint writes the fields the person chose. Nothing on the report changes until that call.

"In review" below means report status `extracted` or `in_review` (the two statuses Home counts as waiting; assumed).

## `POST /attachments/{attachment_id}/translate` (new optional body field)

`TranslateRequest` gains `reread: bool = false`. Without it nothing changes.

With `reread: true`, errors in this order:

| Status | When | Detail |
|---|---|---|
| 404 | attachment not found | `Attachment not found` (as today) |
| 409 | report finalized | `Cannot translate an attachment on a finalized report.` (as today; AC-643-7) |
| 409 | report not in review | `A re-read works only on a report in review.` |
| 409 | an unfinished translate **or extract** job on this attachment | translate in flight: `A translation of this document is already in progress.` (as today); extract in flight: `This document is already being read. Wait for it to finish.` |
| 429 | job limits (`enforce_job_limits`, unchanged) | as today |

202 with `ExtractionJobOut`; the job's `params` hold `reread: true`.

**Worker, re-read mode:** the new translation is stored as today (`pending_review`, or `accepted` when the review setting is off), but the earlier translations are **not** superseded when it is stored. A result that is not Hebrew (`not_needed`) is stored with status `superseded` (history only), so the translation in force stays current. Storing a re-read translation supersedes any earlier re-read translation still waiting for review (`pending_review`); the accepted one in force is never touched (lead's call on the review of PR #654; not yet seen by the owner).

## Translation rules that keep the current translation in force (AC-643-4)

- `services/translation.accepted_text()` returns the text of the **newest non-superseded translation whose status is `accepted`** (today: the current translation, only if it is accepted). Outside a re-read this gives the same answer as today, because a normal translate job supersedes the earlier ones when it is stored.
- `POST /translations/{id}/accept`: unchanged contract. New rule: accepting supersedes every other non-superseded translation of the same attachment (a no-op outside a re-read).
- `POST /translations/{id}/discard`: unchanged contract. New rule: when another non-superseded translation of the same attachment is `accepted` (only possible during a re-read), the discarded one gets status `superseded` instead of `discarded`, and the earlier one stays in force. The response shows the status it got.
- `current_translation()` and `translation_gate()` are unchanged: while the re-read translation waits for review it is the current one, so `GET /attachments/{id}/translation` shows it and extract (preview included) is refused until it is accepted or discarded, as today.

## `POST /attachments/{attachment_id}/extract` (new optional body)

New body `ExtractRequest { preview: bool = false }`, optional (no body = today's behaviour, unchanged).

With `preview: true`, errors in this order:

| Status | When | Detail |
|---|---|---|
| 404 | attachment not found | as today |
| 409 | no resolved instrument or template | as today |
| 409 | report finalized | `Cannot extract an attachment on a finalized report.` (as today; AC-643-7) |
| 409 | report not in review | `A re-read works only on a report in review.` |
| 409 | translation gate | as today |
| 409 | an unfinished extract or translate job on this attachment | `This document is already being read. Wait for it to finish.` (a preview never returns the running job, unlike a normal extract; AC-643-7, AC-643-8) A normal (non-preview) extract also answers 409 with the same message while a preview job is running (lead's call on the review of PR #654). |
| 429 | job limits (unchanged) | as today |

202 with `ExtractionJobOut`; `params` hold `preview: true` and `template_id` (the report's template id when the job was queued).

**Worker, preview mode (AC-643-2):** the same reading and the same re-checks (report finalized meanwhile: job fails; template changed meanwhile: job fails), but nothing is written to the report: not `extracted_fields`, `original_fields`, `field_boxes`, `report_date` nor `status`. The job stores `field_confidences` (existing column) and `params.preview_result = {"fields": {...}, "report_date": "YYYY-MM-DD" | null, "field_boxes": {...} | null}`. The serial-typo correction applies to the preview fields as in a normal reading.

## `GET /extraction-jobs/{job_id}` (new response field)

`ExtractionJobOut` gains `preview: ExtractPreviewOut | null`, null on every job that is not a preview extract job or has no result yet:

```
ExtractPreviewOut {
  fields: object          # field name -> value read
  report_date: date | null
  applied_at: datetime | null
}
```

Confidences stay in `field_confidences` (the service date under `report_date`, as today).

## `POST /extraction-jobs/{job_id}/apply` (new)

Writes the chosen fields of a preview reading into the report (AC-643-5, AC-643-7).

Body: `ApplyPreviewRequest { fields: list[str] }`: field names to take from the preview; `report_date` stands for the service date. At least one name, no duplicates.

Errors in this order:

| Status | When | Detail |
|---|---|---|
| 404 | job not found | `Job not found` |
| 409 | not a succeeded preview extract job | `This is not a finished re-read.` |
| 409 | already applied | `This re-read was already applied.` |
| 409 | report finalized | `This report is finalized. Press Edit to reopen it before changing it.` (the existing wording) |
| 409 | report not in review | `A re-read works only on a report in review.` |
| 409 | report's template changed since the re-read (`report.template_id != params.template_id`) | `The report's template changed since this re-read. Start the re-read again.` |
| 422 | `report_date` chosen on a repair report and it would fall before the stored fault date (the same rule as `PATCH /reports/{id}/fields`, `downtime.order_problem`); nothing is written | the downtime rule's message |
| 422 | empty list, a duplicate, or a name that is not in the preview's fields (and is not `report_date` with a preview date) | Pydantic or `InvalidError` detail naming the field |

200 with `ReportOut` (built like the other report endpoints). Effect, under a row lock on the report:
- each chosen field's value is copied into `extracted_fields`; `report_date` is set when chosen;
- for chosen fields, their boxes in `field_boxes` are replaced by the preview's when it has some (others kept; assumed);
- `original_fields`, `status`, `finalized_at` and the translation are not touched; the report stays in review, and finalizing again records a new `finalized_at` (existing behaviour);
- `params.applied_at` is set on the job.

Cancel needs no endpoint (AC-643-6): the screen cancels a running job (`POST /extraction-jobs/{id}/cancel`, as today), discards a re-read translation still waiting for review (rule above), and never calls apply.

## Accuracy

`services/read_accuracy._latest_reads` ignores preview jobs (`params.preview` true), so the Accuracy screen and Home tile still compare against the reading that became `original_fields`. A value taken from a re-read counts like any other edit.

## Privacy and security

Nothing new leaves the app: a re-read uses the same translation and extraction calls on the same stored scan, through the worker, in stub mode by default. Each re-read costs one translation (only when a translation is in force) and one extraction, counted against the daily job cap (60). No new log line holds field values.
