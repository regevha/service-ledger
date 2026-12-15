# Report photos: API

The [product brief](PRODUCT.md) is the source of the acceptance criteria (`AC-nn`) and rules (`R-n`). The [data model](DATA_MODEL.md) and the [plan](PLAN.md) go with this file. Draft by the architect, 2026-12-13; frozen during a wave like every feature contract.

All endpoints sit behind the same sign-in as the rest of the app (today the shared password in `app/shared_password.py`, R-8). There is no public or signed link, and nothing is served straight from the file share (AC-26).

## Switch

`REPORT_PHOTOS_ENABLED` (setting `report_photos_enabled`, default `true`, AC-27a). When it is `false`:

- every endpoint below answers `404 Not found`, before any other check, without reading the body;
- `GET /config` returns `report_photos_enabled: false`, and the UI hides "Add photos", the strip and the counts;
- stored photos and their rows are left untouched.

## Endpoints

### `GET /reports/{report_id}/photos`
The report's photos in the order they were added (`created_at`, then `id`).

`200` → `ReportPhotoOut[]`. Errors: `404` switch off; `404` report not found.

### `POST /reports/{report_id}/photos`
Adds one photo. The body is the image itself (`Content-Type: image/jpeg`, `image/png` or `image/webp`), not a multipart form: Starlette's `UploadFile` spools a part over 1 MB to a temporary file on disk, and R-1 forbids any temporary copy that might still hold a face the browser missed. The router reads the request stream into memory, stopping at `max_image_upload_bytes + 1`. The caption is set with `PATCH` afterwards, so it never appears in a URL or a request log (AC-30).

The browser has already shrunk the photo, blurred faces and the person's boxes, cropped it and re-encoded it as JPEG (AC-03, AC-11, AC-17, AC-23). The server does not trust that and runs its own pipeline, all in memory, before the first write (AC-14, AC-19, R-1):

1. type from the bytes (`services/documents.detect_media_type`): JPEG, PNG or WebP only; GIF and everything else refused (AC-22);
2. size (`max_image_upload_bytes`, 5 MB) and pixel ceiling (the lower of `report_photos_max_pixels`, 25 MP, and `max_image_pixels_total`) (AC-23); the decode then shrinks to 2000 px before any copy is made;
3. decode with Pillow, apply the EXIF orientation, convert to RGB, drop every other piece of metadata;
4. shrink to at most 2000 px on the long side if the browser did not (backstop for AC-23), before the face check so the detector sees the same scale as in the browser;
5. face check (`services/photo_faces.py`, SL-161): every face found is blurred in the pixel buffer; `server_blurred` is set when at least one was (AC-14);
6. encode JPEG (quality 85, no EXIF, no ICC, no comment, no embedded thumbnail) and a thumbnail of 320 px on the long side (AC-25); the encoded photo is checked again against `max_image_upload_bytes`, and against the report total: the sum of `size_bytes` of the report's photos plus the new photo must not exceed `report_photos_max_total_bytes` (AC-24), still under the row lock taken for the count;
7. write both files under `<report id>/photos/` on the storage root, add the row, commit; on a failed commit the two files are removed.

`201` → `ReportPhotoOut`.

A finalized report is refused (`409`, below): its photos change only after Edit moves it back to in review ([PLAN.md](PLAN.md#changing-photos-after-a-report-is-finalized-decided)). The same refusal applies to `PATCH` and `DELETE` below.

Errors, checked in this order:

| Code | When | Detail |
|---|---|---|
| 404 | switch off | `Not found` |
| 404 | report not found | `Report not found` |
| 409 | the report is finalized (AC-02, R-17), checked under the same row lock | `This report is finalized. Press Edit to reopen it before changing its photos.` |
| 409 | the report already has 10 photos (R-5, AC-24); counted under a row lock on the report so two uploads cannot both pass | `This report already has 10 photos.` |
| 413 | body over `max_image_upload_bytes` | `This photo is too large (over 5 MB).` |
| 415 | not JPEG, PNG or WebP by its bytes | `Only JPEG, PNG and WebP photos can be added.` |
| 422 | cannot be decoded, or over the pixel ceiling | `This photo could not be read.` / the existing `image_size` message |
| 500 | the face check could not run on the server | `The photo could not be checked. Nothing was saved.` Nothing is written (R-1). |
| 413 | the encoded photo is over `max_image_upload_bytes` | `This photo is too large (over 5 MB).` |
| 409 | the encoded photo would take the report's stored photos over `report_photos_max_total_bytes` (AC-24) | `This photo would take the report over 10 MB of photos.` The number is the setting in whole MB. |

### `PATCH /reports/{report_id}/photos/{photo_id}`
Body `{"caption": string | null}`. The caption is trimmed, passed through `services/privacy.scrub_text` (AC-04) and stored; empty means none.

`200` → `ReportPhotoOut`. Errors in order: `404` switch off; `404` report or photo not found (a photo of another report is "not found"); `409` report finalized (same detail as `POST`); `422` caption over 200 characters after trimming.

### `DELETE /reports/{report_id}/photos/{photo_id}`
Deletes the row, commits, then removes the photo and thumbnail files at once (R-6, AC-05). A file that cannot be removed is logged by photo id and left behind, as `services/report_deletion.remove_report_files` does for scans.

`204`. Errors in order: `404` switch off; `404` report or photo not found; `409` report finalized (same detail as `POST`).

### `GET /report-photos/{photo_id}/file`
The stored photo, `image/jpeg`. `?download=true` sends `Content-Disposition: attachment` with the name `<serial>-<report date>-photo-<n>.jpg`, where `n` is the photo's place in the report's order (AC-20); a report with no instrument or no date uses `report-<first 8 of report id>` and the upload date. Otherwise `inline`.

Headers on both photo responses: `Cache-Control: private, max-age=3600` (AC-27), `X-Content-Type-Options: nosniff`.

`200`. Errors: `404` switch off; `404` photo not found; `404` file missing on the share (logged by photo id).

### `GET /report-photos/{photo_id}/thumbnail`
The 320 px thumbnail, same headers and errors.

### Changes to existing endpoints

| Endpoint | Change | AC |
|---|---|---|
| `GET /config` (`AppConfigOut`) | adds `report_photos_enabled: bool` | AC-27a |
| `GET /reports` (also used by the instrument page), `GET /reports/{id}`, `GET /reports/{id}/item` (`ReportListItemOut`, `ReportOut`) | adds `photo_count: int` (0 when none), from one grouped count per page of reports, not one query per row | AC-10 |
| `DELETE /reports/{id}`, `DELETE /instruments/{id}` | no change: the rows go by `ON DELETE CASCADE` and `remove_report_files` already removes the whole `<report id>/` folder, which holds `photos/` | AC-28 |
| `GET /reports/{id}/pdf`, `GET /reports/export`, `GET /analytics/fleet`, `GET /analytics/models`, email receipts, model prompts (the fleet fault patterns vendor summary is planned and gets the same test when built) | no change, and a test asserts that no photo byte, caption or path appears in them | AC-31 |
| `POST /reports/{id}/attachments`, classify, extract | no change: photos never go through them, never create an extraction job and never count toward `daily_job_cap` | AC-06 |

## Shapes

```text
ReportPhotoOut
  id: uuid
  report_id: uuid
  caption: str | null           # at most 200 characters, already scrubbed
  width: int                    # stored photo, after the server pipeline
  height: int
  created_at: datetime
  file_url: str                 # /report-photos/{id}/file
  thumbnail_url: str            # /report-photos/{id}/thumbnail
  server_blurred: bool          # the server found and blurred a face the browser missed
```

No original file name, no uploader, no device data, no sizes of the original (R-7).

## Logging

One structured line per upload and delete: photo id, report id, stored size in bytes and `server_blurred`. Never the caption, the bytes, a file name or a path from the client (AC-30). `request_trace.py` already logs no query string or body.

## Frontend client

`frontend/src/api/reportPhotos.ts`: `listPhotos`, `uploadPhoto(reportId, jpegBytes)`, `setPhotoCaption`, `deletePhoto`, `photoFileUrl`, `photoThumbnailUrl`. Types come from the regenerated `frontend/src/generated/api-schema.ts`.

## Report status (issue #504)
Added 2026-12-14 at the user's word: while a report is finalized nothing changes it, and Edit reopens it first.

### `POST /reports/{report_id}/reopen`
Moves a finalized report back to `in_review` and clears `finalized_at`. A report that is already `in_review` is returned unchanged (a retry is not an error).

`200` → `ReportOut`. Errors in order: `404` `Report not found`; `409` any other status: `Only a finalized report can be reopened.`

### `PATCH /reports/{report_id}/fields` (changed)
Refused on a finalized report, before anything changes: `409` `This report is finalized. Press Edit to reopen it before changing it.` Other errors as today.

`PATCH /reports/{report_id}/template` and classify or extract on a finalized report are refused today and stay so. The photo endpoints refuse a finalized report as above.


### `POST /reports/{report_id}/attachments` (changed, SL-174)
Added 2026-12-14 at the user's word ("Refuse"): adding a document to a finalized report is refused like fields and photos. The check runs before anything is read or stored: `409` `This report is finalized. Press Edit to reopen it before adding documents.` The existing `404` for an unknown report comes first. Other errors as today. The app only uploads documents while a new report is being made, so no screen changes.
