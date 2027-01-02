# Report photos: product brief

Status: questions answered 2026-12-13 and specified by the architect the same day ([plan](PLAN.md), [API](API.md), [data model](DATA_MODEL.md)). No open product questions: Q5 was settled again after the architect's check (R-17). Being built since 2026-12-13 (SL-161 to SL-171 in `docs/PLAN.md`).
Owner: product-manager. Date: 2026-12-13.

## Problem and users

The idea came up on a call with the user on 2026-12-13: "you gave a nice idea to attach pictures to the report", and "I would like to think how we can do it with a web app". There is "no mobile app, no plans for mobile app at the moment", so this is the existing web app, used in a phone's browser. The user asked for this brief ("Yes, please") and then said "We need to deal with the privacy concerns regarding this feature", "I'm sure that faces should not be stored", and, asked whether to blur faces or refuse the photo, "Blur, it sounds good." The suggestions made on the call (a file input that opens the phone's camera, cloud storage, shrinking before upload, thumbnails on the report page) are a starting point here, not decisions.

Today a report holds only its document: the service form as a PDF, an HTML file or an image, which is read by the model (`attachments`, `services/attachment_storage.py`). A photo of the instrument itself has nowhere to go. If someone uploads one through New report, the app treats it as a service form, sends it to be read and spends one of the 60 daily jobs on it.

What people want to keep with a report is a picture of the fault or the fix: a leaking tube, a burnt board, an error screen, the part that was taken out, a cracked flow cell. It helps the next person who sees the same fault, and it backs up the report when talking to the vendor.

Users:
- **Lab manager** (core facility manager): adds photos while the engineer is there or right after, usually on a phone, and looks at them later on the instrument's history.
- **Approver**: sees the photos while reviewing the report.
- **Anyone reading reports**: reports are shared between institutes, so photos are seen by people at other institutions too (R-14).

## Goals

- From a phone browser, a person can take a photo with the camera or pick one from the phone, and add it to a report in a few taps.
- Photos show as small thumbnails on the report page and open full size.
- No photo shows a person's face, and nothing in a photo or its file leaks where, when or by whom it was taken beyond what the report already says.
- Photos never go to the model, never use a daily job, never change a report's fields or status.

## Non-goals (not in the first version)

- A native mobile app (the user: "no plans for mobile app at the moment").
- Photos arriving by email. Email intake stays PDF only (email intake brief, R-2). Later, if asked.
- Reading photos with the model, searching them, or using them for duplicate detection.
- Video, audio, or files other than photos.
- Drawing on photos (arrows, circles). Only blurring (US-4) and cropping.
- Photos in the report PDF, the CSV export, or the fleet fault patterns vendor summary (R-9).
- Photos attached to an instrument rather than a report.

## User stories and acceptance criteria

### US-1 Add photos to a report from a phone (must)
As a lab manager, I add photos to a report from my phone's browser.

- AC-01 (must): The report page has "Add photos". On a phone it offers the camera and the photo library (a file input that accepts images; the phone shows both choices). On a computer it opens the file picker. Several photos can be chosen at once.
- AC-02 (must): Photos can be added and removed while a report is a draft or in review. Once the report is finalized its photos are locked like its fields: the strip is read-only, "Add photos" is hidden, and the server refuses any photo change (AC-02a, R-17). Adding or removing a photo never changes the report's status, fields or finalized date.
- AC-02a (must): To change a finalized report's photos, someone presses Edit on the report page. Edit moves the report out of finalized, back to in review (issue #504, SL-172 and SL-173), so its fields and photos unlock; the report must then be finalized again. While a report is finalized, the server refuses any change to its fields or photos, not only the screen. Today anyone signed in can press Edit; limiting it to an admin or editor comes with per-user sign-in (R-17).
- AC-03 (must): Before anything is uploaded, each photo goes through the face step (US-3) and a preview, where the person can crop, blur more areas (US-4) or drop the photo. Only what the person saves in the preview is uploaded.
- AC-04 (must): Each photo can have an optional caption of up to 200 characters. The caption is passed through the privacy scrub (`services/privacy.py`) before it is stored, as stored values are today.
- AC-05 (must): A photo can be removed from the report page while the report is not finalized (AC-02, AC-02a). Removal deletes the stored file and its thumbnail at once (R-6).
- AC-06 (must): Photos are not report documents. They never start a reading job, never count toward the daily cap of 60 jobs, never appear in the document viewer, field locations or duplicate checks.

### US-2 See photos on the report (must)
- AC-07 (must): The report page shows a "Photos" strip of thumbnails with their captions, in the order they were added. A tap opens the photo full size, with next and previous.
- AC-08 (must): A report with no photos shows only the "Add photos" button, not an empty section.
- AC-09 (must): The review screen shows the same strip, read-only next to the fields, so the approver sees the photos while checking the report.
- AC-10 (must): The report history table on the instrument page shows a small photo count on reports that have photos.

### US-3 No faces are stored (must, decided)
The user: "I'm sure that faces should not be stored." The rule is that no stored file, thumbnail, temporary copy or backup holds a recognisable face (R-1), and faces are blurred automatically rather than the photo being refused (R-12). Faces are blurred in the browser, before the photo reaches the server (R-15). This holds on every device: a phone, a tablet or a desktop computer.

- AC-11 (must): Every photo goes through face detection in the browser, on the phone or computer, before it is uploaded. Detected faces are blurred there so they cannot be recognised, and only the blurred photo is sent. Nothing with an unblurred face is ever sent to the server or written to disk or storage, including temporary files and originals (R-1, R-15).
- AC-11b (must): The same face step runs whether the photo comes from a phone's camera, a phone's library or a file picked on a desktop computer. A desktop upload is never sent unblurred.
- AC-11a (must): On any device, if face detection cannot run in the browser (an old browser, the model fails to load, an error), the photo is not uploaded. The person sees one line saying photos can't be added from this browser and to try a current one; nothing is sent (R-15).
- AC-12 (must): Detection errs on the side of blurring: a likely face is blurred even when the detector is unsure, and the blur covers the whole head area with a margin. A wrongly blurred patch on the instrument is an acceptable cost.
- AC-13 (must): The preview (AC-03) shows the photo as it will be stored, with blurred areas marked, so the person can see what was hidden and add a blur where a face was missed (US-4).
- AC-14 (dropped on Jan 1, 2027: the owner asked to drop the server face check, SL-242; the browser's blur, AC-11 and AC-11a, stays): The server checks every uploaded photo again before writing it, as a backstop for a face the browser missed. If it finds a face that is not blurred, it blurs it in memory before the first write and records that it did ("blurred on the server") (R-1, R-15).
- AC-15 (must; since SL-242 checked through the browser's blur only, in the browser tests): A tester uploads invented test photos with frontal faces, side faces, small faces in the background and a face on a screen, and finds every face blurred in the stored file and the thumbnail. The test photos are generated or stock images with a licence for this use, never photos of real staff (R-11).
- AC-16 (must): The brief says plainly that no detector catches every face (a face half hidden, very small, or in poor light). The preview, the manual blur and removal (AC-05) are how a person makes up for a miss.

### US-4 Hide labels and other details (must)
- AC-17 (must): In the preview, the person can draw a box over any area to blur it, and crop the photo. The blur is applied before upload, and the server never receives the unblurred area.
- AC-18 (must): Before the first photo of a session is uploaded, the app shows one short reminder: "Photos are seen by everyone who uses ServiceLedger, at every institution. Blur any sample or patient labels, names, badges and screens with personal data before you save." It never blocks the upload. There is no automatic text blurring (R-13).

### US-5 Metadata and file names (must)
- AC-19 (must): Stored photos keep no metadata: no location (GPS), no camera or phone model, no time taken, no owner or software tags, no embedded thumbnail. The photo is re-encoded in the browser and again on the server, which keeps only the pixels and the orientation already applied.
- AC-20 (must): The phone's file name is not stored. A downloaded photo is named from the instrument's serial number, the report date and a number ("SN1234-2026-12-13-photo-2.jpg").
- AC-21 (must): A tester uploads an invented photo with GPS, camera model and date tags and finds none of them in the stored file, its thumbnail or a download.

### US-6 Limits (must)
- AC-22 (must): JPEG, PNG and WebP are taken. iPhone photos are taken as the browser hands them over (Safari converts HEIC to JPEG on upload). Anything else is refused, judged from the file's bytes, not its name, as attachments are today (`services/attachment_types.py`).
- AC-23 (must): Each photo is shrunk in the browser to at most 2000 px on its long side and saved as JPEG, using the same code as New report (`frontend/src/imageUpload.ts`). The server refuses a photo over 5 MB after shrinking (the current `max_image_upload_bytes`) or over the photo pixel ceiling (`report_photos_max_pixels`, 25 MP, lower than the scan ceiling `max_image_pixels_total`; owner decision 2026-12-15, code review finding 1).
- AC-24 (must): At most 10 photos per report, and at most 10 MB of stored photos per report, counted as the sum of the stored photos' sizes (thumbnails not counted). Whichever limit is reached first applies: a photo that would take the report over the total is refused with a message that says so. The total is a setting in the backend env file (`REPORT_PHOTOS_MAX_TOTAL_BYTES`, default 10 MB) (R-5).
- AC-25 (must): A thumbnail (about 320 px) is made on the server from the stored photo and kept beside it. Report pages load thumbnails; the full photo loads only when opened.

### US-7 Storage and access (must)
- AC-26 (must): Photos are stored where report documents are stored today, under the report's folder on the existing Azure file share (R-16), and served only through the app's own address, behind the same sign-in as everything else (today the one shared password). There is no public link, no direct storage address and no link that works without signing in.
- AC-27 (must): Photo responses tell browsers and proxies not to keep a shared copy (private caching only).
- AC-27a (must): Anyone who can see a report can see its photos (R-14). One setting in the environment file (`REPORT_PHOTOS_ENABLED`, default on) turns photos off for a deployment: then "Add photos" and every photo strip and count are hidden, photo links answer "not found", and stored photos are kept untouched until the setting is turned back on.
- AC-28 (must): Deleting a report or an instrument deletes its photos and thumbnails with it, as it deletes the report's documents today (`services/report_deletion.py`).
- AC-29 (must): `deploy/azure/backup.sh` and `restore.sh` include photos, as they include scans today. A photo removed in the app stays in older backups until they are deleted; the deploy README says so.
- AC-30 (must): Logs never hold a caption, a photo's bytes or its file name; only the photo's id, size and whether a face was blurred on the server.

### US-8 Photos stay inside the app (must)
- AC-31 (must): Photos are never in the vendor summary of fleet fault patterns, the CSV export, the report PDF, any email the app sends, or any prompt to the model (R-9). The vendor summary is planned and does not exist yet; today the fleet analytics (`/analytics/fleet`, `/analytics/models`) are what the test checks, and the vendor summary gets the same test when it is built.
- AC-32 (must): The demo seed adds a few photos to invented reports, made from drawn or generated images with no people and no real labels (R-11).

## Privacy

This feature brings a new kind of data into the app. A form says what the engineer wrote; a photo shows whatever was in front of the camera. In a lab that can be:

- **Faces**: the engineer, staff walking past, a reflection in a screen. Decided: never stored (R-1, US-3).
- **Name badges and handwritten names**: on a lab coat, a door, a logbook beside the instrument.
- **Sample and patient data**: tube and plate labels, barcodes, a screen showing a sample list or a patient ID, a printout on the bench. Some institutes run clinical samples on these instruments.
- **Location and time**: GPS and time tags inside the file; a room number or a sign in the background.
- **The phone owner**: camera model and owner tags inside the file, the phone's file name.

How each is handled:

| What | How | Status |
|---|---|---|
| Faces | Detected and blurred automatically on the phone, before upload; when unsure, blurred; no upload when detection can't run; server checks again; preview and manual blur for misses (US-3) | decided 2026-12-13 ("faces should not be stored"; "Blur, it sounds good"; "it should be blurred before it gets to the server") |
| Labels, badges, screens | Reminder before upload and a manual blur tool (US-4); no automatic text blurring | decided 2026-12-13 (Q2, option 1) |
| File metadata | Removed by re-encoding in the browser and on the server (US-5) | assumed |
| File names | Not stored (AC-20) | assumed |
| Who can see photos | Same as reports today: everyone signed in, at every institution; a setting turns photos off for a deployment | decided 2026-12-13 (Q3, option 1) |
| Storage | The existing Azure file share next to the scans; private, served only through the app behind sign-in; no public links (US-7) | decided 2026-12-13 (Q4, option 1) |
| Captions | Passed through the existing privacy scrub; never logged | assumed |
| Exports and summaries | Never included (R-9) | assumed |
| Keeping and deleting | Same life cycle as the report: kept as long as it, deleted with it; removable only while the report is not finalized; older backups keep them until deleted | decided 2026-12-13 (Q6) |
| Who added a photo | Not recorded, since there are no personal accounts yet; only the time | assumed |
| Public repository | No real photos in the repo, tests, issues or screenshots; test images are generated (R-11) | decided (project rules) |

How this fits the existing rules in `docs/team/project-rules.md`: the rule "no person's name, contact, account or contract detail in any stored field" now covers pixels too, so the face rule, the reminder and the blur tool are its extension to photos. "Reports are shared between institutes" means a photo taken in one institute is seen in all of them; the user accepted that, with a setting to turn photos off (R-14). The one shared password means the app cannot tell who added or viewed a photo, and cannot limit a photo to one institution, until per-user sign-in (Microsoft Entra ID, planned) exists.

### Options for faces (Q1, decided: option 1)

The rule is fixed, and so is the method: blur, never refuse (R-12). The user chose where it runs on 2026-12-13: "it should be blurred before it gets to the server" (R-15).

1. **Blur in the browser before upload, with a server check (chosen).** A small face detection model runs in the phone's browser; faces are blurred before the photo leaves the phone, and the server runs its own detector on what arrives and blurs anything missed before the first write. The unblurred face never reaches the server. Costs: a model of a few MB that the phone downloads once; a second detector on the server (an open-source library, a new dependency for the architect to choose and the user to approve); some build and test effort. No money per photo and no model calls.
2. ~~Blur on the server only.~~ Not chosen. Simpler, works the same on every browser. The unblurred photo reaches the server's memory, but is blurred before anything is written. Cost: only the server detector. Weaker, because the face does travel over the network, though it is never stored.
3. ~~Refuse the photo and ask for a retake.~~ Ruled out by the user on 2026-12-13 ("Blur, it sounds good").

When the detector is unsure, both options blur (AC-12): a low score still counts as a face, and the blur covers the head area with a margin. The suggested threshold is set low on purpose, so a few patches of instrument get blurred by mistake rather than a face being missed; the person can see each blurred area in the preview (AC-13), and a later version can let them undo a wrong blur on an area that is clearly not a person. The preview shows what will be stored in both options.

### Options for labels (Q2, decided: option 1)

1. **Reminder and manual blur only (chosen 2026-12-13).** The person decides what to hide. Text in a photo is often the point of it (an error code, a part number, a serial label), so blurring all text would spoil many photos.
2. **Blur all detected text automatically**, with a way to unblur a box in the preview. Safer by default, more work for every photo, and the unblurred text reaches the browser only.
3. **Look for patterns** (barcodes, patient-ID-like numbers) and blur only those. Hard to get right and easy to trust too much.

## Product rules

| # | Rule | Status |
|---|------|--------|
| R-1 | No stored file, thumbnail, temporary copy or backup holds a recognisable face. Faces are blurred before the first write; when unsure, blur. | decided 2026-12-13 ("I'm sure that faces should not be stored"); where it runs: R-15 |
| R-2 | Photos are separate from report documents: never read by the model, never counted in the 60 daily jobs, never used for duplicate checks. | assumed |
| R-3 | Adding or removing photos never changes the report's status, fields or finalized date. | assumed |
| R-4 | JPEG, PNG, WebP; shrunk to 2000 px long side; at most 5 MB after shrinking. | assumed (same values as New report) |
| R-5 | At most 10 photos per report, and at most 10 MB of stored photos per report (env setting, default 10 MB), whichever comes first. | 10 photos assumed; 10 MB total decided 2026-12-14 |
| R-6 | Removing a photo deletes the file and thumbnail at once; there is no recycle bin. | assumed |
| R-7 | No metadata and no original file name are stored. | assumed |
| R-8 | Photos are served only through the app behind sign-in; no public or direct storage links. | assumed |
| R-9 | Photos never leave the app: not in the vendor summary, CSV, report PDF, emails or model prompts. | assumed |
| R-10 | English UI. | decided |
| R-11 | Test and demo photos are generated or licensed images with no real people or labels; never real photos in the public repo. | decided (privacy rules in `docs/team/project-rules.md`) |
| R-12 | Faces are blurred automatically; a photo is never refused for showing a face. | decided 2026-12-13 ("Blur, it sounds good") |
| R-13 | Labels, badges and screens: a reminder before upload and a manual blur tool; no automatic text blurring. | decided 2026-12-13 (Q2: "Okay, I go with it", answering the suggested option 1) |
| R-14 | Anyone who can see a report can see its photos, at every institution, while the app has one shared password. A setting in the environment file turns photos off for a deployment. Limiting photos to one institution waits for per-user sign-in. | decided 2026-12-13 (Q3: "Okay, fine", answering the suggested option 1); setting name and default on are assumed |
| R-15 | Faces are blurred in the browser before the photo is uploaded, on any device (phone, tablet or desktop computer); the server checks again as a backstop. If detection can't run in the browser, the photo is not uploaded. | decided 2026-12-13 (Q1: "No, it should be blurred before it gets to the server"); the no-upload fallback is assumed |
| R-16 | Photos are stored on the existing Azure file share, under the report's folder next to its scans, and served only through the app. No new storage service. | decided 2026-12-13 (Q4: "Okay, I agree with you", answering the suggested option 1) |
| R-17 | Photos are locked once a report is finalized, like its fields, and the server enforces it. Edit moves a finalized report back to in review, which unlocks both; it must be finalized again. | decided 2026-12-14 ("As long as the report is in finalized state ... there shouldn't be any option to upload images or to update images"; issue #504), replacing "Reuse Edit" of 2026-12-13 |
| R-18 | Photos have the same life cycle as their report: kept as long as the report, deleted with it, with no separate expiry. | decided 2026-12-13 (Q6: "The report and the photos ... related to the report should have the same life cycle") |

## Open questions

None. Q1 to Q6 were answered by the user on 2026-12-13:

- Q1, where faces are blurred: (1), in the browser before upload, with the server check as a backstop (R-15).
- Q2, labels and screens with sample or patient data: (1), a reminder before upload and a manual blur tool (R-13).
- Q3, who sees photos while the app has one shared password: (1), the same people who see the report, with a setting to turn photos off for a deployment (R-14, AC-27a).
- Q4, where photos are stored: (1), the existing Azure file share next to the scans, served through the app (R-16). Blob Storage can be looked at again once photos get large or many.
- Q5, after a report is finalized: photos are locked like the fields, and the server refuses changes; Edit moves the report back to in review (R-17, changed 2026-12-14).
- Q6, how long photos are kept: photos have the same life cycle as their report (R-18).

## Cheap details, assumed (tell me to change any)
R-2 to R-7; the 200-character caption; the 320 px thumbnail; the wording of the reminder; the photo count on the instrument history; the download file name; no uploader recorded.

## Changes

- 2026-12-13: First draft. The user decided on the same day that faces are never stored (R-1, US-3).
- 2026-12-13: User chose blur over refusing the photo ("Blur, it sounds good"): R-12 added, refusal removed from Q1, which now asks only where blurring runs. Unsure detections are blurred (AC-12).
- 2026-12-13: User answered Q2 ("Okay, I go with it", to the suggested option): labels get a reminder before upload and a manual blur tool, with no automatic text blurring. R-13 added; AC-18 and the privacy table updated.
- 2026-12-13: User answered Q3 ("Okay, fine", to the suggested option): photos are seen by everyone who sees the report, with a setting to turn them off per deployment. R-14 and AC-27a added; the privacy table updated.
- 2026-12-13: User answered Q1 ("it should be blurred before it gets to the server"): faces are blurred in the browser before upload, with the server check kept as a backstop. R-15 and AC-11a added (no upload when the browser can't run detection, assumed); AC-11, AC-14 and the privacy table updated.
- 2026-12-13: The user asked on the call what happens when a photo comes from a desktop rather than a phone. AC-11b added and R-15 made explicit: the face step runs in the browser on every device, and a photo is never sent when it can't run.
- 2026-12-13: User answered Q4 ("Okay, I agree with you", to the suggested option): photos are stored on the existing Azure file share next to the scans. R-16 added; AC-26 and the privacy table updated.
- 2026-12-13: User answered Q5 ("admin is allowed to update, and that's good enough"): after a report is finalized, only an admin can add or remove photos. R-17 and AC-02a added (until roles exist, everyone signed in counts as an admin, assumed); AC-02, AC-05 and R-3 updated.
- 2026-12-13: User corrected Q5: an admin can already move a report from finalized back to not finalized, and that is how photos (or the document) get changed after finalizing. AC-02, AC-02a, AC-05 and R-17 rewritten; the interim "everyone counts as an admin" rule is removed. The admin feature was not found on the repo's main branch (commit 5b6c473) by a text search; the architect confirms where it is.
- 2026-12-13: User answered Q6 ("the report and the photos ... should have the same life cycle"): photos are kept as long as their report and deleted with it. R-18 added; the privacy table updated. No open product questions remain. The user said the feature stays a brief for now; nothing is scheduled for building.
- 2026-12-13: Architect's check of every branch: there is no action that moves a finalized report back to not finalized, and no admin role. What exists is Edit on a finalized report: anyone signed in can change it in place, and it stays finalized. The user chose to reuse Edit ("Reuse Edit"): AC-02, AC-02a, AC-05 and R-17 rewritten; no move-back action is built.
- 2026-12-13: User answered the design brief's Cancel question ("Yes" to saving at once): on a finalized report in Edit, photo changes are saved at once and Cancel does not undo them; the page says so (DESIGN.md S-06). Lead assumptions recorded in DESIGN.md: the strip follows the fields' lock, the instrument delete text names photos, the report delete text names photos only with the switch on and photos present.
- 2026-12-14: The user added a cap of 10 MB on the total size of a report's stored photos ("Ten megabytes for the whole report sounds like a starting point"), kept in the backend env file ("I want this cap to be stored in the env file"). AC-24 and R-5 updated. With photos of about 1 MB each, the total may be reached before 10 photos; whichever limit comes first applies (lead assumption).
- 2026-12-14: The user changed Q5: while a report is finalized its photos are locked, with no way to upload or change them ("As long as the report is in finalized state ... there shouldn't be any option to upload images or to update images"), and the server enforces it. Edit now moves a finalized report back to in review, and it must be finalized again (issue #504, opened at the user's word, high priority). AC-02, AC-02a, AC-05 and R-17 rewritten. The user's 2026-12-13 Cancel decision (photo changes in Edit save at once) no longer applies: photos change only on a report that is not finalized. Lead assumption: Cancel after Edit leaves the report in review.
- 2027-01-01: The user asked to drop the server face check ("Lets drop the server face check"). AC-14 is dropped; the browser blur (AC-11) and its refusal when detection can't run (AC-11a) stay, and AC-15 is checked through the browser. OpenCV and NumPy leave the server image (SL-242).
