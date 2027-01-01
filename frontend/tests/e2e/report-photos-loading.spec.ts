import path from 'node:path';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { APIRequestContext, Page } from '@playwright/test';
import { test, expect } from './coverage';
import { API_BASE, okJson, seedReport } from './helpers/api';
import { TIMEOUT } from './timeouts';

// Report photos (docs/features/report-photos), from the test review's suggestions:
// - AC-23 and AC-19: a large photo with camera metadata (GPS, camera make) leaves the browser at most 2000 px on its
//   long side and with no metadata, and the server stores it the same way.
// - AC-25: the report page loads thumbnails only; a full photo loads only when it is opened in the viewer.
// Every picture is drawn in the test (no person, no label); the face-free scene comes from photo-fixtures/.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const NO_FACE = path.join(__dirname, 'photo-fixtures', 'no_face.jpg');

/** A report on a seeded instrument, read by the stub worker and left in review. */
async function seedPhotoReport(request: APIRequestContext, marker: string): Promise<string> {
  const { reportId } = await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker });
  return reportId;
}

async function addPhotoByApi(request: APIRequestContext, reportId: string): Promise<string> {
  const photo = await okJson<{ id: string }>(
    await request.post(`${API_BASE}/reports/${reportId}/photos`, { data: readFileSync(NO_FACE), headers: { 'Content-Type': 'image/jpeg' } }),
    'add photo'
  );
  return photo.id;
}

/** Width and height from a JPEG's frame header (SOFn), without decoding it. */
function jpegSize(buf: Buffer): { width: number; height: number } {
  expect(buf[0] === 0xff && buf[1] === 0xd8, 'a JPEG').toBe(true);
  let i = 2;
  while (i + 9 < buf.length) {
    if (buf[i] !== 0xff) throw new Error(`JPEG: no marker at byte ${i}`);
    const marker = buf[i + 1];
    if (marker === 0xff) {
      i += 1;
      continue;
    }
    if (marker >= 0xc0 && marker <= 0xcf && marker !== 0xc4 && marker !== 0xc8 && marker !== 0xcc) {
      return { height: buf.readUInt16BE(i + 5), width: buf.readUInt16BE(i + 7) };
    }
    i += 2 + buf.readUInt16BE(i + 2);
  }
  throw new Error('JPEG: no frame header');
}

/** The APPn segments (0xE0 to 0xEF) before the image data, as [marker, first bytes of the segment]. */
function appSegments(buf: Buffer): { marker: number; head: string }[] {
  const found: { marker: number; head: string }[] = [];
  let i = 2;
  while (i + 4 < buf.length && buf[i] === 0xff) {
    const marker = buf[i + 1];
    if (marker === 0xda) break; // start of scan: no more headers
    const length = buf.readUInt16BE(i + 2);
    if (marker >= 0xe0 && marker <= 0xef) found.push({ marker, head: buf.subarray(i + 4, i + 4 + 6).toString('latin1') });
    i += 2 + length;
  }
  return found;
}

const CAMERA = 'TestCam E2E';

/**
 * An EXIF APP1 segment holding a camera make and a GPS position (N 32° 5' 7"), little-endian TIFF: IFD0 with Make
 * and the GPS pointer, then the GPS IFD with GPSLatitudeRef and GPSLatitude.
 */
function exifWithGps(): Buffer {
  const make = Buffer.from(`${CAMERA}\0`, 'latin1');
  const ifd0At = 8;
  const ifd0Size = 2 + 2 * 12 + 4;
  const makeAt = ifd0At + ifd0Size;
  const gpsAt = makeAt + make.length + (make.length % 2);
  const gpsSize = 2 + 2 * 12 + 4;
  const latAt = gpsAt + gpsSize;
  const tiff = Buffer.alloc(latAt + 24);
  tiff.write('II', 0, 'latin1');
  tiff.writeUInt16LE(42, 2);
  tiff.writeUInt32LE(ifd0At, 4);
  // IFD0: Make (0x010F, ASCII) and the GPS IFD pointer (0x8825, LONG).
  tiff.writeUInt16LE(2, ifd0At);
  tiff.writeUInt16LE(0x010f, ifd0At + 2);
  tiff.writeUInt16LE(2, ifd0At + 4);
  tiff.writeUInt32LE(make.length, ifd0At + 6);
  tiff.writeUInt32LE(makeAt, ifd0At + 10);
  tiff.writeUInt16LE(0x8825, ifd0At + 14);
  tiff.writeUInt16LE(4, ifd0At + 16);
  tiff.writeUInt32LE(1, ifd0At + 18);
  tiff.writeUInt32LE(gpsAt, ifd0At + 22);
  tiff.writeUInt32LE(0, ifd0At + 26); // no next IFD
  make.copy(tiff, makeAt);
  // GPS IFD: GPSLatitudeRef (0x0001, ASCII "N") and GPSLatitude (0x0002, three RATIONALs).
  tiff.writeUInt16LE(2, gpsAt);
  tiff.writeUInt16LE(0x0001, gpsAt + 2);
  tiff.writeUInt16LE(2, gpsAt + 4);
  tiff.writeUInt32LE(2, gpsAt + 6);
  tiff.write('N\0', gpsAt + 10, 'latin1');
  tiff.writeUInt16LE(0x0002, gpsAt + 14);
  tiff.writeUInt16LE(5, gpsAt + 16);
  tiff.writeUInt32LE(3, gpsAt + 18);
  tiff.writeUInt32LE(latAt, gpsAt + 22);
  tiff.writeUInt32LE(0, gpsAt + 26);
  [32, 5, 7].forEach((n, k) => {
    tiff.writeUInt32LE(n, latAt + k * 8);
    tiff.writeUInt32LE(1, latAt + k * 8 + 4);
  });
  const body = Buffer.concat([Buffer.from('Exif\0\0', 'latin1'), tiff]);
  const head = Buffer.alloc(4);
  head.writeUInt16BE(0xffe1, 0);
  head.writeUInt16BE(body.length + 2, 2);
  return Buffer.concat([head, body]);
}

/** A 3000 x 2250 JPEG drawn by the page (a plain gradient and shapes, no face), with exifWithGps() after its SOI. */
async function largePhotoWithGps(page: Page): Promise<Buffer> {
  const base64 = await page.evaluate(() => {
    const c = document.createElement('canvas');
    c.width = 3000;
    c.height = 2250;
    const g = c.getContext('2d')!;
    const grad = g.createLinearGradient(0, 0, 3000, 2250);
    grad.addColorStop(0, '#3a6ea5');
    grad.addColorStop(1, '#c9d6df');
    g.fillStyle = grad;
    g.fillRect(0, 0, 3000, 2250);
    g.fillStyle = '#444';
    g.fillRect(600, 700, 1800, 900); // an instrument-like box
    return c.toDataURL('image/jpeg', 0.85).split(',')[1];
  });
  const plain = Buffer.from(base64, 'base64');
  return Buffer.concat([plain.subarray(0, 2), exifWithGps(), plain.subarray(2)]);
}

/** Records every Blob the app hands to fetch for POST /reports/{id}/photos (the bytes that leave the page). */
async function recordUploadsInPage(page: Page): Promise<() => Promise<Buffer[]>> {
  await page.addInitScript(() => {
    const seen: string[] = [];
    (window as unknown as { __photoUploads: string[] }).__photoUploads = seen;
    const original = window.fetch.bind(window);
    window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
      if (init?.method === 'POST' && init.body instanceof Blob && /\/reports\/[^/]+\/photos\/?$/.test(new URL(url, location.href).pathname)) {
        const bytes = new Uint8Array(await init.body.arrayBuffer());
        let bin = '';
        for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
        seen.push(btoa(bin));
      }
      return original(input, init);
    };
  });
  return async () => {
    const seen = await page.evaluate(() => (window as unknown as { __photoUploads: string[] }).__photoUploads);
    return seen.map((b) => Buffer.from(b, 'base64'));
  };
}

test.describe('report photos: size, metadata and loading', () => {
  test('AC-19 AC-23: a 3000 px photo with GPS leaves the browser at 2000 px with no metadata, and is stored so', async ({ page, request }) => {
    const uploads = await recordUploadsInPage(page);
    const reportId = await seedPhotoReport(request, `E2E-Photos-Size-${Date.now()}`);
    await page.goto(`/#/reports/${reportId}`);
    await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.ui });

    const original = await largePhotoWithGps(page);
    // The test picture really carries what must be removed.
    expect(jpegSize(original)).toEqual({ width: 3000, height: 2250 });
    expect(appSegments(original).some((s) => s.marker === 0xe1 && s.head.startsWith('Exif'))).toBe(true);
    expect(original.includes(Buffer.from(CAMERA, 'latin1'))).toBe(true);

    const chooser = page.waitForEvent('filechooser');
    await page.getByTestId('photo-add').click();
    await (await chooser).setFiles({ name: 'large-with-gps.jpg', mimeType: 'image/jpeg', buffer: original });
    const editor = page.getByTestId('photo-editor');
    await expect(editor).toBeVisible({ timeout: TIMEOUT.ui });
    const save = editor.getByRole('button', { name: 'Save photo' });
    await expect(save).toBeEnabled({ timeout: TIMEOUT.flow }); // waits for the face model and the check
    await save.click();
    await expect(editor).toHaveCount(0, { timeout: TIMEOUT.flow });

    // What left the browser: shrunk to 2000 px on the long side, and no EXIF or other metadata segment.
    const sent = await uploads();
    expect(sent).toHaveLength(1);
    expect(jpegSize(sent[0])).toEqual({ width: 2000, height: 1500 });
    expect(appSegments(sent[0]).filter((s) => s.marker === 0xe1)).toEqual([]);
    expect(sent[0].includes(Buffer.from(CAMERA, 'latin1'))).toBe(false);

    // What the server stored: the same size, and no metadata either.
    const photos = await okJson<{ id: string; width: number; height: number }[]>(
      await request.get(`${API_BASE}/reports/${reportId}/photos`),
      'list photos'
    );
    expect(photos.map((p) => [p.width, p.height])).toEqual([[2000, 1500]]);
    const stored = Buffer.from(await (await request.get(`${API_BASE}/report-photos/${photos[0].id}/file`)).body());
    expect(jpegSize(stored)).toEqual({ width: 2000, height: 1500 });
    expect(appSegments(stored).filter((s) => s.marker === 0xe1)).toEqual([]);
    expect(stored.includes(Buffer.from(CAMERA, 'latin1'))).toBe(false);
  });

  test('AC-25: the report page loads thumbnails only, and a full photo only when it is opened', async ({ page, request }) => {
    const reportId = await seedPhotoReport(request, `E2E-Photos-Thumbs-${Date.now()}`);
    const ids = [await addPhotoByApi(request, reportId), await addPhotoByApi(request, reportId)];

    const loaded: { id: string; kind: string }[] = [];
    page.on('request', (r) => {
      const m = new URL(r.url()).pathname.match(/\/report-photos\/([^/]+)\/(file|thumbnail)$/);
      if (m) loaded.push({ id: m[1], kind: m[2] });
    });
    const thumbsDone = Promise.all(
      ids.map((id) => page.waitForResponse((r) => r.url().endsWith(`/report-photos/${id}/thumbnail`) && r.ok(), { timeout: TIMEOUT.ui }))
    );
    await page.goto(`/#/reports/${reportId}`);
    await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.ui });
    const tiles = page.getByTestId('photo-tile');
    await expect(tiles).toHaveCount(2);
    await thumbsDone;
    expect(loaded.filter((l) => l.kind === 'file'), 'no full photo before one is opened').toEqual([]);
    expect(new Set(loaded.filter((l) => l.kind === 'thumbnail').map((l) => l.id))).toEqual(new Set(ids));

    // Opening the first photo loads that one full photo, and no other.
    const fileDone = page.waitForResponse((r) => r.url().endsWith(`/report-photos/${ids[0]}/file`) && r.ok(), { timeout: TIMEOUT.ui });
    await tiles.nth(0).click();
    const viewer = page.getByTestId('photo-viewer');
    await expect(viewer.locator('.photo-viewer-img.is-loaded')).toBeVisible({ timeout: TIMEOUT.ui });
    await fileDone;
    expect(loaded.filter((l) => l.kind === 'file').map((l) => l.id)).toEqual([ids[0]]);
  });
});
