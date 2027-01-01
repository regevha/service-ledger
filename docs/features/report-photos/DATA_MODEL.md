# Report photos: data model

Draft by the architect, 2026-12-13. Built by SL-163 (migration `0031_report_photos`); the `db-engineer` owns it from SL-163 on. Goes with the [API](API.md) and the [product brief](PRODUCT.md).

## New table `report_photos`

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` primary key | `_uuid_pk()` as the other tables |
| `report_id` | `uuid` not null, FK `reports.id` `ON DELETE CASCADE` (no index of its own: see Index) | a photo belongs to exactly one report (non-goal: instrument photos) |
| `file_path` | `varchar` not null | relative to the storage root, `"<report id>/photos/<uuid>.jpg"`, the same rule as `attachments.file_path` (`services/storage_paths.py`); the model joins the root at read time (`ReportPhoto.stored_path` is the column, `ReportPhoto.file_path` the full path, as on `Attachment`) |
| `thumbnail_path` | `varchar` not null | `"<report id>/photos/<uuid>.thumb.jpg"`, same rule (`stored_thumbnail_path` / `thumbnail_path`) |
| `caption` | `varchar(200)` null | already scrubbed by `services/privacy.scrub_text` (AC-04) |
| `width` | `integer` not null | stored photo, after the server pipeline |
| `height` | `integer` not null | |
| `size_bytes` | `integer` not null | stored photo; for logs and the limit, never shown |
| `server_blurred` | `boolean` not null default `false` | the server found a face the browser missed (AC-14). Since SL-242 (Jan 1, 2027) the server no longer checks, so new photos store false; the column stays for older photos and could be dropped later with the owner's yes |
| `created_at` | `timestamptz` not null default `now()` | also gives the order on the report (AC-07) |

Index: `ix_report_photos_report_id_created_at` on `(report_id, created_at)`, for the strip and the grouped `photo_count`. Changed in SL-163: no separate single-column index on `report_id`. The composite index starts with `report_id`, so it already serves every lookup by `report_id` alone, including the cascade when a report is deleted; a second index would only cost writes.

What is deliberately **not** stored (R-7, AC-19, AC-20): the original file name, the client's content type, any EXIF or device data, the original size, who added the photo (no personal accounts yet; revisit with per-user sign-in), a hash of the original.

## Changes to `reports`

None in the table. `Report.photos` relationship: `order_by=(ReportPhoto.created_at, ReportPhoto.id)`, `cascade="all, delete-orphan"` and `passive_deletes=True`, as for `Report.source`. Changed in SL-163: the delete cascade is added. Photos that are not loaded are left to the database cascade; photos that are loaded are deleted by the ORM. Without it the ORM would set a loaded photo's `report_id` to NULL, which the NOT NULL column refuses. `photo_count` in the API is computed, not stored.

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

One migration, `0031_report_photos` (SL-163), `down_revision` `0030_job_worker_id`: create the table, its FK and index; downgrade drops the index and the table. The lead adds the ledger row in `docs/PLAN.md` (the ledger had reserved `0031` to `0033` for SL-38, SL-44 and SL-49; those move up). No existing data is changed, so the migration is not destructive. Tests build tables with `create_all`, so nothing here needs a separate test path.
