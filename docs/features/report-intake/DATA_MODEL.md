# Report intake data model

This page explains what the current intake implementation stores and what it reconstructs.
See [Product](PRODUCT.md), [Design](DESIGN.md), and [API](API.md) for the workflow,
interaction, and endpoint contracts respectively.

## Report and source

A `Report` starts as a draft and can progress through classification, extraction,
review, and finalization. It refers to an instrument and report template. The selected
`template_snapshot` captures the definition used for this report, so its applied schema
is not simply a live lookup of a later template edit. Report columns also hold dates,
report-wide values, timestamps, and, for repair reports, optional downtime inputs.
Downtime is computed from those inputs rather than stored as a separate value.

An `Attachment` belongs to a report and points to the stored original bytes. Its row
records the media type, page count, cleaned original filename, content hash, and any
normalized work-order number. The hash supports exact-duplicate checks; a work-order
match can surface a possible duplicate even when bytes differ. Older rows may lack
these values. Web uploads have no email source; reports created from email can have a
related source record.

Inspecting and composing selected pages does not itself persist a report. Composition
returns a new PDF, which can subsequently be uploaded as an attachment. Its selected
page order becomes the order of that new document; it is not a database relationship
back to every input page. The source upload's original bytes remain distinct from
translation text and rendered views.

## Reading and review

The active editable values live in `extracted_fields`. A successful extraction replaces
that map and also copies its first result into `original_fields`; later field corrections
change the editable map, preserving the first reading for comparison. A subsequent
extraction establishes a new first reading. Some report-wide values, including service
date, are separate columns rather than entries in the extracted map.

`review_state` is nullable JSON on the report. For a completed extraction it carries
its job ID, field confidences, checked field names, and a placeholder-values flag.
Review saves additionally persist a section and a monotonically incremented revision.
Missing revision and section are interpreted as zero by the API schema/client. The job
ID identifies the active reading even when job retention removes older job rows; it is
not a foreign-key relationship. Existing reports may have no review state.

Each checked field represents an explicit review decision, not proof that a model value
is correct. The API filters submitted checks to names in the applied template plus the
service date. When a field changes in a patch that does not submit a check list, its
previous check is removed. The revision and extraction ID enable optimistic concurrency
for clients that send them; unversioned updates remain supported.

A successful new extraction resets checked fields and starts a new review state.
Changing the selected template clears extracted fields and review state because the old
values were read against a different schema. Template changes also clear repair-only
downtime inputs when the new template is not a repair. Reclassification can likewise
invalidate prior review state when the resolved template changes. These are review resets,
not a promise to erase every historical job or translation.

## Locations and evidence

`field_boxes` may hold approximate model positions, bound to a specific attachment ID.
They are separate from `original_fields` and are not reviewer corrections. At request
time the server can locate first-read values in a PDF text layer, use stored model boxes
when appropriate, and construct evidence excerpts. A correction therefore need not move
the original source location. An excerpt provides surrounding context and should not be
interpreted as an exact highlight. For accepted translations, the server constructs
source evidence rather than pretending the English words occupy positions on the page.
Locations and excerpts are response data, not a separate persisted review history.

## Jobs and translations

An `ExtractionJob` belongs to an attachment and records kind, status, result metadata,
error, timestamps, options, and worker heartbeat. Jobs are asynchronous and can fail,
wait for prompt approval, or be cancelled. A worker checks for conflicting finalization
or template changes before applying results. Job history is operational data and may be
subject to retention; the report retains the active review information needed to reopen.

A `Translation` belongs to an attachment and keeps model text, accepted text, status,
ignored and included pages, identifier checks, notes, and timestamps. A new translation
supersedes earlier ones rather than replacing the attachment. The current translation
is the newest non-superseded record. Accepted text is used by subsequent reading;
discarding returns processing to the original. The administrative review setting
controls whether a new translation waits for review or is accepted automatically.

## Browser state, migration, and limits

The review form's unsaved edits are in browser memory until a save succeeds. The current
review-section cursor is also kept in session storage per report and extraction; the
server's saved section provides a fallback. Cursor movement alone does not require a
server write. Batch completion uses session storage for its queue, while scan display
preferences use browser storage. These browser values are not a durable substitute for
the report record and may disappear with the session or browser data.

Migration `0030_report_review_state` adds the nullable JSONB column after
`0029_report_downtime_fields`; it does not backfill earlier reports. Its downgrade drops
that column and therefore loses persisted review progress. The earlier
`0011_report_field_boxes` migration adds nullable source boxes. Deployments should run
the normal migration chain and handle absent legacy state; migration does not recreate
old checks or positions. Field edits overwrite current values in place: this model does
not provide a complete audit trail of every correction.
