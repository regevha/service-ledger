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
// download name, the reminder, the browser that cannot run the face step (no model, too slow, too old), the real
// face model on the SL-161 face photos, the bytes the editor uploads, and the switch that turns photos off.
// Every test makes its own report (a timestamped lab manager marker); the coverage fixture deletes it, and its
// photos go with it.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
// Invented images only (photo-fixtures/LICENSES.md): a drawn lab scene, and the same kind of scene with a
// synthetic face.
const NO_FACE = path.join(__dirname, 'photo-fixtures', 'no_face.jpg');
const FRONTAL = path.join(__dirname, 'photo-fixtures', 'frontal.jpg');
/** One synthetic face each, the SL-161 set: close and frontal, turned, tiny on the far wall, on a monitor. */
const FACE_FIXTURES = ['frontal', 'side', 'small_background', 'screen'] as const;
/**
 * Fixtures the browser detector is known to miss, with why. Each one runs as an expected failure (test.fail), so a
 * miss is on record and a later fix shows up as an unexpected pass. Empty: a run of the YuNet model on the same
 * passes outside the browser found every face (score 0.7 or more), so none is expected to fail.
 */
const BROWSER_MISSES: Partial<Record<(typeof FACE_FIXTURES)[number], string>> = {
  // First real-browser run (CI, 2026-12-14, desktop and phone): the browser marks and blurs a face in screen.jpg,
  // but the server still finds a face after that and blurs it itself (server_blurred true). Likely the browser's
  // shrunk passes (independent review M1). SL-176 (full-size tiles like the server) should fix it; when it does,
  // this expected failure fails and this line must go.
  screen: 'The browser leaves a face in screen.jpg that the server finds and blurs (SL-176, review M1).',
};

// Screen texts (DESIGN.md strings table).
const REMINDER =
  'Photos are seen by everyone who uses ServiceLedger, at every institution. Blur any sample or patient labels, names, badges and screens with personal data before you save.'; // S-01, AC-18
const CANNOT_CHECK = "Photos can't be added from this browser. Open ServiceLedger in a current browser and try again."; // S-20
const LIMIT_HINT = '10 of 10 photos. Remove a photo to add another.'; // S-03
const TEN_ALREADY = 'This report already has 10 photos.'; // S-30, API 409
const REMOVE_CONFIRM = 'Remove this photo from the report?'; // S-60 (start)

/** The face model the browser loads before any photo can be checked (frontend/public/face-detector/). */
const FACE_MODEL = '**/face-detector/face_detection_yunet_2023mar.onnx';

/** A report on a copy of a seeded instrument whose lab manager is `marker`, read by the stub worker and left in review. */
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

const PHOTOS_PATH = /\/reports\/[^/]+\/photos\/?$/;

/**
 * Records the body of every POST /reports/{id}/photos (the JPEG the editor sends) and lets the request through.
 * Two records of the same bytes: Playwright's copy of the intercepted request, and one taken in the page as the app
 * hands the Blob to fetch (Chromium may not pass a Blob body on to an intercepted request). `bodies` prefers the
 * first and falls back to the second.
 */
async function recordUploads(page: Page): Promise<{ count: () => number; bodies: () => Promise<Buffer[]> }> {
  const routed: (Buffer | null)[] = [];
  await page.addInitScript((pattern: string) => {
    const re = new RegExp(pattern);
    const seen: string[] = [];
    (window as unknown as { __photoUploads: string[] }).__photoUploads = seen;
    const original = window.fetch.bind(window);
    window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
      if (init?.method === 'POST' && init.body instanceof Blob && re.test(new URL(url, location.href).pathname)) {
        const bytes = new Uint8Array(await init.body.arrayBuffer());
        let bin = '';
        for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
        seen.push(btoa(bin));
      }
      return original(input, init);
    };
  }, PHOTOS_PATH.source);
  await page.route(
    (url) => PHOTOS_PATH.test(url.pathname),
    async (route) => {
      if (route.request().method() === 'POST') routed.push(route.request().postDataBuffer());
      await route.continue();
    }
  );
  return {
    count: () => routed.length,
    bodies: async () => {
      const inPage = await page.evaluate(() => (window as unknown as { __photoUploads: string[] }).__photoUploads);
      expect(inPage.length, 'the page and the route saw the same uploads').toBe(routed.length);
      return routed.map((b, i) => {
        const fromPage = Buffer.from(inPage[i], 'base64');
        if (b && b.length) expect(b.equals(fromPage), 'the bytes that left the page are the bytes the app sent').toBe(true);
        return b && b.length ? b : fromPage;
      });
    },
  };
}

/** Width and height from a JPEG's frame header (SOFn), without decoding it. */
function jpegSize(buf: Buffer): { width: number; height: number } {
  expect(buf[0] === 0xff && buf[1] === 0xd8, 'a JPEG').toBe(true);
  let i = 2;
  while (i + 9 < buf.length) {
    if (buf[i] !== 0xff) throw new Error(`JPEG: no marker at byte ${i}`);
    const marker = buf[i + 1];
    if (marker === 0xff) {
      i += 1; // fill byte
      continue;
    }
    const length = buf.readUInt16BE(i + 2);
    // SOF0 to SOF15, except DHT (C4), JPG (C8) and DAC (CC).
    if (marker >= 0xc0 && marker <= 0xcf && marker !== 0xc4 && marker !== 0xc8 && marker !== 0xcc) {
      return { height: buf.readUInt16BE(i + 5), width: buf.readUInt16BE(i + 7) };
    }
    i += 2 + length;
  }
  throw new Error('JPEG: no frame header');
}

type Region = { x: number; y: number; width: number; height: number };

/** The mean difference (0 to 255, over R, G and B) between two JPEGs of the same size in one region, decoded by the page. */
async function regionDifference(page: Page, a: Buffer, b: Buffer, region: Region): Promise<number> {
  return page.evaluate(
    async ({ a, b, region }) => {
      const pixels = async (b64: string) => {
        const bin = atob(b64);
        const bytes = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
        const bitmap = await createImageBitmap(new Blob([bytes], { type: 'image/jpeg' }));
        const canvas = document.createElement('canvas');
        canvas.width = bitmap.width;
        canvas.height = bitmap.height;
        const ctx = canvas.getContext('2d')!;
        ctx.drawImage(bitmap, 0, 0);
        bitmap.close();
        return ctx.getImageData(region.x, region.y, region.width, region.height).data;
      };
      const [p, q] = await Promise.all([pixels(a), pixels(b)]);
      let sum = 0;
      for (let i = 0; i < p.length; i += 4) sum += Math.abs(p[i] - q[i]) + Math.abs(p[i + 1] - q[i + 1]) + Math.abs(p[i + 2] - q[i + 2]);
      return sum / 3 / (p.length / 4);
    },
    { a: a.toString('base64'), b: b.toString('base64'), region }
  );
}

/**
 * AC-11, AC-11b, AC-15: one face fixture through the real picker, the real face model and the real API. The preview
 * marks at least one face the browser found, and the stored photo says the server found nothing left to blur
 * (`server_blurred: false`), so the browser blurred the face before the photo left it.
 */
async function browserBlursFace(page: Page, request: APIRequestContext, fixture: (typeof FACE_FIXTURES)[number]): Promise<void> {
  const { reportId } = await seedPhotoReport(request, `E2E-Photos-Face-${fixture}-${Date.now()}`);
  await openReport(page, reportId);
  const editor = await pickPhotos(page, [path.join(__dirname, 'photo-fixtures', `${fixture}.jpg`)]);
  await expect(editor.locator('.photo-editor-position')).toHaveText(/Photo 1 of 1$/);
  await expect(editor.getByRole('button', { name: 'Save photo' })).toBeEnabled({ timeout: TIMEOUT.flow });
  await expect(editor.locator('.photo-mark-auto').first(), `the browser marks the face in ${fixture}.jpg`).toBeVisible();
  await expect(editor.locator('.photo-editor-status')).toContainText(/\d+ faces? blurred\./);
  await editor.getByRole('button', { name: 'Save photo' }).click();
  await expect(editor).toHaveCount(0, { timeout: TIMEOUT.flow });

  const photos = await okJson<{ id: string; server_blurred: boolean }[]>(await request.get(`${API_BASE}/reports/${reportId}/photos`), 'list photos');
  expect(photos).toHaveLength(1);
  expect(photos[0].server_blurred, `the server still found a face in ${fixture}.jpg after the browser's blur`).toBe(false);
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

  test('AC-11a: when the face check runs out of time, the photo is not uploaded and the one line shows', async ({ page, request }) => {
    // The editor gives the face step CHECK_TIMEOUT_MS (60 s, photoEdit.ts) through setTimeout. The page's clock is
    // Playwright's, so the 60 s pass at once: the model request is held with no answer, then the clock jumps.
    const CHECK_TIMEOUT_MS = 60_000;
    await page.clock.install();
    let modelAsked!: () => void;
    const asked = new Promise<void>((resolve) => {
      modelAsked = resolve;
    });
    await page.route(FACE_MODEL, () => {
      modelAsked(); // and never answered
    });
    const uploads = await recordUploads(page);
    const { reportId } = await seedPhotoReport(request, `E2E-Photos-Timeout-${Date.now()}`);
    await openReport(page, reportId);

    const editor = await pickPhotos(page, [NO_FACE]);
    // Add photos asks for the model; the editor's timer starts when it opens (an effect of the pick, so it has run
    // once the editor shows). Both have happened now.
    await asked;
    const save = editor.getByRole('button', { name: 'Save photo' });
    await expect(save).toBeDisabled();
    await expect(editor.getByRole('alert').filter({ hasText: CANNOT_CHECK })).toHaveCount(0);

    await page.clock.fastForward(CHECK_TIMEOUT_MS);
    await expect(editor.getByRole('alert').filter({ hasText: CANNOT_CHECK })).toBeVisible({ timeout: TIMEOUT.ui });
    await expect(save).toBeDisabled();
    await expect(editor.locator('.photo-editor-canvas')).toHaveCount(0);
    await editor.getByRole('button', { name: 'Drop photo' }).click();
    await expect(editor).toHaveCount(0);

    expect(uploads.count(), 'no photo was sent').toBe(0);
    expect(await listPhotoIds(request, reportId)).toEqual([]);
    await page.unrouteAll({ behavior: 'ignoreErrors' });
  });

  test('AC-11 AC-17: the editor sends only the edited picture: cropped to the crop, with the blur box blurred', async ({ page, request }) => {
    const uploads = await recordUploads(page);
    const { reportId } = await seedPhotoReport(request, `E2E-Photos-Sent-${Date.now()}`);
    await openReport(page, reportId);
    const original = readFileSync(NO_FACE); // no face, so only the person's edits change the picture
    const size = jpegSize(original);
    expect(size).toEqual({ width: 1600, height: 1200 }); // under the 2000 px shrink limit: the editor keeps this size

    const editor = await pickPhotos(page, [NO_FACE, NO_FACE]);
    const save = editor.getByRole('button', { name: 'Save photo' });

    // Photo 1: crop 5 steps narrower and 5 steps shorter (one Shift+arrow step is 2% of the photo, DESIGN.md 2.6).
    await expect(editor.locator('.photo-editor-position')).toHaveText(/Photo 1 of 2$/);
    await expect(save).toBeEnabled({ timeout: TIMEOUT.flow });
    await editor.getByRole('button', { name: 'Crop', exact: true }).click();
    const frame = editor.getByRole('group', { name: /^Crop frame/ });
    for (let k = 0; k < 5; k++) await frame.press('Shift+ArrowLeft');
    for (let k = 0; k < 5; k++) await frame.press('Shift+ArrowUp');
    await frame.press('Enter');
    await expect(editor.getByRole('button', { name: 'Reset crop' })).toBeVisible();
    const cropped = { width: size.width - 5 * Math.round(size.width * 0.02), height: size.height - 5 * Math.round(size.height * 0.02) };
    await save.click();

    // Photo 2: one blur box from the keyboard; it starts as the middle quarter of the photo (photoEdit.middleQuarter).
    await expect(editor.locator('.photo-editor-position')).toHaveText(/Photo 2 of 2$/, { timeout: TIMEOUT.flow });
    await expect(save).toBeEnabled({ timeout: TIMEOUT.flow });
    await editor.getByRole('button', { name: 'Blur an area' }).click();
    await editor.getByRole('button', { name: 'Add a blur box' }).click();
    await editor.getByRole('group', { name: /^New blur box/ }).press('Enter');
    await expect(editor.locator('.photo-editor-status')).toContainText('1 area blurred by you.');
    await save.click();
    await expect(editor).toHaveCount(0, { timeout: TIMEOUT.flow });

    const [sentCrop, sentBlur] = await uploads.bodies();
    expect(uploads.count()).toBe(2);
    // The crop: new bytes, and the size of the crop, not of the original.
    expect(sentCrop.equals(original), 'the cropped photo is not the original file').toBe(false);
    expect(jpegSize(sentCrop)).toEqual(cropped);

    // The blur box: same size, the box's area changed a lot, the rest only by re-encoding.
    expect(sentBlur.equals(original), 'the blurred photo is not the original file').toBe(false);
    expect(jpegSize(sentBlur)).toEqual(size);
    const box = { x: size.width / 4, y: size.height / 4, width: size.width / 2, height: size.height / 2 };
    const inside = await regionDifference(page, original, sentBlur, {
      x: box.x + box.width / 10,
      y: box.y + box.height / 10,
      width: (box.width * 8) / 10,
      height: (box.height * 8) / 10,
    });
    const outside = await regionDifference(page, original, sentBlur, { x: 0, y: 0, width: box.x - 20, height: box.y - 20 });
    expect(inside, `inside the box differs (${inside.toFixed(1)}), outside barely (${outside.toFixed(1)})`).toBeGreaterThan(6);
    expect(outside).toBeLessThan(4);
    expect(inside).toBeGreaterThan(outside * 4);
    expect(await listPhotoIds(request, reportId)).toHaveLength(2);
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

  test('AC-05 AC-07: the viewer edits a caption, and says what failed: the list, a thumbnail, the photo, a caption or a remove', async ({ page, request }) => {
    const { reportId } = await seedPhotoReport(request, `E2E-Photos-Viewer-${Date.now()}`);
    const first = await addPhotoByApi(request, reportId);
    const second = await addPhotoByApi(request, reportId);
    const photoUrl = (id: string, what: 'file' | 'thumbnail') => (url: URL) => url.pathname.endsWith(`/report-photos/${id}/${what}`);

    // S-50: the photo list fails until the test lets it through; Try again loads it. (A flag, not a count: the
    // dev build's React StrictMode asks for the list twice on mount.)
    let failList = true;
    await page.route(
      (url) => url.pathname.endsWith(`/reports/${reportId}/photos`),
      async (route: Route) => {
        if (route.request().method() === 'GET' && failList) {
          await route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ detail: 'List failed in this test' }) });
        } else await route.fallback();
      }
    );
    // S-51: the first photo's thumbnail does not load.
    await page.route(photoUrl(first.id, 'thumbnail'), (route: Route) => route.abort('failed'));
    await openReport(page, reportId);
    const section = page.getByTestId('photo-section');
    const listFailed = section.getByRole('alert');
    await expect(listFailed).toContainText('Photos could not be loaded.', { timeout: TIMEOUT.ui });
    failList = false;
    await listFailed.getByRole('button', { name: 'Try again' }).click();
    const tiles = section.getByTestId('photo-tile');
    await expect(tiles).toHaveCount(2, { timeout: TIMEOUT.ui });
    await expect(tiles.nth(0)).toContainText('Photo not available', { timeout: TIMEOUT.ui });

    // S-53: the full photo fails until the test lets it through; Try again shows it.
    let failFile = true;
    await page.route(photoUrl(first.id, 'file'), async (route: Route) => {
      if (failFile) await route.abort('failed');
      else await route.fallback();
    });
    await tiles.nth(0).click();
    const viewer = page.getByTestId('photo-viewer');
    const photoFailed = viewer.locator('.photo-viewer-failed');
    await expect(photoFailed).toContainText('This photo could not be loaded.', { timeout: TIMEOUT.ui });
    failFile = false;
    await photoFailed.getByRole('button', { name: 'Try again' }).click();
    await expect(viewer.locator('.photo-viewer-img.is-loaded')).toHaveCount(1, { timeout: TIMEOUT.ui });

    // Edit caption: the input takes focus; Escape leaves the edit (not the viewer) and focus goes back to Edit caption.
    const editCaption = viewer.getByRole('button', { name: 'Edit caption' });
    await editCaption.click();
    const captionInput = viewer.getByLabel('Caption (optional)');
    await expect(captionInput).toBeFocused();
    await captionInput.fill('Not this one');
    await page.keyboard.press('Escape');
    await expect(captionInput).toHaveCount(0);
    await expect(viewer).toBeVisible();
    await expect(editCaption).toBeFocused();

    // S-66: the server refuses the caption; the edit stays open with the line, and Cancel leaves it.
    const onePhoto = (url: URL) => url.pathname.endsWith(`/reports/${reportId}/photos/${first.id}`);
    const refuse = async (route: Route) => {
      const method = route.request().method();
      if (method === 'PATCH' || method === 'DELETE') {
        await route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ detail: 'Refused in this test' }) });
      } else await route.fallback();
    };
    await page.route(onePhoto, refuse);
    await editCaption.click();
    await captionInput.fill('Lamp housing');
    await viewer.getByRole('button', { name: 'Save caption' }).click();
    await expect(viewer.getByRole('alert')).toHaveText('The caption could not be saved. Try again.');
    await viewer.getByRole('button', { name: 'Cancel' }).click();
    await expect(captionInput).toHaveCount(0);

    // S-62: the server refuses the remove; the confirm stays with the line, and Escape closes the confirm only.
    await viewer.getByRole('button', { name: 'Remove photo' }).click();
    const confirm = viewer.getByRole('alertdialog');
    await confirm.getByRole('button', { name: 'Remove photo' }).click();
    await expect(confirm.getByRole('alert')).toHaveText('The photo could not be removed. Try again.');
    await page.keyboard.press('Escape');
    await expect(confirm).toHaveCount(0);
    await expect(viewer).toBeVisible();
    await expect(viewer.getByRole('button', { name: 'Remove photo' })).toBeFocused();
    expect(await listPhotoIds(request, reportId)).toEqual([first.id, second.id]);

    // S-65: the caption saved with Enter shows in the viewer and, after Close, on the tile.
    await page.unroute(onePhoto, refuse);
    await editCaption.click();
    await captionInput.fill('Lamp housing');
    await captionInput.press('Enter');
    await expect(viewer.locator('.photo-viewer-status')).toHaveText('Caption saved');
    await expect(viewer.locator('.photo-viewer-caption')).toHaveText('Lamp housing');
    await expect(editCaption).toBeFocused();

    // Tab stays inside the viewer, both ways: more presses each way than it has controls, so focus wraps at both ends.
    for (const key of ['Tab', 'Shift+Tab']) {
      for (let k = 0; k < 8; k++) {
        await page.keyboard.press(key);
        expect(await viewer.evaluate((el) => el.contains(document.activeElement)), `${key} press ${k + 1} stays in the viewer`).toBe(true);
      }
    }
    // The wrap itself: Tab on the last control goes to the first (Download), Shift+Tab on the first to the last.
    const download = viewer.getByRole('link', { name: 'Download' });
    const removeButton = viewer.getByRole('button', { name: 'Remove photo' });
    await removeButton.focus();
    await page.keyboard.press('Tab');
    await expect(download).toBeFocused();
    await page.keyboard.press('Shift+Tab');
    await expect(removeButton).toBeFocused();

    // Escape closes the viewer; the tile has the new caption.
    await page.keyboard.press('Escape');
    await expect(viewer).toHaveCount(0);
    await expect(tiles.nth(0)).toContainText('Lamp housing');
    const saved = await okJson<{ id: string; caption: string | null }[]>(await request.get(`${API_BASE}/reports/${reportId}/photos`), 'list photos');
    expect(saved.map((p) => p.caption)).toEqual(['Lamp housing', null]);

    // The browser's Back button closes the viewer and stays on the report page.
    await tiles.nth(1).click();
    await expect(viewer).toHaveAttribute('aria-label', 'Photo 2 of 2');
    await page.goBack();
    await expect(viewer).toHaveCount(0);
    await expect(page.getByTestId('field-list')).toBeVisible();
  });

  test('the editor steps through a batch, asks before closing with unsaved photos, and retries a save the server refused', async ({ page, request }) => {
    const { reportId } = await seedPhotoReport(request, `E2E-Photos-Editor-${Date.now()}`);
    await openReport(page, reportId);
    const editor = await pickPhotos(page, [NO_FACE, NO_FACE]);
    const save = editor.getByRole('button', { name: 'Save photo' });
    const position = editor.locator('.photo-editor-position');
    await expect(position).toHaveText(/Photo 1 of 2$/);
    await expect(save).toBeEnabled({ timeout: TIMEOUT.flow });

    // Previous and Next, and the tray.
    await editor.getByRole('button', { name: 'Next photo' }).click();
    await expect(position).toHaveText(/Photo 2 of 2$/);
    await editor.getByRole('button', { name: 'Previous photo' }).click();
    await expect(position).toHaveText(/Photo 1 of 2$/);
    const tray = editor.getByRole('list', { name: 'Photos in this batch' }).getByRole('button');
    await expect(tray).toHaveCount(2);
    await tray.nth(1).click();
    await expect(position).toHaveText(/Photo 2 of 2$/);
    await tray.nth(0).click();
    await expect(position).toHaveText(/Photo 1 of 2$/);
    await expect(save).toBeEnabled({ timeout: TIMEOUT.flow });

    // Hide and show the marks; a blur box added and undone; Crop entered and cancelled.
    await editor.getByRole('button', { name: 'Hide marks' }).click();
    await editor.getByRole('button', { name: 'Show marks' }).click();
    await editor.getByRole('button', { name: 'Blur an area' }).click();
    await editor.getByRole('button', { name: 'Add a blur box' }).click();
    await editor.getByRole('group', { name: /^New blur box/ }).press('Enter');
    await expect(editor.locator('.photo-editor-status')).toContainText('1 area blurred by you.');
    const undo = editor.getByRole('button', { name: 'Undo' });
    await expect(undo).toBeEnabled();
    await undo.click();
    await expect(undo).toBeDisabled();
    await editor.getByRole('button', { name: 'Blur an area' }).click();
    await editor.getByRole('button', { name: 'Crop', exact: true }).click();
    await expect(editor.getByRole('button', { name: 'Apply crop' })).toBeVisible();
    await editor.getByRole('button', { name: 'Cancel', exact: true }).click();
    await expect(editor.getByRole('button', { name: 'Apply crop' })).toHaveCount(0);

    // Close with two photos unsaved asks first; Keep editing and Escape both keep the editor open.
    const closeEditor = editor.getByRole('button', { name: 'Close', exact: true });
    await closeEditor.click();
    const ask = page.getByRole('alertdialog', { name: 'Close without saving?' });
    await expect(ask).toContainText('2 photos are not saved yet.');
    await ask.getByRole('button', { name: 'Keep editing' }).click();
    await expect(ask).toHaveCount(0);
    await expect(closeEditor).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(ask).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(ask).toHaveCount(0);
    await expect(editor).toBeVisible();

    // The server refuses the first save; Try again saves it. The caption is refused too, so the photo is saved without it.
    let posts = 0;
    let patches = 0;
    await page.route(
      (url) => new RegExp(`/reports/${reportId}/photos(/[^/]+)?/?$`).test(url.pathname),
      async (route: Route) => {
        const method = route.request().method();
        if (method === 'POST' && posts++ === 0) {
          await route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ detail: 'Refused in this test' }) });
        } else if (method === 'PATCH') {
          patches++;
          await route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ detail: 'Refused in this test' }) });
        } else await route.fallback();
      }
    );
    await editor.getByLabel('Caption (optional)').fill('Lamp housing');
    await save.click();
    const failure = editor.locator('.photo-editor-error');
    await expect(failure).toContainText('Refused in this test', { timeout: TIMEOUT.flow });
    expect(await listPhotoIds(request, reportId)).toEqual([]);
    await failure.getByRole('button', { name: 'Try again' }).click();
    const notice = editor.locator('.photo-editor-notice');
    await expect(notice).toContainText('The photo was saved without its caption.', { timeout: TIMEOUT.flow });
    expect(patches).toBe(1);
    await notice.getByRole('button', { name: 'OK' }).click();
    await expect(notice).toHaveCount(0);

    // Photo 2 is dropped: every photo is saved or dropped, so the editor closes.
    await expect(position).toHaveText(/Photo 2 of 2$/, { timeout: TIMEOUT.flow });
    await editor.getByRole('button', { name: 'Drop photo' }).click();
    await expect(editor).toHaveCount(0, { timeout: TIMEOUT.flow });
    const saved = await okJson<{ caption: string | null }[]>(await request.get(`${API_BASE}/reports/${reportId}/photos`), 'list photos');
    expect(saved.map((p) => p.caption)).toEqual([null]);
    await expect(page.getByTestId('photo-section').getByTestId('photo-count')).toHaveText('1 of 10 photos');

    // One more pick, closed without saving: nothing is added.
    const again = await pickPhotos(page, [NO_FACE]);
    await again.getByRole('button', { name: 'Close', exact: true }).click();
    const askAgain = page.getByRole('alertdialog', { name: 'Close without saving?' });
    await expect(askAgain).toContainText('1 photo is not saved yet.');
    await askAgain.getByRole('button', { name: 'Close without saving' }).click();
    await expect(again).toHaveCount(0);
    expect(await listPhotoIds(request, reportId)).toHaveLength(1);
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

  test('AC-10: the instrument page shows the whole photo count pill beside the status (issue #535)', async ({ page, request }) => {
    const marker = `E2E-Photos-History-${Date.now()}`;
    const { reportId } = await seedPhotoReport(request, marker);
    await addPhotoByApi(request, reportId);
    await okJson(await request.post(`${API_BASE}/reports/${reportId}/finalize`), 'finalize');

    await openReport(page, reportId);
    await page.locator('button:has-text("View instrument: LSRFortessa")').click();
    const row = page.locator('.instrument-report-row-body', { hasText: marker });
    const pill = row.getByTestId('photo-count-pill');
    await expect(pill).toHaveText('1 photo', { timeout: TIMEOUT.ui });
    await expect(row.locator('.status-pill.status-finalized')).toBeVisible();
    // The table clips what runs past its edge (overflow: hidden), so the pill must sit wholly inside it.
    const [pillBox, tableBox] = await Promise.all([pill.boundingBox(), page.locator('.instrument-report-table').boundingBox()]);
    expect(pillBox!.x + pillBox!.width, 'the photo count pill ends inside the table').toBeLessThanOrEqual(tableBox!.x + tableBox!.width - 1);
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

    // The checks above the delete confirm ran right after /config was served, when the app might not have applied
    // the answer yet (an unknown switch hides photos too). Back on the report page in the same document (a hash
    // change keeps the stored answer), the switch is known: still nothing of photos.
    await page.goto(`/#/reports/${reportId}`);
    await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.ui });
    await expect(page.getByTestId('photo-add')).toHaveCount(0);
    await expect(page.getByTestId('photo-section')).toHaveCount(0);
    await expect(page.getByTestId('photo-tile')).toHaveCount(0);
    await expect(page.getByRole('heading', { name: 'Photos', exact: true })).toHaveCount(0);
  });

  for (const fixture of FACE_FIXTURES) {
    test(`AC-11 AC-11b AC-15: the browser finds and blurs the face in ${fixture}.jpg before upload`, async ({ page, request }) => {
      test.fail(fixture in BROWSER_MISSES, BROWSER_MISSES[fixture]);
      await browserBlursFace(page, request, fixture);
    });
  }
});

test.describe('report photos on a phone', { tag: '@phone' }, () => {
  test('AC-01 AC-02 AC-05 AC-07 AC-08: add two photos, see them in the strip and viewer, remove them', async ({ page, request }) => {
    await addViewRemove(page, request, `E2E-Photos-Phone-${Date.now()}`);
  });

  for (const fixture of FACE_FIXTURES) {
    test(`AC-11 AC-11b AC-15: the browser finds and blurs the face in ${fixture}.jpg before upload`, async ({ page, request }) => {
      test.fail(fixture in BROWSER_MISSES, BROWSER_MISSES[fixture]);
      await browserBlursFace(page, request, fixture);
    });
  }
});
