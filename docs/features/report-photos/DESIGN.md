# Report photos: design brief

Owner: ux-reviewer. Date: 2026-12-13. For `frontend-dev` in SL-168 (add photos: `PhotoAddButton`, `PhotoEditor`, `photoEdit.ts`) and SL-170 (strip, viewer, lock, counts, switch). Sources: [PRODUCT.md](PRODUCT.md) (AC-nn, R-n) wins over [API.md](API.md), which wins over this file. Conflicts found are listed at the end, not decided here.

Widths: **phone** is the existing breakpoint `max-width: 620px` (checked at 390 px); **desktop** is checked at 1280 px. New CSS goes only in `frontend/src/styles/15-report-photos.css` (imported last in `App.css`), class prefix `photo-`.

## 1. Where it lives

The photos block is the first thing in the fields column of the report page: `ReviewScreen` gets a `photos?: ReactNode` slot, rendered inside `.review-fields` **before** the `<fieldset className="review-fieldset">`. It must sit outside that fieldset, or `disabled={readOnly}` would also disable the thumbnails of a finalized report. `ReportDetailScreen` passes `<PhotoStrip …/>`; the intake flow passes nothing (no photos there).

- Desktop (1280 px): the fields column is about 470 px wide, beside the rail and the scan. The strip scrolls sideways inside it.
- Phone: in the Fields view of the Fields | Scan switch, above "What the report says".
- Not shown on the "Not read yet" panel or the "No template could be resolved" state (assumed: those pages show no `ReviewScreen`).

What shows, by state (switch on):

| Report | Photos | Shown |
|---|---|---|
| draft, extracted, in review | none | Only the **Add photos** button (`btn small`), left-aligned, no heading, no empty box (AC-08) |
| same | 1 to 9 | Heading row: "Photos" + muted "3 of 10 photos" + **Add photos** on the right; strip below |
| same | 10 | Same, but **Add photos** is disabled with the hint "10 of 10 photos. Remove a photo to add another." beside it (`aria-describedby`) (AC-24) |
| finalized | none | Nothing (AC-02) |
| finalized | 1 or more | Heading "Photos" + muted "3 photos"; strip read-only, no Add photos; the viewer has no Edit caption or Remove (AC-02). The existing bar already says "Finalized. Press Edit to change it." |
| any | switch off (`report_photos_enabled: false`) | Nothing at all: no button, strip, count or viewer (AC-27a) |

Photos unlock only when the report is not finalized. Edit on a finalized report moves it back to in review (SL-173, issue #504), so the strip unlocks by its status; there is no photo-specific Edit state and no S-06 hint (AC-02a).

## 2. Adding photos (SL-168)

### 2.1 Picking
**Add photos** first checks synchronously that the browser can run the face step (canvas `toBlob`, `createImageBitmap`, and whatever the detector from SL-162 needs). If not, it does not open the picker; a `banner banner-warn` with `role="alert"` appears under the button with the AC-11a line (strings table, S-20). Nothing is sent.

Otherwise it opens a hidden `<input type="file" accept="image/*" multiple>` with **no** `capture` attribute, so a phone offers both camera and library and a computer opens its file picker (AC-01), and starts loading the face model in the background.

If the report would go over 10 (AC-24), only the first `10 − current` picked photos go into the editor, and the editor shows S-07 as a `banner banner-info` at its top.

### 2.2 The editor
One dialog for the whole batch: `role="dialog" aria-modal="true"`, title "Add photos" (`h2`), z-index 80 (above the phone tab bar and `ask-sheet` at 70). Body scroll is locked while open.

**Never draw a photo on screen before its face check has finished** (shoulder-surfing, screenshots). Until then its place shows a neutral tile with a spinner.

Layout:

| Part | Phone (390 px) | Desktop (1280 px) |
|---|---|---|
| Frame | Full screen, `100svh`, safe-area padding | Centred, `width: min(1040px, 100vw - 48px)`, `height: min(760px, 100vh - 48px)`, `--radius`, `--shadow-pop`, on `--scrim` |
| Header | Close (44 px, `aria-label="Close"`), "Photo 2 of 4", Previous / Next (44 px icon buttons ‹ ›, with `aria-label`) | Same row, text buttons "Previous" / "Next" |
| Stage | Photo fitted (`object-fit: contain`) on a dark stage, height what is left after header, tools, caption and footer | Left pane, fills the height |
| Tray | Under the stage: one 56 px tile per picked photo, scrolls sideways | Under the stage, same |
| Panel | Under the stage: tools row, summary, reminder, caption | Right column 320 px: tools, summary, reminder, caption, actions |
| Actions | Sticky footer: **Drop photo** (`btn`), **Save photo** (`btn primary`), full width each, side by side | Bottom of the right column |

Tray tiles are buttons (`aria-label="Photo 2 of 4, saved"`) and show a state as text plus mark, never colour alone: checking (spinner), ready (no mark), "Saved" (`--good`), "Dropped" (faded, text), "Error" (`--crit`). The current one has a 2 px `--accent` ring.

### 2.3 Face step, per photo (AC-11, AC-11b, AC-12)
The same step for camera, library and desktop files. Each photo is shrunk through `prepareUpload([file])` from `imageUpload.ts` (2000 px long side, JPEG; `scaledSize` gives the size) and checked. Photo 1 is checked first and shown as soon as it is ready; the others are checked in order in the background. Moving to a photo that is still being checked shows its checking state.

Status text sits in the stage, centred, `spinner` + text, and is repeated in an `aria-live="polite"` region:

- model loading (first time in a session): S-10, and under it S-11;
- checking: S-12;
- after 10 s on either: add S-13;
- not ready after 60 s, the model failed to load, or the check threw: S-20 for that photo in a `banner banner-warn` in the stage, **Save photo** disabled, **Drop photo** still enabled. Nothing is sent for it (AC-11a). If the model failed to load, every photo not yet saved gets S-20.

Before shrinking, the first bytes are checked for JPEG, PNG or WebP (AC-22). Anything else gets the 415 text (S-31) on that photo; a file that cannot be decoded gets S-32. Both: Drop photo only.

Expected time, to size the states: a few seconds to fetch the model the first time, then about 1 to 3 s per photo on a mid-range phone (whole photo plus four tiles, PLAN.md conventions).

### 2.4 Preview (AC-13, AC-16)
The stage shows the photo **as it will be stored**: blurred areas drawn blurred (the same pixelate-plus-blur as the saved file), crop applied. Each blurred area is also outlined:

- found automatically: 2 px **dashed** white line with a 1 px outer line of `rgba(0,0,0,0.8)`, and a small label "Face" (white text on `rgba(16,24,40,0.85)`, 12 px, top-left of the box);
- drawn by the person: the same but a **solid** line and the label "Blurred".

The two-tone line keeps at least 3:1 against any photo; the label text is about 15:1. A toggle button "Hide marks" / "Show marks" (`aria-pressed`) lets the person see the photo without outlines; marks are never in the saved file.

Summary under the stage (`hint-text`, also announced): S-14 or S-15, then S-16 when the person drew boxes. Automatic face blurs cannot be removed in this version (AC-12).

The photo's own `img` or `canvas` element (not the stage wrapper, so the blur boxes and crop handles stay reachable) has `role="img"` and `aria-label` "Photo 2 of 4 as it will be saved. 2 faces blurred."

### 2.5 Blurring an area (AC-17)
Tools row: **Blur an area**, **Crop** (toggle buttons, `aria-pressed`, one mode at a time), **Undo** (undoes the last box or crop; disabled when there is nothing to undo).

In **Blur an area** mode:
- Mouse: press and drag a rectangle. Touch: drag one finger. The stage gets `touch-action: none` only in this mode and in Crop, so the page does not scroll under the finger; otherwise the page scrolls normally.
- A live outline follows the pointer; on release the area is blurred at once and marked. A drag smaller than 12 × 12 CSS px is ignored (a tap).
- Tapping or clicking an existing drawn box selects it (thicker line) and shows **Remove this blur** in the tools row.
- Mode hint under the tools: S-17.
- Keyboard and anyone who cannot drag (WCAG 2.5.7): **Add a blur box** places a box over the middle quarter of the photo and focuses it. Arrow keys move it by 2% of the photo (Shift + arrows resize it), Enter applies, Escape cancels.

### 2.6 Cropping
In **Crop** mode a frame covers the photo with four corner handles (each with a 44 px hit area), the outside darkened with `rgba(0,0,0,0.55)`. Drag a corner to resize, drag inside to move; free aspect; at least 64 × 64 photo pixels. Buttons **Apply crop** (`btn small primary`) and **Cancel** (`btn small`). Keyboard: arrows move, Shift + arrows resize from the bottom-right corner. After a crop, **Reset crop** appears in the tools row. Mode hint: S-18.

Builder note (`photoEdit.ts`): keep boxes and the crop as data in original-photo coordinates until Save, so Undo and Reset crop are exact. On Save: blur every box on the full photo, then crop, then encode JPEG. Only that canvas is uploaded (AC-03).

### 2.7 Caption (AC-04)
`<label>` "Caption (optional)", one-line `input type="text"`, `maxLength={200}`, 16 px on phone (existing input rule), full width. Hint under it: S-19. Counter at the right under it: "0 / 200" in `--text-muted`, "200 / 200" in `--warn`; the counter is `aria-live="polite"` only from 180 on. The caption is scrubbed on the server, so the strip shows what the server stored, not what was typed.

### 2.8 Reminder (AC-18)
The first time the editor opens in a browser session, S-01 shows as a `banner banner-info` at the top of the panel, with a **Got it** (`btn small`) that hides it. It never disables Save and needs no answer. Set the `sessionStorage` flag when it is first shown.

### 2.9 Saving a photo
**Save photo** is disabled while the photo is being checked, while an unapplied box or crop is in progress, and while saving. On press: the button reads "Saving…" with a spinner, the tray tile shows checking, everything in the panel is disabled.

`POST` the JPEG bytes, then `PATCH` the caption if it is not empty. No percentage is shown (a fetch has no upload progress); one photo is a few hundred KB.

On success: the tile shows "Saved", the photo can no longer be changed, and the editor moves to the next photo that is not saved or dropped. If the server answers `server_blurred: true`, remember it for the report page (3.4).

**Drop photo** takes the photo out of the batch at once, without asking (nothing was sent or stored); its tile shows "Dropped" and the editor moves on. It cannot be undone; the person can pick the photo again.

When every photo is saved or dropped, the editor closes, `showToast` says S-08 (only if at least one was saved), the strip reloads, and focus goes to the first new thumbnail (or to **Add photos** if none was saved).

### 2.10 Errors while saving
Shown in a `banner banner-crit` with `role="alert"` in the panel, above the actions. The message is the server's `detail` (`ApiError.message`), exactly as in API.md; the next step is the button shown.

| Answer | Message | Next step |
|---|---|---|
| 409 | S-30 "This report already has 10 photos." | Drop photo; the remaining photos are dropped too, with S-44 |
| 409, total size | S-45 "This photo would take the report over 10 MB of photos." | Crop it smaller and Save again, or Drop photo; the remaining photos stay (a smaller one may still fit) |
| 413 | S-33 "This photo is too large (over 5 MB)." | Crop it smaller and Save again, or Drop photo |
| 415 | S-31 "Only JPEG, PNG and WebP photos can be added." | Drop photo |
| 422 | S-32 "This photo could not be read." or the existing `image_size` message | Drop photo |
| 500 | S-34 "The photo could not be checked. Nothing was saved." | **Try again**, or Drop photo |
| 404 `Report not found` | S-35 then S-36 | **Close** (closes the editor) |
| 404 `Not found` (switch turned off meanwhile) | S-37 | **Close** |
| network failure, no answer | S-38 | **Try again** (first reload the report's photo list; if the photo count went up, the first try landed: count the photo as saved and do not send it again) |
| caption PATCH failed after a saved photo | S-39 (as `banner-warn`) | The photo counts as saved; the caption can be added from the viewer. On the last photo of the batch the editor closes at once, so S-39 is not seen: the closing toast says S-08 with S-08a added |

| 409, report finalized meanwhile | The server's sentence: "This report is finalized. Press Edit to reopen it before changing its photos." | **Close** (closes the editor; nothing else is saved) |

### 2.11 Closing the editor
Close, Escape, or the phone's Back button (recommended: push a history entry when the editor opens; drop this and say so in the hand-off if it fights the hash router).

- Nothing unsaved: closes.
- Photos still ready or checking: a confirm rendered inside the editor's dialog as `photo-editor-confirm` (looks like `leave-dialog`, own backdrop at z-index 90 so it sits above the editor at 80), `role="alertdialog"`, focus trapped in it: title S-40, text S-41, buttons **Keep editing** (`btn`, focused) and **Close without saving** (`btn danger`). Escape answers Keep editing. Photos already saved stay on the report.
- While the editor holds unsaved photos, `useUnsavedChangesGuard(true)` so closing the tab or reloading asks too (the browser shows its own fixed wording).

On close, focus returns to **Add photos**. Object URLs are revoked and nothing is kept in storage or IndexedDB (SL-168 spec).

## 3. The strip (SL-170, AC-07, AC-09)

`<section class="photo-section" aria-labelledby="photos-heading">`:

- Heading row: `h2.field-list-title#photos-heading` "Photos", count in `.field-list-count` style ("3 of 10 photos" while unlocked, "3 photos" while locked), **Add photos** right-aligned when unlocked.
- Strip: `<ul class="photo-strip">` in a wrapper with `tabIndex={0} role="region" aria-label="Photos"` (knowledge.md rule for scroll wrappers). One row, scrolls sideways, `scroll-snap-type: x proximity`, visible scrollbar on desktop, `gap: var(--space-2)`. Order: the order added (`created_at`), as the API returns it.
- Tile: a `<button class="photo-tile">` holding the thumbnail (4:3, `object-fit: cover`, `--radius-sm`, 1 px `--border`, `loading="lazy"`, `alt=""`) and the caption under it (13 px, `--text-muted`, two lines with `line-clamp`, full caption in the viewer). Button `aria-label="Open photo 2 of 5"`, caption linked with `aria-describedby`. No caption: no text line, the tile keeps its height.
- Sizes: phone tile 104 px wide (image 104 × 78); desktop 120 px (image 120 × 90). Hover and `:focus-visible`: 2 px `--accent` outline, offset 2 px.
- No remove button on the tile: removing and editing a caption are in the viewer, the same on phone and desktop.

The strip looks the same in every status; only the heading count, **Add photos** and the viewer's buttons change with the lock.

### 3.1 Loading, error, missing file
- `report.photo_count` is known from `GET /reports/{id}`, so the section renders at once: with `photo_count > 0`, show that many tiles (at most 4) as skeletons (`--surface-2`, no animation) until the list arrives. With 0, no request is needed and only the button shows.
- List failed: `banner banner-warn` inside the section: S-50, **Try again** (`btn small`).
- A thumbnail that fails to load: the tile shows S-51 in `--text-faint` on `--surface-2`; the tile still opens the viewer, which tries the full photo.

### 3.2 Removing a photo (AC-05)
In the viewer only, while unlocked: **Remove photo** (`btn small danger`). It opens an inline confirm in the viewer, a `banner banner-crit` with `role="alertdialog"`: S-60, buttons **Remove photo** (`btn small danger solid`) and **Cancel** (`btn small`, focused first). On success: S-61 in the viewer's polite live region (`photo-viewer-status`, in the top bar; a toast would sit under the viewer); the viewer shows the next photo (the previous one if it was the last; it closes if none is left), and the strip and counts update. Failure: S-62 in the banner, buttons stay.

### 3.3 Report delete confirm (existing banner, `ReportDetailScreen`)
"Every delete says exactly what it deletes." With the switch on and `photo_count > 0`, the existing texts become S-63 (finalized) and S-64 (other). With 0 photos or the switch off they stay as today (Open question 4).

### 3.4 Face blurred on the server
(Since SL-242 the server no longer checks for faces, so this notice can no longer appear for a new upload.)
If any photo of the last batch came back with `server_blurred: true`, show S-52 once as a `banner banner-info` above the strip, with **OK** to hide it. Not stored; not shown on later visits.

## 4. The viewer (SL-170)

A full-screen dialog in both widths: `role="dialog" aria-modal="true"`, `aria-label="Photo 2 of 5"`, dark stage in both themes (`--photo-stage: #0b0f17`, text `#ffffff` at 19:1, muted text `#c9d0de` at about 12:1; local custom properties in `15-report-photos.css`, not global tokens). z-index 80, body scroll locked.

| Part | Phone | Desktop |
|---|---|---|
| Top bar | "Photo 2 of 5" (left), **Download**, Close (×, `aria-label="Close photo"`), all 44 px | Same |
| Photo | Full photo (`file_url`), `object-fit: contain`, fills the space between the bars; spinner while loading | Same, with 48 px round Previous / Next buttons on the left and right edges, vertically centred |
| Caption | Under the photo, full text, 15 px | Same |
| Bottom bar | ‹ **Previous** and **Next** › as wide buttons; when unlocked, a second row with **Edit caption** and **Remove photo** | **Edit caption** and **Remove photo** under the caption, when unlocked |

- `img alt` = the caption; with no caption, "Photo 2 of 5, no caption".
- Previous is disabled on the first photo and Next on the last (no wrap-around); with one photo neither is shown.
- Keyboard: Left / Right arrows for previous / next, Escape closes (Escape inside an open confirm or caption edit closes that first). Tab stays inside the dialog.
- Swipe: a horizontal swipe of at least 50 px that moves more sideways than up or down goes to the next or previous photo. No pinch zoom in this version; Download gives the full photo.
- Focus: on open, the Close button; on close, back to the tile that was open (if that photo was removed, the tile now in its place, else **Add photos** or the section heading).
- Phone Back button closes the viewer (same recommendation and escape hatch as 2.11).
- **Download** is a link to `file_url?download=true`; the server names the file (AC-20). Shown in every status.
- Full photo failed to load: S-53 with **Try again**.
- The next photo's full file is fetched only when shown (AC-25); prefetching the neighbour is fine.
- Motion: a 150 ms fade between photos; none under `prefers-reduced-motion: reduce`.

### 4.1 Editing a caption (AC-02a)
While unlocked, **Edit caption** turns the caption into the same input as 2.7 (label, counter, hint), with **Save caption** (`btn small primary`) and **Cancel** (`btn small`). Arrow keys and swipe do nothing while editing. Saving shows "Saving…"; on success the caption shows the stored (scrubbed) value and S-65 shows in `photo-viewer-status`; failure shows S-66 under the input. An empty caption removes it.

## 5. Photo counts (SL-170, AC-10)

On the instrument's report history (`InstrumentDetailScreen`) and the reports list (`ReportRow`): when the switch is on and `photo_count > 0`, a pill after the status pill in the Status cell: `<span class="status-pill photo-count-pill">3 photos</span>` ("1 photo"). Neutral look: `--surface-2` background, `--text-muted` text (at least 4.5:1 in both themes), 1 px `--border`. No icon, no emoji. Zero photos: nothing. On the phone cards it wraps under the status like the "By email" pill.

## 6. States checklist

| Where | Loading | Empty | Error | Limit | Off |
|---|---|---|---|---|---|
| Report page block | skeleton tiles from `photo_count` | button only, or nothing when locked | S-50 + Try again | button disabled + hint | nothing |
| Editor | S-10 / S-12, S-13 after 10 s | (never empty: it opens with photos) | per photo, 2.10; browser cannot check: S-20 | S-07 / S-30 | not reachable |
| Viewer | spinner on the photo | (never empty) | S-53 + Try again | n/a | not reachable |
| Counts | with the list | no pill | with the list | n/a | no pill |

## 7. Accessibility

- Touch targets at least 44 × 44 px on phone (the existing `.btn` rule covers buttons; tiles, tray tiles, crop handles, arrow buttons and Close need it set here). Desktop keeps compact controls but the viewer's arrows are 48 px.
- Inputs 16 px on phone (existing rule covers the caption input).
- Focus order in the editor (DOM order): Close, Previous, Next, reminder Got it, stage (only focusable in keyboard box mode), tools, summary, caption, Drop photo, Save photo, tray. Focus moves to the heading when the editor opens and to the stage's status when a new photo is shown.
- Live regions: one polite region in the editor for checking, results and saving; errors use `role="alert"`.
- Every icon-only button has an `aria-label`; toggle buttons use `aria-pressed`.
- Marks and states are never colour alone: dashed vs solid lines with labels, text on tray tiles.
- Text contrast at least 4.5:1, using the existing variables in both themes; the fixed photo-stage values are listed above.
- `prefers-reduced-motion: reduce`: no fades or smooth scrolling in strip, editor or viewer; the existing spinner stays.
- Dragging always has the keyboard alternative in 2.5 and 2.6.

## 8. Classes

Reuse: `btn`, `btn small`, `btn primary`, `btn danger`, `btn danger solid`, `banner banner-info|banner-warn|banner-crit`, `hint-text`, `spinner`, `working-panel`, `status-pill`, `field-list-title`, `field-list-count`, `sr-only`, `showToast` (S-08 only, after the editor closes).

New, in `15-report-photos.css`: `photo-section`, `photo-section-head`, `photo-strip`, `photo-tile`, `photo-tile-caption`, `photo-tile-missing`, `photo-count-pill`, `photo-editor` (+ `-backdrop`, `-head`, `-stage`, `-panel`, `-tools`, `-tray`, `-tray-tile`, `-actions`), `photo-mark`, `photo-mark-auto`, `photo-mark-drawn`, `photo-crop`, `photo-viewer` (+ `-bar`, `-img`, `-caption`, `-nav`, `-status`), `photo-editor-confirm` (+ `-backdrop`, z-index 90). Local custom properties only for the photo stage and marks (4, 2.4); no new global tokens.

## 9. UI strings

| ID | Where | Text |
|---|---|---|
| S-01 | Editor, reminder (AC-18, exact) | Photos are seen by everyone who uses ServiceLedger, at every institution. Blur any sample or patient labels, names, badges and screens with personal data before you save. |
| S-02 | Report page button | Add photos |
| S-03 | Limit hint | 10 of 10 photos. Remove a photo to add another. |
| S-04 | Strip count, unlocked | {n} of 10 photos |
| S-05 | Strip count, locked | {n} photo / {n} photos |
| S-06 | (removed 2026-12-14) | |
| S-07 | Editor, too many picked | A report can have 10 photos, so only the first {k} you picked are here. |
| S-08 | Toast after a batch | 1 photo added / {n} photos added |
| S-08a | Toast after a batch, when captions failed to save | {S-08}. 1 caption was not saved; you can add captions on the report page. / {S-08}. {n} captions were not saved; you can add captions on the report page. |
| S-09 | Editor title, position | Add photos · Photo {i} of {n} |
| S-10 | Model loading | Getting the face check ready… |
| S-11 | Under S-10 | Only the first time. This takes a few seconds. |
| S-12 | Checking | Checking photo {i} for faces… |
| S-13 | After 10 s | Still working. This can take longer on a phone. Keep this page open. |
| S-14 | Summary, faces found | 1 face blurred. / {n} faces blurred. Check that no face or name can still be seen. |
| S-15 | Summary, none found | No faces found. Check the photo and blur anything that should not be seen. |
| S-16 | Summary, drawn boxes | 1 area blurred by you. / {n} areas blurred by you. |
| S-17 | Blur mode hint | Drag over the area you want to blur. |
| S-18 | Crop mode hint | Drag the corners to crop, then press Apply crop. |
| S-19 | Caption hint | Say what the photo shows, for example the part or the error. Don't add names. |
| S-20 | AC-11a, one line | Photos can't be added from this browser. Open ServiceLedger in a current browser and try again. |
| S-21 | Tools | Blur an area · Crop · Undo · Add a blur box · Remove this blur · Apply crop · Cancel · Reset crop · Hide marks / Show marks |
| S-22 | Mark labels | Face · Blurred |
| S-23 | Actions | Save photo · Saving… · Drop photo · Try again · Close |
| S-24 | Tray states | Checking · Saved · Dropped · Error |
| S-30 | 409 (API.md) | This report already has 10 photos. |
| S-31 | 415 (API.md) | Only JPEG, PNG and WebP photos can be added. |
| S-32 | 422 (API.md) | This photo could not be read. |
| S-33 | 413 (API.md) | This photo is too large (over 5 MB). |
| S-34 | 500 (API.md) | The photo could not be checked. Nothing was saved. |
| S-35 | 404 (API.md) | Report not found |
| S-36 | After S-35 | It may have been deleted. Close this and go back to the reports list. |
| S-37 | 404, switch off | Photos are turned off for this site. Nothing was saved. |
| S-38 | No answer | The photo could not be saved. Check your connection and try again. |
| S-45 | 409, total size (API.md) | This photo would take the report over {n} MB of photos. |
| S-39 | Caption PATCH failed | The photo was saved without its caption. You can add the caption on the report page. |
| S-40 | Editor close confirm, title | Close without saving? |
| S-41 | Editor close confirm, text | 1 photo is not saved yet. / {n} photos are not saved yet. They will not be added to the report. Photos you already saved stay. |
| S-42 | Editor close confirm, buttons | Keep editing · Close without saving |
| S-44 | Editor, 409 on a batch | The other photos were not added. |
| S-50 | Strip load failed | Photos could not be loaded. |
| S-51 | Thumbnail missing | Photo not available |
| S-52 | Server blurred | 1 photo had a face this browser missed. It was blurred when the photo was saved. Open it to check. / {n} photos had … |
| S-53 | Viewer, photo failed | This photo could not be loaded. |
| S-54 | Viewer buttons | Previous · Next · Download · Edit caption · Remove photo · Close photo (label) |
| S-55 | Viewer alt, no caption | Photo {i} of {n}, no caption |
| S-60 | Remove confirm | Remove this photo from the report? The photo and its thumbnail are deleted for good. This cannot be undone. |
| S-61 | Toast | Photo removed |
| S-62 | Remove failed | The photo could not be removed. Try again. |
| S-63 | Report delete, finalized, with photos | This report is finalized. Deleting it permanently removes it, its scan and its {n} photo(s) from the service history. This cannot be undone. |
| S-64 | Report delete, other, with photos | Delete this report, its scan and its {n} photo(s) permanently? This cannot be undone. |
| S-65 | Toast | Caption saved |
| S-66 | Caption failed | The caption could not be saved. Try again. |
| S-67 | Count pill | 1 photo / {n} photos |

`photo(s)` in S-63 and S-64 means "photo" for 1 and "photos" otherwise; never print "(s)".

## Decisions on the open questions (2026-12-13)

1. **AC-09 vs AC-02:** assumed by the lead. The strip follows the fields' lock (editable unless the report is finalized); the intake flow's review step shows no strip.
2. **Cancel during Edit:** decided by the user on 2026-12-13, then made moot on 2026-12-14: Edit reopens the report (issue #504), so photo changes happen only on a report that is not finalized.
3. **Instrument delete text:** assumed by the lead. `DeleteInstrumentBanner.tsx` is added to SL-170's `files_touched` and says "…their scans and photos."
4. **Delete text with the switch off:** assumed by the lead. The delete text names photos only with the switch on and `photo_count > 0`, as section 3.3 says.
5. **Hand-written frontend types:** `report_photos_enabled` (`AppConfig`) and `photo_count` (`ReportListItem` and the report type) live in `frontend/src/api/types.ts`, which the lead adds to the `files_touched` of SL-168 and SL-170.
