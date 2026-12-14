import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import type { APIRequestContext, Locator, Page, Route } from '@playwright/test';
import { test, expect } from './coverage';
import { API_BASE, okJson, seedReport } from './helpers/api';
import { openReports } from './helpers/ui';
import { startEditing } from './edit-helper';
import { TIMEOUT } from './timeouts';

// Report photos (docs/features/report-photos, SL-171): add photos on the report page (face step and preview in
// the browser), the "Photos" strip, the full-size viewer, removing, the finalized lock, the 10-photo cap, the
// download name, the reminder, the browser that cannot run the face step, and the switch that turns photos off.
// Every test makes its own report (a timestamped technician name); the coverage fixture deletes it, and its
// photos go with it.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
// Invented images only (photo-fixtures/LICENSES.md): a drawn lab scene, and the same kind of scene with a
// synthetic face.
const NO_FACE = path.join(__dirname, 'photo-fixtures', 'no_face.jpg');
const FRONTAL = path.join(__dirname, 'photo-fixtures', 'frontal.jpg');

// Screen texts (DESIGN.md strings table).
const REMINDER =
  'Photos are seen by everyone who uses ServiceLedger, at every institution. Blur any sample or patient labels, names, badges and screens with personal data before you save.'; // S-01, AC-18
const CANNOT_CHECK = "Photos can't be added from this browser. Open ServiceLedger in a current browser and try again."; // S-20
const LIMIT_HINT = '10 of 10 photos. Remove a photo to add another.'; // S-03
const TEN_ALREADY = 'This report already has 10 photos.'; // S-30, API 409
const REMOVE_CONFIRM = 'Remove this photo from the report?'; // S-60 (start)

/** The face model the browser loads before any photo can be checked (frontend/public/face-detector/). */
const FACE_MODEL = '**/face-detector/face_detection_yunet_2023mar.onnx';

/** A report on a seeded instrument, read by the stub worker and left in review (not finalized). */
async function seedPhotoReport(request: APIRequestContext, marker: string, reportDate?: string) {
  return seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker, reportDate });
}

/** Adds a photo through the API (raw JPEG body), as the editor does after its face step. */
async function addPhotoByApi(request: APIRequestContext, reportId: string, file = NO_FACE): Promise<{ id: string }> {
  return okJson(
    await request.post(`${API_BASE}/reports/${reportId}/photos`, { data: readFileSync(file), headers: { 'Content-Type': 'image/jpeg' } }),
    'add photo'
  );
}

async function listPhotoIds(request: APIRequestContext, reportId: string): Promise<string[]> {
  const photos = await okJson<{ id: string }[]>(await request.get(`${API_BASE}/reports/${reportId}/photos`), 'list photos');
  return photos.map((p) => p.id);
}

async function reportState(request: APIRequestContext, reportId: string) {
  const r = await okJson<{ status: string; finalized_at: string | null; extracted_fields: unknown }>(
    await request.get(`${API_BASE}/reports/${reportId}`),
    'read report'
  );
  return { status: r.status, finalized_at: r.finalized_at, extracted_fields: r.extracted_fields };
}

/** The report page, once its fields are showing. */
async function openReport(page: Page, reportId: string): Promise<void> {
  await page.goto(`/#/reports/${reportId}`);
  await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.ui });
}

/** Presses Add photos and picks these files in the picker it opens (several at once, AC-01). */
async function pickPhotos(page: Page, files: string[]): Promise<Locator> {
  const chooser = page.waitForEvent('filechooser');
  await page.getByTestId('photo-add').click();
  const fc = await chooser;
  expect(fc.isMultiple(), 'the picker takes several photos at once').toBe(true);
  await fc.setFiles(files);
  const editor = page.getByTestId('photo-editor');
  await expect(editor).toBeVisible({ timeout: TIMEOUT.ui });
  return editor;
}

/** Waits for the photo shown in the editor to pass its face step, types a caption, and saves it. */
async function saveShownPhoto(editor: Locator, position: string, caption?: string): Promise<void> {
  await expect(editor.locator('.photo-editor-position')).toHaveText(new RegExp(`Photo ${position}$`));
  const save = editor.getByRole('button', { name: 'Save photo' });
  // The first photo of a page load waits for the face model as well as the check.
  await expect(save).toBeEnabled({ timeout: TIMEOUT.flow });
  if (caption) await editor.getByLabel('Caption (optional)').fill(caption);
  await save.click();
}

/** The server's download name rule: letters, digits, dot, underscore and hyphen; runs of hyphens folded. */
function filePart(text: string): string {
  return text
    .replace(/[^A-Za-z0-9._-]/g, '-')
    .replace(/-{2,}/g, '-')
    .replace(/^[._-]+|[._-]+$/g, '');
}

/**
 * AC-01, AC-02, AC-05, AC-07, AC-08: add two photos in one pick, see them in the strip in order with their captions,
 * step through them in the viewer, remove one (after a Cancel) and then the other. The report's status never changes.
 */
async function addViewRemove(page: Page, request: APIRequestContext, marker: string): Promise<void> {
  const { reportId } = await seedPhotoReport(request, marker);
  const before = await reportState(request, reportId);
  expect(before.status).not.toBe('finalized');
  await openReport(page, reportId);

  // AC-08: no photos, so only the button; no "Photos" section, heading or count.
  const add = page.getByTestId('photo-add');
  await expect(add).toBeVisible();
  await expect(add).toHaveText('Add photos');
  await expect(page.getByTestId('photo-section')).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Photos', exact: true })).toHaveCount(0);

  // AC-01: a file input for images, several at once, with no capture attribute (a phone offers camera and library).
  const input = page.getByTestId('photo-file-input');
  await expect(input).toHaveAttribute('accept', 'image/*');
  await expect(input).toHaveAttribute('multiple');
  await expect(input).not.toHaveAttribute('capture');

  const captions = ['Front of the laser module', 'Fluidics drawer, open'];
  const editor = await pickPhotos(page, [NO_FACE, FRONTAL]);
  await saveShownPhoto(editor, '1 of 2', captions[0]);
  await saveShownPhoto(editor, '2 of 2', captions[1]);
  await expect(editor).toHaveCount(0, { timeout: TIMEOUT.flow });
  await expect(page.locator('.toast', { hasText: '2 photos added' })).toBeVisible();

  // AC-07: the strip, in the order added, with captions.
  const section = page.getByTestId('photo-section');
  await expect(section.getByRole('heading', { name: 'Photos', exact: true })).toBeVisible();
  await expect(section.getByTestId('photo-count')).toHaveText('2 of 10 photos');
  const tiles = section.getByTestId('photo-tile');
  await expect(tiles).toHaveCount(2);
  await expect(tiles.nth(0)).toContainText(captions[0]);
  await expect(tiles.nth(1)).toContainText(captions[1]);
  await expect(tiles.nth(0)).toHaveAttribute('aria-label', 'Open photo 1 of 2');
  const ids = await listPhotoIds(request, reportId);
  expect(ids).toHaveLength(2);
  await expect(tiles.nth(0)).toHaveAttribute('data-photo-id', ids[0]);
  await expect(tiles.nth(1)).toHaveAttribute('data-photo-id', ids[1]);
  // AC-02: adding photos changed nothing else on the report.
  expect(await reportState(request, reportId)).toEqual(before);

  // AC-07: a tap opens the full photo, with next and previous (no wrap-around).
  await tiles.nth(0).click();
  const viewer = page.getByTestId('photo-viewer');
  await expect(viewer).toHaveAttribute('aria-label', 'Photo 1 of 2');
  await expect(viewer.locator('.photo-viewer-img.is-loaded')).toHaveAttribute('alt', captions[0], { timeout: TIMEOUT.ui });
  const prev = viewer.getByRole('button', { name: 'Previous', exact: true });
  const next = viewer.getByRole('button', { name: 'Next', exact: true });
  await expect(prev).toBeDisabled();
  await next.click();
  await expect(viewer).toHaveAttribute('aria-label', 'Photo 2 of 2');
  await expect(viewer.locator('.photo-viewer-img.is-loaded')).toHaveAttribute('alt', captions[1], { timeout: TIMEOUT.ui });
  await expect(next).toBeDisabled();
  await prev.click();
  await expect(viewer).toHaveAttribute('aria-label', 'Photo 1 of 2');
  await page.keyboard.press('ArrowRight');
  await expect(viewer).toHaveAttribute('aria-label', 'Photo 2 of 2');
  await page.keyboard.press('ArrowLeft');
  await expect(viewer).toHaveAttribute('aria-label', 'Photo 1 of 2');

  // AC-05: Remove photo asks first; Cancel keeps it.
  await viewer.getByRole('button', { name: 'Remove photo' }).click();
  const confirm = viewer.getByRole('alertdialog');
  await expect(confirm).toContainText(REMOVE_CONFIRM);
  await confirm.getByRole('button', { name: 'Cancel' }).click();
  await expect(confirm).toHaveCount(0);
  expect(await listPhotoIds(request, reportId)).toEqual(ids);

  // Confirmed: the photo is deleted and the viewer shows the next one.
  await viewer.getByRole('button', { name: 'Remove photo' }).click();
  await confirm.getByRole('button', { name: 'Remove photo' }).click();
  await expect(viewer).toHaveAttribute('aria-label', 'Photo 1 of 1');
  await expect(viewer.locator('.photo-viewer-status')).toHaveText('Photo removed');
  await expect(viewer.locator('.photo-viewer-img.is-loaded')).toHaveAttribute('alt', captions[1], { timeout: TIMEOUT.ui });
  await expect(prev).toHaveCount(0); // one photo: no Previous or Next
  expect(await listPhotoIds(request, reportId)).toEqual([ids[1]]);
  await viewer.getByRole('button', { name: 'Close photo' }).click();
  await expect(viewer).toHaveCount(0);
  await expect(section.getByTestId('photo-count')).toHaveText('1 of 10 photos');
  await expect(tiles).toHaveCount(1);

  // The last one: the viewer closes, and the page is back to the button alone (AC-08).
  await tiles.first().click();
  await viewer.getByRole('button', { name: 'Remove photo' }).click();
  await confirm.getByRole('button', { name: 'Remove photo' }).click();
  await expect(viewer).toHaveCount(0);
  await expect(page.locator('.toast', { hasText: 'Photo removed' })).toBeVisible();
  await expect(page.getByTestId('photo-section')).toHaveCount(0);
  await expect(add).toBeVisible();
  expect(await listPhotoIds(request, reportId)).toEqual([]);
  // AC-02: removing photos changed nothing else either.
  expect(await reportState(request, reportId)).toEqual(before);
}

test.describe('report photos', () => {
  test('AC-01 AC-02 AC-05 AC-07 AC-08: add two photos, see them in the strip and viewer, remove them', async ({ page, request }) => {
    await addViewRemove(page, request, `E2E-Photos-Flow-${Date.now()}`);
  });

  test('AC-13: the preview marks the face it blurred, and an area the person blurs', async ({ page, request }) => {
    const { reportId } = await seedPhotoReport(request, `E2E-Photos-Marks-${Date.now()}`);
    await openReport(page, reportId);
    const editor = await pickPhotos(page, [FRONTAL]);

    const faceMark = editor.locator('.photo-mark-auto');
    await expect(faceMark.first()).toBeVisible({ timeout: TIMEOUT.flow });
    await expect(faceMark.first()).toContainText('Face');
    await expect(editor.locator('.photo-editor-status')).toContainText(/\d+ faces? blurred\. Check that no face or name can still be seen\./);
    await expect(editor.getByRole('img', { name: /as it will be saved\. \d+ faces? blurred\./ })).toBeVisible();

    // The marks can be hidden to look at the photo, and shown again.
    await editor.getByRole('button', { name: 'Hide marks' }).click();
    await expect(faceMark).toHaveCount(0);
    await editor.getByRole('button', { name: 'Show marks' }).click();
    await expect(faceMark.first()).toBeVisible();

    // A box the person adds is marked too, and counted in the summary.
    await editor.getByRole('button', { name: 'Blur an area' }).click();
    await editor.getByRole('button', { name: 'Add a blur box' }).click();
    await editor.getByRole('group', { name: /^New blur box/ }).press('Enter');
    const drawn = editor.locator('.photo-mark-drawn:not(.is-pending):not(.is-draft)');
    await expect(drawn).toHaveCount(1);
    await expect(drawn).toContainText('Blurred');
    await expect(editor.locator('.photo-editor-status')).toContainText('1 area blurred by you.');

    // Dropped, so nothing is added.
    await editor.getByRole('button', { name: 'Drop photo' }).click();
    await expect(editor).toHaveCount(0);
    expect(await listPhotoIds(request, reportId)).toEqual([]);
  });

  test('AC-18: the reminder shows once per session before the first upload, and never blocks it', async ({ page, request }) => {
    const { reportId } = await seedPhotoReport(request, `E2E-Photos-Reminder-${Date.now()}`);
    await openReport(page, reportId);

    let editor = await pickPhotos(page, [NO_FACE]);
    await expect(editor.getByText(REMINDER)).toBeVisible();
    // Saved without answering the reminder.
    await saveShownPhoto(editor, '1 of 1');
    await expect(editor).toHaveCount(0, { timeout: TIMEOUT.flow });
    expect(await listPhotoIds(request, reportId)).toHaveLength(1);
    expect(await page.evaluate(() => sessionStorage.getItem('serviceLedger.photoReminderShown'))).toBe('1');

    // The next batch in the same session: no reminder.
    editor = await pickPhotos(page, [NO_FACE]);
    await expect(editor.locator('.photo-editor-position')).toHaveText(/Photo 1 of 1$/);
    await expect(editor.getByText(REMINDER)).toHaveCount(0);
    await saveShownPhoto(editor, '1 of 1');
    await expect(editor).toHaveCount(0, { timeout: TIMEOUT.flow });

    // Still none after a reload (same browser session).
    await page.reload();
    await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.ui });
    editor = await pickPhotos(page, [NO_FACE]);
    await expect(editor.locator('.photo-editor-position')).toHaveText(/Photo 1 of 1$/);
    await expect(editor.getByText(REMINDER)).toHaveCount(0);
    await editor.getByRole('button', { name: 'Drop photo' }).click();
    await expect(editor).toHaveCount(0);
    expect(await listPhotoIds(request, reportId)).toHaveLength(2);
  });

  test('AC-11a: when the face model cannot load, the photo is not uploaded and the one line shows', async ({ page, request }) => {
    await page.route(FACE_MODEL, (route: Route) => route.abort('failed'));
    const { reportId } = await seedPhotoReport(request, `E2E-Photos-NoModel-${Date.now()}`);
    const posts: string[] = [];
    page.on('request', (r) => {
      if (r.method() === 'POST' && /\/reports\/[^/]+\/photos\/?$/.test(new URL(r.url()).pathname)) posts.push(r.url());
    });
    await openReport(page, reportId);

    const editor = await pickPhotos(page, [NO_FACE]);
    await expect(editor.getByRole('alert').filter({ hasText: CANNOT_CHECK })).toBeVisible({ timeout: TIMEOUT.flow });
    await expect(editor.getByRole('button', { name: 'Save photo' })).toBeDisabled();
    // Nothing of the photo is drawn.
    await expect(editor.locator('.photo-editor-canvas')).toHaveCount(0);
    await editor.getByRole('button', { name: 'Drop photo' }).click();
    await expect(editor).toHaveCount(0);

    expect(posts, 'no photo was sent').toEqual([]);
    expect(await listPhotoIds(request, reportId)).toEqual([]);
    await expect(page.getByTestId('photo-section')).toHaveCount(0);
  });

  test('AC-11a: a browser without the face step gets the one line under the button and no picker', async ({ page, request }) => {
    // Canvas toBlob is one of the things the synchronous check needs (DESIGN.md 2.1); this browser has none.
    await page.addInitScript(() => {
      Object.defineProperty(HTMLCanvasElement.prototype, 'toBlob', { value: undefined, configurable: true, writable: true });
    });
    const { reportId } = await seedPhotoReport(request, `E2E-Photos-OldBrowser-${Date.now()}`);
    let pickerOpened = false;
    page.on('filechooser', () => {
      pickerOpened = true;
    });
    await openReport(page, reportId);

    await page.getByTestId('photo-add').click();
    await expect(page.locator('.photo-add').getByRole('alert')).toHaveText(CANNOT_CHECK);
    await expect(page.getByTestId('photo-editor')).toHaveCount(0);
    expect(pickerOpened, 'the picker did not open').toBe(false);
    expect(await listPhotoIds(request, reportId)).toEqual([]);
  });

  test('AC-02 AC-20: a finalized report is read-only until Edit reopens it; the download is named from serial, date and number', async ({ page, request }) => {
    const reportDate = '2026-12-13';
    const seeded = await seedPhotoReport(request, `E2E-Photos-Final-${Date.now()}`, reportDate);
    const { reportId } = seeded;
    const [first, second] = [await addPhotoByApi(request, reportId), await addPhotoByApi(request, reportId)];
    await okJson(await request.post(`${API_BASE}/reports/${reportId}/finalize`), 'finalize');
    const instruments = await okJson<{ id: string; serial_number: string }[]>(await request.get(`${API_BASE}/instruments`), 'list instruments');
    const serial = instruments.find((i) => i.id === seeded.instrumentId)!.serial_number;

    // The server refuses photo changes while finalized (AC-02a).
    const refusedAdd = await request.post(`${API_BASE}/reports/${reportId}/photos`, {
      data: readFileSync(NO_FACE),
      headers: { 'Content-Type': 'image/jpeg' },
    });
    expect(refusedAdd.status()).toBe(409);
    expect((await refusedAdd.json()).detail).toMatch(/finalized/i);
    expect((await request.delete(`${API_BASE}/reports/${reportId}/photos/${first.id}`)).status()).toBe(409);

    await openReport(page, reportId);
    const section = page.getByTestId('photo-section');
    await expect(section.getByTestId('photo-count')).toHaveText('2 photos');
    await expect(section.getByTestId('photo-tile')).toHaveCount(2);
    await expect(page.getByTestId('photo-add')).toHaveCount(0);

    // The viewer: Download, but no Edit caption or Remove photo.
    await section.getByTestId('photo-tile').nth(1).click();
    const viewer = page.getByTestId('photo-viewer');
    await expect(viewer).toHaveAttribute('aria-label', 'Photo 2 of 2');
    const download = viewer.getByRole('link', { name: 'Download' });
    await expect(download).toBeVisible();
    await expect(viewer.getByRole('button', { name: 'Remove photo' })).toHaveCount(0);
    await expect(viewer.getByRole('button', { name: 'Edit caption' })).toHaveCount(0);

    // AC-20: the server names the file; the phone's own file name is never used.
    const downloadEvent = page.waitForEvent('download');
    await download.click();
    const file = await downloadEvent;
    expect(file.suggestedFilename()).toBe(`${filePart(serial)}-${reportDate}-photo-2.jpg`);
    await viewer.getByRole('button', { name: 'Close photo' }).click();
    await expect(viewer).toHaveCount(0);

    // Edit reopens the report (back to in review), and the photos unlock.
    await startEditing(page);
    expect((await reportState(request, reportId)).status).toBe('in_review');
    await expect(page.getByTestId('photo-add')).toBeVisible();
    await expect(section.getByTestId('photo-count')).toHaveText('2 of 10 photos');
    await section.getByTestId('photo-tile').first().click();
    await expect(viewer.getByRole('button', { name: 'Remove photo' })).toBeVisible();
    await expect(viewer.getByRole('button', { name: 'Edit caption' })).toBeVisible();
    await viewer.getByRole('button', { name: 'Close photo' }).click();
    expect(await listPhotoIds(request, reportId)).toEqual([first.id, second.id]);
  });

  test('the 10-photo cap: extra picks are left out, the server refuses the 11th, and Add photos turns off', async ({ page, request }) => {
    const { reportId } = await seedPhotoReport(request, `E2E-Photos-Cap-${Date.now()}`);
    for (let i = 0; i < 9; i++) await addPhotoByApi(request, reportId);
    await openReport(page, reportId);
    const section = page.getByTestId('photo-section');
    await expect(section.getByTestId('photo-count')).toHaveText('9 of 10 photos');

    // Two picked with room for one: only the first goes into the editor (S-07).
    const editor = await pickPhotos(page, [NO_FACE, FRONTAL]);
    await expect(editor.getByText('A report can have 10 photos, so only the first 1 you picked are here.')).toBeVisible();
    await expect(editor.locator('.photo-editor-position')).toHaveText(/Photo 1 of 1$/);
    const save = editor.getByRole('button', { name: 'Save photo' });
    await expect(save).toBeEnabled({ timeout: TIMEOUT.flow });

    // Someone else fills the last place meanwhile: the server refuses this one, and the editor says why.
    await addPhotoByApi(request, reportId);
    await save.click();
    await expect(editor.getByRole('alert').filter({ hasText: TEN_ALREADY })).toBeVisible({ timeout: TIMEOUT.ui });
    await expect(editor.getByRole('button', { name: 'Save photo' })).toBeDisabled();
    await editor.getByRole('button', { name: 'Drop photo' }).click();
    await expect(editor).toHaveCount(0);

    // At 10, Add photos is off with the limit hint (S-03).
    await expect(section.getByTestId('photo-count')).toHaveText('10 of 10 photos');
    await expect(page.getByTestId('photo-add')).toBeDisabled();
    await expect(page.getByText(LIMIT_HINT)).toBeVisible();

    // The API refuses an 11th photo.
    const eleventh = await request.post(`${API_BASE}/reports/${reportId}/photos`, {
      data: readFileSync(NO_FACE),
      headers: { 'Content-Type': 'image/jpeg' },
    });
    expect(eleventh.status()).toBe(409);
    expect((await eleventh.json()).detail).toBe(TEN_ALREADY);
    expect(await listPhotoIds(request, reportId)).toHaveLength(10);
  });

  test('AC-10: the reports list shows a photo count on a report with photos', async ({ page, request }) => {
    const marker = `E2E-Photos-Pill-${Date.now()}`;
    const { reportId } = await seedPhotoReport(request, marker);
    await addPhotoByApi(request, reportId);
    await addPhotoByApi(request, reportId);

    await openReports(page);
    const row = page.locator(`[data-testid="report-row"]:has-text("${marker}")`);
    await expect(row).toHaveCount(1, { timeout: TIMEOUT.ui });
    await expect(row.getByTestId('photo-count-pill')).toHaveText('2 photos');
  });

  test('AC-27a: with the switch off, no Add photos, strip, count or photo words show anywhere', async ({ page, request }) => {
    const marker = `E2E-Photos-Off-${Date.now()}`;
    const { reportId } = await seedPhotoReport(request, marker);
    await addPhotoByApi(request, reportId);
    // The report has a photo; only the switch hides it.
    expect((await okJson<{ photo_count: number }>(await request.get(`${API_BASE}/reports/${reportId}`), 'read report')).photo_count).toBe(1);

    // GET /config answers as the server does, with the switch off.
    const apiOrigin = new URL(API_BASE).origin;
    let configServed!: () => void;
    const served = new Promise<void>((resolve) => {
      configServed = resolve;
    });
    await page.route(
      (url) => url.origin === apiOrigin && url.pathname === '/config',
      async (route) => {
        const response = await route.fetch();
        const body = await response.json();
        await route.fulfill({ response, json: { ...body, report_photos_enabled: false } });
        configServed();
      }
    );

    await openReport(page, reportId);
    await served;
    await expect(page.getByTestId('photo-add')).toHaveCount(0);
    await expect(page.getByTestId('photo-section')).toHaveCount(0);
    await expect(page.getByTestId('photo-tile')).toHaveCount(0);
    await expect(page.getByRole('heading', { name: 'Photos', exact: true })).toHaveCount(0);

    // The delete confirm keeps its old words (no photos named).
    await page.locator('button:has-text("Delete report")').click();
    const confirm = page.getByRole('alertdialog');
    await expect(confirm).toContainText('cannot be undone');
    await expect(confirm).not.toContainText(/photo/i);
    await confirm.getByRole('button', { name: 'Cancel' }).click();

    // No count on the reports list.
    await openReports(page);
    const row = page.locator(`[data-testid="report-row"]:has-text("${marker}")`);
    await expect(row).toHaveCount(1, { timeout: TIMEOUT.ui });
    await expect(row.getByTestId('photo-count-pill')).toHaveCount(0);
  });
});

test.describe('report photos on a phone', { tag: '@phone' }, () => {
  test('AC-01 AC-02 AC-05 AC-07 AC-08: add two photos, see them in the strip and viewer, remove them', async ({ page, request }) => {
    await addViewRemove(page, request, `E2E-Photos-Phone-${Date.now()}`);
  });
});
