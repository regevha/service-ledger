# Report intake API

This page describes the implemented upload and review contracts. See [Product](PRODUCT.md)
for the workflow, [Design](DESIGN.md) for interaction decisions, and [Data model](DATA_MODEL.md)
for persisted state. API schemas and the generated OpenAPI document remain the authority for
complete request and response shapes.

## Prepare and upload

- `POST /uploads/inspect` accepts multipart `file` and returns `{ "page_count": n }`.
  It validates a PDF or photo without creating a report or attachment.
- `POST /uploads/compose` accepts multipart `files` and a `selection` JSON string,
  for example `{"pages":[{"source":0,"page":2},{"source":1,"page":1}]}`.
  Source indexes are zero-based. Page numbers are one-based. The response contains
  PDF bytes in the requested order. Selection may contain 1–80 pages from
  up to 30 files. PDF sources must be unlocked and have 1–80 pages. Fillable PDFs
  must be flattened before composition. Annotations and page actions are omitted.
  HTML is uploaded separately. Size and image constraints also apply.
- `POST /reports` creates a draft. `POST /reports/{id}/attachments` then accepts
  multipart `file`, validates its actual bytes, and stores an attachment. Upload errors
  include 413 for size, 415 for unsupported type, and 422 for invalid content.
- An exact file already read under another report returns 409 with `existing_report_id`
  and is not stored. Other possible duplicate matches are warnings in the attachment
  response. `GET /reports/{id}/duplicates` offers further comparison.

## Translation and asynchronous jobs

`POST /attachments/{id}/translate`, `/classify`, and `/extract` enqueue jobs and
return 202. Poll `GET /extraction-jobs/{id}` for status, result, or `error_message`.
A worker must run for progress. Classification and extraction
return an existing unfinished job of the same kind; a concurrent translation request
instead returns 409. Job limits can also reject a request.

The optional translation request can include `include_pages` when retranslating omitted
pages. `GET /attachments/{id}/translation` returns the current translation, while
`/translations` lists its history. Accept with `POST /translations/{id}/accept`,
optionally providing `accepted_text`. Discard with `POST /translations/{id}/discard`
to continue with the original. `GET` and `PUT /admin/translation-review` control
whether new translations require review. A pending translation, translation in progress,
or an untranslated Hebrew text layer can block classification and extraction with 409.
An accepted translation supplies their text. Discarding it permits the original.

Some jobs can wait for prompt approval. `POST /extraction-jobs/{id}/approve` resumes
one in `awaiting_approval`. `POST /extraction-jobs/{id}/cancel` marks an unfinished job failed. Cancellation
of running work cannot interrupt the provider call, but the worker discards its result.
Translation, classification and extraction are refused on finalized reports.
The worker also checks for conflicting finalization before applying results.

## Template, evidence, and review

`PATCH /reports/{id}/template` confirms an instrument and template. A changed template
clears the extracted fields and review state. Extraction requires both selections.
`GET /reports/{id}` returns the report and its applied template snapshot.

### Reading the original

Under `/attachments/{id}`, use `/file`, `/pages`, `/pages/{page}` and
`/pages/{page}/words` to display the source and its available text.
`GET /attachments/{id}/field-locations` separates field positions from evidence.
Rectangles use fractions of page width and height, measured from the top left.

- `fields` contains available positions with source and ambiguity information.
- `excerpts` contains page and crop information by field. A `label` or `value`
  match provides surrounding context. Other origins include `model`, `template`
  and `ocr`. A crop can include several words beyond the value.
- Render `continuation` fragments in order after the first page. For
  `comparison` or `timesheet` excerpts, `pairs` can carry separate `title`
  and `cell` rectangles. Keep the visible gap between nonadjacent regions.
- Accepted translations can return original-language excerpts with empty
  `fields`. The optional Windows OCR path handles at most two requested pages.
  A missing match should leave access to the original.

### Saving a draft

`PATCH /reports/{id}/fields` merges `extracted_fields` into the existing map. Explicit
`null` for that map is rejected. The review client sends `checked_fields`,
`review_section`, `expected_extraction_id`, and `expected_revision` with its changes.
Under a row lock the server rejects a stale extraction or revision with 409, validates
changes, increments the revision, and returns the updated report. Checks are restricted
to known template fields and the service date. Changing a value without supplying checks
removes its old check. Optional version parameters mean older clients can still make
unversioned updates without the same concurrency protection.

For example, a reviewer who has checked only the date on revision 3 can send
the following patch. Use the actual extraction ID and the complete set of
checked field names. Keep the revision returned by the server for the next write.

```json
{
  "report_date": "2026-03-15",
  "checked_fields": ["report_date"],
  "review_section": 0,
  "expected_extraction_id": "00000000-0000-4000-8000-000000000001",
  "expected_revision": 3
}
```

The client serializes writes and debounces changed review data. After a connection error
or conflict it refetches the report, accepting a possibly lost response only when the
stored snapshot and extraction match. Otherwise it shows a failure and supports retry.
Resolve a version conflict by reopening the report and comparing the current state.

`POST /reports/{id}/finalize` accepts an optional review version. If a body is sent,
include `expected_extraction_id` (nullable for legacy reports) and send the latest
`expected_revision`. The server checks the version before finalizing. Only extracted or in-review reports can be
finalized. A retry on an already finalized report is idempotent after version checks.
The review client saves changes first and finalizes with the returned revision. Finalize
changes status. The review UI enforces completion of checks. The endpoint does
not check each field. Ordinary unversioned corrections remain possible after
finalization and overwrite values in place. Template changes and new processing are blocked.
