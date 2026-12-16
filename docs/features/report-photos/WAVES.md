# Report photos: who built what, wave by wave

This is the lead's record of every agent that took part in building report photos, waves 1 to 6. It covers what each one built, the tests it added, who reviewed it, what the fix rounds changed, and where the work ended up. Wave 6 merged on Dec 14. Its last two tasks, SL-175 and SL-176, are deferred until issue #530 (the owner's decision); they are not on the path to demo-ready.

## How the team worked
- **Builders:** each task went to one helper (`backend-dev`, `frontend-dev`, `db-engineer`, `devops`, `tester`, `ux-reviewer`). It worked in its own worktree and branch and committed locally. The lead checked the commit and pushed it.
- **Model:** every helper, builder and reviewer alike, was started with the model setting `opus`, and the lead session runs on the same model family. Model version ids are not written into this repo; the exact version is given to the owner in the lead's thread. From wave 6 on, the lead records each helper's exact model id when it starts.
- **Reviews:** every review was done by a separate `reviewer` helper that the lead started after the build. It never wrote the code it reviewed: it read the diff, ran the checks and gave a verdict (APPROVE or REQUEST CHANGES, with Blocking and Non-blocking items). When it found Blocking items, the same builder fixed them, and the reviewer then checked only those items. That is one fix round.
- **Who writes the tests:** the builder writes and runs the tests for its own task (`docs/team/project-rules.md`, "Tests"). The `tester` role is for shared fixtures and cross-cutting suites. The plan gave it one task, SL-169, the privacy suite that cuts across the whole feature. In waves 1 to 3 the tests were written by each task's builder and checked by its reviewer as part of the review. No independent test audit ran. The test review planned after wave 6 is that audit.
- **Test counts below:** test functions added, counted from each PR's diff (`def test_` in `backend/tests/`, `it(`/`test(` in `frontend/src/*.test.ts`). A parametrized test counts once.
- **No browser here:** the build workspace has no Chromium, so no screen could be looked at in a browser. UI tasks merged as `unverified` until the browser tests (SL-171) and the WSL demo.

## Every agent, by wave
Every row used the model setting `opus`. The exact version is given to the owner in the lead's thread, not here. "Runs" counts separate helper starts. A fix round resumes the same builder, so it is not a new start.

| Wave | Agent (role) | Work | Runs |
| --- | --- | --- | --- |
| all | lead (this session) | plan, prompts, merges, status, small fixes | 1 session |
| 1 | backend-dev | SL-161 server face detector | 3 (2 stopped by incoming messages, relaunched), then 1 fix round |
| 1 | frontend-dev | SL-162 browser face detector | 1 |
| 1 | db-engineer | SL-163 photo table, migration 0031 | 3 (2 stopped, relaunched) |
| 1 | ux-reviewer | design brief (DESIGN.md) | 1, then 1 fix round |
| 1 | reviewer | one review each for SL-161, SL-162, SL-163 and the design brief | 4 |
| 2 | backend-dev | SL-164 photo service | 1, then 1 fix round |
| 2 | devops | SL-165 deploy docs | 1 |
| 2 | backend-dev | SL-172 reopen and lock (server) | 1 |
| 2 | frontend-dev | SL-173 Edit reopens a finalized report | 1 |
| 2 | general helper (role not recorded) | whole-repo licence check | 1 |
| 2 | reviewer | SL-164, SL-172, and one run covering SL-165 and SL-173 | 3 |
| 3 | backend-dev | SL-166 photo endpoints | 1 |
| 3 | db-engineer | SL-167 demo photos | 1 |
| 3 | reviewer | one review each for SL-166 and SL-167 | 2 |
| 4 | frontend-dev | SL-168 add-photo screens | 1, then 1 fix round |
| 4 | tester | SL-169 privacy suite | 1, then 1 fix round |
| 4 | reviewer | one review each for SL-168 and SL-169, plus one check of the fixes | 3 |
| 5 | frontend-dev | SL-170 photo strip and viewer | 1 |
| 5 | reviewer | SL-170 | 1 |
| 6 | e2e-tester | SL-171 browser tests | 1, then 1 fix round |
| 6 | reviewer | SL-171, plus one check of the fixes | 2 |
| 6 | backend-dev | SL-174 server follow-ups | 1 |
| 6 | reviewer | SL-174 | 1 |
| 6 | reviewer-light | the lead's two extra browser tests in #524, plus one check of the fix | 2 |

The `product-manager` and `architect` wrote the feature's PRODUCT, API and DATA_MODEL documents and its task specs in an earlier session, before this build started. They are not counted here.

**Reviewer runs, reconciled:** 13 for waves 1 to 5 (4 + 3 + 2 + 3 + 1), and 5 in wave 6. An earlier summary to the owner said 6 because it counted only waves 3 to 5; waves 1 and 2 add 7. The wave 1 and 2 counts come from the lead's notes. The notes don't say whether a separate check ran after the SL-161 and design fix rounds, so the true count may be one or two higher.

## Wave 1: face detection and the photo table (merged Dec 14)
- **SL-161, `backend-dev`:** server face detector. `backend/app/services/photo_faces.py` runs the YuNet face model (`backend/app/assets/face-detector/`) through `opencv-python-headless` and returns face boxes. It is the server's second check that no face is left unblurred.
  - **Tests:** 21 tests in `backend/tests/test_photo_faces.py`, with five generated or licensed fixture images (`backend/tests/fixtures/photo_faces/`).
  - **Review and fixes:** one fix round, for a threshold test that did not really test the threshold. Like SL-163, the run was stopped twice by incoming messages and relaunched from its partial work.
  - **Result:** PR #497, merged after the owner's yes (new package).
- **SL-162, `frontend-dev`:** browser face detector. `frontend/src/photoFaces.ts` runs the same model in the browser on `onnxruntime-web` (a new package), so faces are found and blurred before the photo leaves the phone.
  - **Tests:** 36 tests in `frontend/src/photoFaces.test.ts`.
  - **Review and fixes:** approved, no fix round.
  - **Result:** PR #498, merged after the owner's yes.
- **SL-163, `db-engineer`:** the `report_photos` table (migration 0031, `backend/app/models/report_photos.py`), linked to reports.
  - **Tests:** 6 tests in `backend/tests/test_migration_report_photos.py` (upgrade, downgrade, upgrade).
  - **Review and fixes:** approved. The lead fixed a pinned migration head in an older migration test.
  - **Result:** PR #499, merged after the owner's yes (migration).
- **Design brief, `ux-reviewer`:** `docs/features/report-photos/DESIGN.md`, with every screen text (S-nn) and state.
  - **Review and fixes:** one fix round, 3 items. Of its open questions, the owner answered one (save at once on Cancel during Edit); the lead assumed the others and recorded them.
  - **Result:** PR #496, merged.
- **Left open:** #494 (compressing the browser model download), #495 (third-party notices file).

## Wave 2: photo service, size cap and finalized lock (merged Dec 14)
- **Spec change (lead):** the owner decided on a 10 MB total per report and a server lock on finalized reports, with Edit reopening them (#504). The lead wrote it into PRODUCT, API and DESIGN, added tasks SL-172 and SL-173, and added `docs/LICENSES.md`.
  - **Result:** PR #506, merged. PR #510 is a docs note that SL-172 ships inside SL-173's PR.
- **SL-164, `backend-dev`:** the photo service (`backend/app/services/report_photos.py`). It checks type and size, strips the photo's metadata and the phone's file name, re-checks for faces on the server, makes a thumbnail, and enforces the 10-photo and 10 MB limits.
  - **Tests:** 41 tests in `backend/tests/test_report_photos_service.py`.
  - **Review and fixes:** one fix round, which added the 10 MB cap. Then approved.
  - **Non-blocking items left:** rollback in a try/finally, an empty photo folder after a failure, a stale note in SL-164.md.
  - **Result:** PR #508, merged.
- **SL-165, `devops`:** deploy docs for the switch, the size limit and backups (`deploy/azure/README.md`).
  - **Tests:** none (docs).
  - **Review and fixes:** reviewed in the wave 2 review run.
  - **Result:** PR #507, merged.
- **SL-172, `backend-dev`:** the server side of the lock. It adds a reopen endpoint and refuses field changes on a finalized report.
  - **Review and fixes:** approved, no fix round.
  - **Result:** PR #509 was closed on purpose; the work shipped in #511 so the server lock and the Edit button landed together.
- **SL-173, `frontend-dev`:** the Edit button on a finalized report, which reopens it to "in review" (`ReportDetailScreen.tsx`, `ReviewScreen.tsx`, `review/ReviewActions.tsx`, `review/ConfirmBanners.tsx`). It also updated four existing browser specs that finalized reports.
  - **Tests:** 9 server tests across `test_report_reopen.py` and three updated test files. The browser specs ran in CI. No component tests (Vitest has no jsdom here, #512).
  - **Review and fixes:** approved, no fix round.
  - **Result:** PR #511, merged as `unverified` (not looked at in a browser).
- **Licence check (helper role not recorded):** a whole-repo licence review the owner asked for.
  - **Findings:** vendor documents in the public repo, a missing notices file in the built app (#495), a non-commercial generator for test faces, LGPL/GPL parts in the image (fine for in-house use), unused Vite logos.
  - **Result:** findings recorded in `docs/LICENSES.md` (#506).
- **Left open:** #512 to #515.

## Wave 3: photo endpoints and demo photos (merged Dec 14)
- **SL-166, `backend-dev`:** the photo endpoints (`backend/app/routers/report_photos.py`).
  - **What it does:** add, list, get, thumbnail, change caption, delete; the `REPORT_PHOTOS_ENABLED` switch (off answers "not found"); the finalized lock (409); `photo_count` on report lists.
  - **Tests:** 39 tests in `backend/tests/test_report_photos_api.py` and the service tests. The lead fixed the `/config` test in `test_error_paths.py`.
  - **Review and fixes:** approved except for scope. Service files were outside the task's file list; spec PR #516 widened it before merging. No fix round.
  - **Result:** PR #518, merged.
- **SL-167, `db-engineer`:** demo photos (`backend/app/seed_demo_photos.py`). Drawn pictures with no people or labels go on three demo reports: two on one, one on each of two others. Captions start "Demo photo (drawn):".
  - **Tests:** 10 tests in `backend/tests/test_seed_demo_photos.py`.
  - **Review and fixes:** no fix round by the builder. The lead fixed it: the new lock refused photos on finalized demo reports, so the seed now opens them briefly and restores them as they were, with two tests for that. The lead also removed a stray `.venv` link from a commit before the push.
  - **Result:** PR #519, merged.
- **Reviews:** 2 reviewer runs, one per task.
- **Left open:** #517 (photo count in one export, a weak test, the PATCH/DELETE lock order, a seed edge case and others).

## Wave 4: add-photo screens and the privacy suite (merged Dec 14)
- **SL-168, `frontend-dev`:** the add-photo screens. The work is the API client `frontend/src/api/reportPhotos.ts`, the `PhotoAddButton` and `PhotoEditor` components, `frontend/src/photoEdit.ts` and `styles/15-report-photos.css`.
  - **What it does:** pick photos, run the face check, mark and blur faces, add your own blur, crop, caption, and save.
  - **Tests:** 54 tests in `frontend/src/photoEdit.test.ts`.
  - **Review and fixes:** one fix round. It kept keyboard focus inside the editor, made the crop handles reachable, fixed which photo is shown after saving, added the missing S-45 text, disabled buttons while saving, and added an "Error" tile. Then approved.
  - **Result:** PR #522, merged as `unverified` (not looked at in a browser).
- **SL-169, `tester`:** the privacy suite (`backend/tests/test_report_photos_privacy.py`). It checks that no metadata, location or phone file name is stored or served, that faces are refused on the server, and that photos stay out of exports, search, the AI and the e-mail receipt.
  - **Tests:** 10 test functions.
  - **Review and fixes:** one fix round, which added the e-mail receipt test. Then approved.
  - **Result:** PR #520, merged.
- **Reviews:** 2 reviewer runs and 1 check of the fixes.
- **Left open:** #521 (two DESIGN wordings, a browser look at the editor, focus after "Drop photo", a summary page that does not exist).

## Wave 5: the photo strip on the report page (merged Dec 14)
- **SL-170, `frontend-dev`:** the "Photos" strip and full-size viewer.
  - **What it does:** next and previous, arrow keys, swipe, the phone Back button, Download, caption edit and remove with a confirm. Read-only on a finalized report; photo counts on report rows and instrument history; delete messages that mention photos; everything hidden when the switch is off.
  - **Files:** `PhotoStrip.tsx`, `PhotoViewer.tsx`, `frontend/src/photoStrip.ts`, `api/config.ts` and the report, instrument and list screens.
  - **Tests:** 23 tests in `frontend/src/photoStrip.test.ts`.
  - **Review and fixes:** approved on code, no fix round. The lead made the switch go through the tested function. Five non-blocking items are added to #521.
  - **Result:** PR #524, merged together with SL-171 (the e2e coverage gate needed the browser tests in the same PR). `unverified`: no look at the running app yet, and the review screen's strip (AC-09) has no browser test.

## Wave 6: browser tests and the review follow-ups (merged Dec 14)
- **SL-171, `e2e-tester`:** the Playwright tests in `frontend/tests/e2e/report-photos.spec.ts`, with invented test images in `photo-fixtures/`.
  - **What it checks:** adding photos with the face step and preview, the strip and viewer, removing, the finalized lock and Edit, the 10-photo cap, the download name, the reminder, the three ways the face step can be missing (no model, too slow, too old a browser), the bytes the editor sends, the switch off, and the real face model on four face images, on desktop and phone.
  - **Review and fixes:** one fix round. The switch-off test could not fail, and the branch had files outside its spec (the spec was widened in #525). Then approved.
  - **The lead's additions:** with SL-170's screens on the page, the e2e line coverage was 87.4% against an 88% gate. The lead added two tests: the viewer's caption edit, its failure lines, Tab, Escape and Back, and the editor's batch steps, close question and refused save. `reviewer-light` found that the Tab check could not fail; after the fix it approved. Coverage is now 89%.
  - **Tests:** 22 browser test cases (17 desktop, 5 phone).
  - **Known miss:** the browser leaves a face in `screen.jpg` (a face on a monitor); the server's face check finds and blurs it. It runs as an expected failure until SL-176. The owner decided it is not a showstopper for demo-ready.
  - **Result:** PR #524 (with SL-170), merged.
- **SL-174, `backend-dev`:** the server follow-ups from the independent review. A finalized report refuses new documents (409, "Press Edit to reopen it"); caption and delete take a row lock on the photo; the temp-file test was rewritten; the metadata test covers XMP, PNG text, ICC and comments.
  - **Tests:** 11 new server test functions, 2 rewritten.
  - **Review:** approved, no fix round.
  - **Result:** PR #529, merged.
- **SL-175 and SL-176:** deferred. SL-175 needs openly licensed real photos from a site the build workspace cannot reach (issue #530); SL-176 waits on its measurements. Until #530, the browser's tiling against the full-size photo and a real-photo test set stay untested.
- **Left open:** #517, #521, #526 (status words), #527 (document the five statuses), #530.

## Totals, waves 1 to 6
- Build helper starts: 20 (waves 1 to 5: 18; wave 6: SL-171 and SL-174).
- Reviewer runs: 18, all separate from the builders: 13 for waves 1 to 5, and 5 in wave 6 (3 `reviewer`, 2 `reviewer-light`).
- Fix rounds: 7 (SL-161, design brief, SL-164, SL-168, SL-169, SL-171, the lead's added tests).
- Tests added: 147 server test functions (136 in waves 1 to 5, 11 in SL-174), 113 browser-logic tests (36 + 54 + 23) and 22 browser test cases (SL-171).
- PRs: 19 merged (#496, #497, #498, #499, #506, #507, #508, #510, #511, #516, #518, #519, #520, #522, #523, #524, #525, #528, #529), 2 closed on purpose (#503, replaced by #506; #509, shipped in #511).
