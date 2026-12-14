# Report photos: plan

The [product brief](PRODUCT.md) defines acceptance (`AC-nn`, `R-n`). The contracts are the [API](API.md) and the [data model](DATA_MODEL.md). The design brief (`DESIGN.md`, `ux-reviewer`) is still to be written, before the UI tasks (SL-168, SL-170) start. The task table is the "Report photos" section of [`docs/PLAN.md`](../../PLAN.md#report-photos); this file holds what that table needs and what does not fit in it.

Status 2026-12-13: specified, not scheduled. The user keeps the feature as a brief for now; nothing is built until the user says so. No product questions are open; the after-finalize question was settled on 2026-12-13 (below).

## What exists today and what is missing

Checked on `main` @ `5b6c473` and, for the move-back action, on every branch of the repository (`git grep` over all remote refs).

| Needed | On `main` today | What this feature does |
|---|---|---|
| A place for files per report | Scans are written to `<storage root>/<report id>/` by `services/attachment_storage.store_attachment`; the root is `ATTACHMENT_STORAGE_DIR`, the Azure Files share in production; paths are stored relative to the root (`services/storage_paths.py`) | Photos go in `<report id>/photos/` on the same share (R-16) |
| Serving files behind sign-in | `GET /attachments/{id}/file` and the page images, behind the shared password middleware (`app/shared_password.py`); page images already send `Cache-Control: private, max-age=3600` | New photo endpoints copy that pattern (AC-26, AC-27) |
| Shrinking in the browser | `frontend/src/imageUpload.ts`: 2000 px long side, JPEG 0.85, EXIF rotation applied with `createImageBitmap(..., {imageOrientation: 'from-image'})` | Reused for photos (AC-23); the canvas re-encode already drops the file's metadata on the browser side (AC-19) |
| Type and size checks | `services/documents.detect_media_type` (from the bytes), `max_image_upload_bytes` 5 MB, `services/image_size.check_image_size` and `max_image_pixels_total` | Reused; GIF, which scans allow, is refused for photos (AC-22) |
| Image library on the server | Pillow 13 is already in `backend/requirements.txt` | Decode, re-encode without metadata, thumbnail |
| Face detection | None, in the browser or on the server | Two new packages and a model file (SL-161, SL-162), for the user to approve |
| Privacy scrub for text | `services/privacy.scrub_text` | Used for captions (AC-04) |
| Deleting a report's files | `services/report_deletion.remove_report_files` removes the whole `<report id>/` folder after the commit, for report and instrument deletion | Photos are removed with no change (AC-28) |
| Backups | `deploy/azure/backup.sh` downloads the whole share; `restore.sh` uploads it back | Photos included with no change; README line only (AC-29) |
| Roles and an admin | None. One shared password; the Admin screen (`AdminScreen.tsx`) is "Visible to everyone". Per-user Entra sign-in with editor and read-only roles and an admin user screen is planned (`docs/PLAN.md` Wave C, SL-37 to SL-55), not built | Not needed: Edit stays open to everyone signed in until per-user sign-in (below) |
| Moving a finalized report back to not finalized | **Not found on any branch.** `POST /reports/{id}/finalize` only goes forward; nothing sets `status` back from `finalized` or clears `finalized_at` | Built as `POST /reports/{id}/reopen` (issue #504, SL-172) |
| Changing a finalized report | Exists, for everyone: a finalized report opens read-only on its page, **Edit** unlocks the form, saving locks it again (`ReportDetailScreen.tsx`, "A finalized report opens read-only; Edit unlocks it, and saving locks it again"). The status stays `finalized`. The server allows `PATCH /reports/{id}/fields` on a finalized report by design (§6) | Changed (issue #504): Edit reopens the report, and the server refuses field and photo changes while it is finalized |

## Changing photos after a report is finalized (decided)

On 2026-12-13 the user first chose to reuse Edit with the report staying finalized. On 2026-12-14 the user changed this (issue #504, high priority): while a report is finalized, nothing may upload or change its photos (R-17, AC-02a):

- the photo strip of a finalized report is read-only, like its fields, and the photo endpoints refuse `POST`, `PATCH` and `DELETE` with `409` ([API.md](API.md));
- Edit on a finalized report asks first, then calls `POST /reports/{id}/reopen`, which sets the status to `in_review` and clears `finalized_at` (SL-172, SL-173 in `docs/PLAN.md`); the strip unlocks because the report is no longer finalized, and it must be finalized again;
- while finalized, `PATCH /reports/{id}/fields` is refused with `409` too (SL-172), so the lock is on the server, not only the screen;
- a reopened report leaves the finalized-only counts (Analytics, search) until it is finalized again;
- limiting Edit to an admin or editor belongs to per-user sign-in (Wave C in `docs/PLAN.md`).

## Conventions

| Name | Value | Where |
|---|---|---|
| `REPORT_PHOTOS_ENABLED` | `true` | `backend/app/config.py` (`report_photos_enabled`), `backend/.env.example`, `deploy/azure/README.md` |
| Photos per report | 10 | constant in `services/report_photos.py` (R-5) |
| `REPORT_PHOTOS_MAX_TOTAL_BYTES` | `10485760` (10 MB) | `backend/app/config.py` (`report_photos_max_total_bytes`), `backend/.env.example`, `deploy/azure/README.md`; sum of the stored photos of one report, thumbnails not counted (AC-24, R-5) |
| Caption | 200 characters, scrubbed | `services/report_photos.py` (AC-04) |
| Stored photo | JPEG quality 85, long side at most 2000 px, at most `max_image_upload_bytes` (5 MB) | reuses `MAX_SIDE` and the existing setting |
| Thumbnail | JPEG, 320 px long side | `services/report_photos.py` (AC-25) |
| Storage | `<storage root>/<report id>/photos/<uuid>.jpg` and `<uuid>.thumb.jpg` | [DATA_MODEL.md](DATA_MODEL.md) |
| Download name | `<serial>-<report date>-photo-<n>.jpg` | AC-20 |
| Face detection threshold | low on purpose (start at 0.3 on both sides); blur box = detected box grown by 40% on every side to cover the head | `photo_faces.py`, `photoFaces.ts` (AC-12) |
| Small faces | the detector runs on the whole photo and again on four overlapping tiles, so faces in the background are not lost at 2000 px | both detectors (AC-15) |
| Blur | the pixels inside each box are replaced, not layered over: a coarse pixelation followed by a strong blur, so nothing can be undone from the stored file | both sides |
| Reminder | once per browser session (`sessionStorage`) | AC-18 |

## Face detection: what SL-161 and SL-162 decide

The brief fixes the rule (R-1, R-12, R-15); the two package tasks pick the tools, measure them on the shared test set and record the result in their hand-off. A new package is its own early task, and the user approves it in the PR.

- **Browser (SL-162).** Candidates: MediaPipe Face Detector (`@mediapipe/tasks-vision`), or the YuNet model from the OpenCV model zoo run with `onnxruntime-web`. The model is served by the app itself from `frontend/public/face-detector/`, and the WebAssembly file as a hashed Vite asset in the app's own `assets/` (lead decision after the SL-162 review: same origin, no 15 MB binary in git, version-locked); never from a CDN (internal-only deployment). The detector loads only when "Add photos" is first used, so other screens do not grow.
- **Server (SL-161).** Candidates: YuNet through `opencv-python-headless` (`cv2.FaceDetectorYN`), or the same ONNX model through `onnxruntime`. The model file is committed under `backend/app/assets/face-detector/` with its licence.
- **Criteria, in order:** every face in the test set found (AC-15: frontal, side, small in the background, on a screen); runs on a mid-range phone in a few seconds per photo; licence that allows use and redistribution (record it); size of the download and of the container image. Using one model on both sides is preferred, so the two checks agree.
- **Test images (R-11).** Generated or licensed images only, with the licence of each recorded in `backend/tests/fixtures/photo_faces/LICENSES.md`; never a photo of real staff, never anything from `docs/live-runs/` or the vendor fixtures. SL-161 sources the set; SL-169 and SL-171 reuse it.
- **Risk.** No detector finds every face (AC-16). The preview with the blurred areas marked, the manual blur and removal are the safety net; the tests prove the misses that are expected are not silent ones on the cases above.

## Privacy and security

Nothing leaves the app: photos are not sent to the model, a mail, the PDF, the CSV or the vendor summary (R-9, AC-31). What comes in is one image per request from a signed-in browser.

- **In:** image bytes only. Checked by type from the bytes, size, pixel ceiling, a full decode, a second face check, and a fresh encode, all in memory before the first write (R-1). The request body is read into memory with a cap, not spooled to a temporary file.
- **Stored:** pixels only. No metadata, no client file name, no uploader. Captions scrubbed.
- **Served:** only through the app behind sign-in; `Cache-Control: private`; `nosniff`; photo ids are random UUIDs.
- **Logged:** photo id, report id, size, `server_blurred`. Never captions, bytes or file names (AC-30).
- **Secrets:** none new.
- **Public repository:** no real photos in code, tests, issues, PRs or screenshots (R-11). Screenshots of the UI use the generated demo photos (SL-167).
- **Not covered until per-user sign-in:** who added or viewed a photo, and limiting photos to one institution (R-14).

## Contract change requests

| Date | From | Change | Status |
|---|---|---|---|
