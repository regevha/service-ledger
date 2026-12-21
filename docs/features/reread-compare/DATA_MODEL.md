# Re-read a report with compare-first review: data model

Draft for issue #643 (see [API](API.md)). **No migration, no new table or column.**

## `extraction_jobs.params` (JSONB, existing)

New keys, written only on re-read jobs:

| Key | Job kind | Written by | Meaning |
|---|---|---|---|
| `reread` | translate | router | `true`: store the translation without superseding the one in force |
| `preview` | extract | router | `true`: read without writing to the report |
| `template_id` | extract | router | the report's template id when queued; apply refuses if it changed |
| `preview_result` | extract | worker | `{"fields": {...}, "report_date": "YYYY-MM-DD" \| null, "field_boxes": {...} \| null}` |
| `applied_at` | extract | apply endpoint | ISO time the chosen fields were written; a second apply is refused |

Why `params` and not a new column: the worker already writes its own metadata there (`prompt_hash`, `model`, `model_called`), a preview is transient, and it is pruned with its job (`prune_finished_jobs`). A preview pruned before it was applied answers 404 on apply; the person starts again.

`field_confidences` (existing column) holds the preview's confidences.

## `translations.status` (existing enum, no new value)

During a re-read two translations of one attachment can be non-superseded at once: the accepted one in force and the new one waiting for review. Accept supersedes the other; discard marks the new one `superseded` while an accepted one is live. Outside a re-read nothing changes.

## Report rows

A preview never writes to `reports`. Apply writes only `extracted_fields` (chosen keys), `report_date` (if chosen) and `field_boxes` (chosen keys).
