# Report photos: data model (draft)

Draft by the architect, 2026-12-13. The `db-engineer` owns it from SL-163 on. Goes with the [API](API.md) and the [product brief](PRODUCT.md).

## New table `report_photos`

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` primary key | `_uuid_pk()` as the other tables |
| `report_id` | `uuid` not null, FK `reports.id` `ON DELETE CASCADE`, index | a photo belongs to exactly one report (non-goal: instrument photos) |
| `file_path` | `varchar` not null | relative to the storage root, `"<report id>/photos/<uuid>.jpg"`, the same rule as `attachments.file_path` (`services/storage_paths.py`); the model joins the root at read time |
| `thumbnail_path` | `varchar` not null | `"<report id>/photos/<uuid>.thumb.jpg"` |
| `caption` | `varchar(200)` null | already scrubbed by `services/privacy.scrub_text` (AC-04) |
| `width` | `integer` not null | stored photo, after the server pipeline |
| `height` | `integer` not null | |
| `size_bytes` | `integer` not null | stored photo; for logs and the limit, never shown |
| `server_blurred` | `boolean` not null default `false` | the server found a face the browser missed (AC-14) |
| `created_at` | `timestamptz` not null default `now()` | also gives the order on the report (AC-07) |

Index: `(report_id, created_at)` for the strip and the grouped `photo_count`.

What is deliberately **not** stored (R-7, AC-19, AC-20): the original file name, the client's content type, any EXIF or device data, the original size, who added the photo (no personal accounts yet; revisit with per-user sign-in), a hash of the original.

## Changes to `reports`

None in the table. `Report.photos` relationship: `order_by=(ReportPhoto.created_at, ReportPhoto.id)`, `passive_deletes=True` so the database cascade does the work, as for `Report.source`. `photo_count` in the API is computed, not stored.

## Files on the share

```
<storage root>/                      # ATTACHMENT_STORAGE_DIR, the Azure Files share in production (R-16)
  <report id>/
    <uuid>.pdf                       # the report's scan, as today
    photos/
      <uuid>.jpg                     # stored photo, faces blurred, no metadata
      <uuid>.thumb.jpg               # 320 px thumbnail
```

- Written only after the in-memory pipeline in [API.md](API.md#post-reportsreport_idphotos); never a temporary file (R-1).
- `remove_report_files` already removes the whole `<report id>/` folder after a report or instrument is deleted, so photos go with it (AC-28, R-18). SL-164 adds a test that proves it.
- `deploy/azure/backup.sh` copies the whole share with `az storage file download-batch`, and `restore.sh` uploads it back, so photos are in backups with no script change (AC-29). The deploy README gets one line that a photo removed in the app stays in older backups until those are deleted.

## Migration

One migration, `report_photos` (SL-163): create the table, its FK and index; downgrade drops them. It is not in the migration ledger yet: it takes the next free number when it merges. Today the head on `main` is `0029_report_downtime_fields`, and open PR #480 reserves `0030` to `0033` for SL-16, SL-38, SL-44 and SL-49. The lead adds a ledger row when the task starts, so the number is checked against what has merged by then. No data is changed, so the migration is not destructive.
