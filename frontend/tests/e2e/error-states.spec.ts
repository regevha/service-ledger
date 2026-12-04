import { test, expect } from './coverage';
import { uniqueFixture } from './unique-upload';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { TIMEOUT } from './timeouts';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

// Every step's failure state (§9): a network-level failure (backend
// unreachable) and a backend-returned error (classification failing) each
// need to land on the same '[data-testid="intake-error"]' + Start over / Try again UI, per
// App.tsx's Phase union — not a raw crash or a silently stuck spinner.

const FIXTURE = path.join(__dirname, 'fixtures', 'synthetic-confident-scan.pdf');

test('an unreachable backend surfaces a clear connection error', async ({ page }) => {
  await page.route('**/reports', (route) => {
    if (route.request().method() === 'POST') return route.abort('connectionrefused');
    return route.continue();
  });

  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  await page.locator('input[type="file"]').setInputFiles(uniqueFixture(FIXTURE));
  await page.click('button:has-text("Upload & classify")');

  await expect(page.locator('[data-testid="intake-error"]')).toBeVisible({ timeout: TIMEOUT.ui });
  await expect(page.locator('[data-testid="intake-error"]')).toContainText('Cannot reach the server');
  await expect(page.locator('button:has-text("Start over")')).toBeVisible();
  await expect(page.locator('button:has-text("Try again")')).toBeVisible();
});

test('a failed classification surfaces the backend error and Try again re-attempts it', async ({ page }) => {
  let classifyAttempts = 0;
  await page.route('**/attachments/*/classify', (route) => {
    classifyAttempts += 1;
    return route.fulfill({ status: 502, contentType: 'application/json', body: JSON.stringify({ detail: 'Simulated classification failure' }) });
  });

  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  await page.locator('input[type="file"]').setInputFiles(uniqueFixture(FIXTURE));
  await page.click('button:has-text("Upload & classify")');

  await expect(page.locator('[data-testid="intake-error"]')).toBeVisible({ timeout: TIMEOUT.ui });
  await expect(page.locator('[data-testid="intake-error"]')).toContainText('Simulated classification failure');
  expect(classifyAttempts).toBe(1);

  await page.click('button:has-text("Try again")');
  await expect(page.locator('[data-testid="intake-error"]')).toBeVisible({ timeout: TIMEOUT.ui });
  expect(classifyAttempts).toBe(2);

  await page.click('button:has-text("Start over")');
  await expect(page.locator('.dropzone')).toBeVisible();
  await expect(page.locator('[data-testid="intake-error"]')).toHaveCount(0);
});

test('an unsupported file chosen in the picker is refused before creating a draft', async ({ page }) => {
  let creates = 0;
  page.on('request', request => {
    if (request.method() === 'POST' && new URL(request.url()).pathname === '/reports') creates++;
  });
  await page.goto('/#/new');
  await page.getByTestId('intake-file-input').setInputFiles({
    name: 'notes.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('just some notes, not a scan'),
  });

  const warning = page.getByTestId('intake-drop-error');
  await expect(warning).toContainText('notes.txt');
  await expect(warning).toContainText('is not a PDF, an HTML file or an image');
  await expect(page.getByRole('button', { name: 'Upload & classify' })).toBeDisabled();
  expect(creates).toBe(0);
});

test('an image scan is accepted, not just a PDF', async ({ page }) => {
  // A PNG drawn in the page, big enough to pass the minimum image size (the backend refuses thumbnails).
  await page.goto('/#/new');
  const png = Buffer.from(
    await page.evaluate(async () => {
      const canvas = document.createElement('canvas');
      canvas.width = 800;
      canvas.height = 600;
      const ctx = canvas.getContext('2d')!;
      ctx.fillStyle = '#fff';
      ctx.fillRect(0, 0, 800, 600);
      ctx.fillStyle = '#000';
      ctx.fillRect(40, 40, 300, 60);
      const blob = await new Promise<Blob | null>((r) => canvas.toBlob(r, 'image/png'));
      return Array.from(new Uint8Array(await blob!.arrayBuffer()));
    })
  );
  await page.getByTestId('tab-new').click();
  await page.locator('input[type="file"]').setInputFiles({ name: 'scan.png', mimeType: 'image/png', buffer: png });
  await page.click('button:has-text("Upload & classify")');

  // Past the upload step: it reaches classification (the manual pick or the
  // review screen, depending on how many instruments share the guessed model).
  await page.waitForSelector('[data-testid="field-list"], .class-row', { timeout: TIMEOUT.flow });
  await expect(page.locator('[data-testid="intake-error"]')).toHaveCount(0);
});

test('a tiny image is refused with its size and the minimum', async ({ page }) => {
  // A 1x1 PNG, like an icon or thumbnail uploaded by mistake.
  const png = Buffer.from(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
    'base64'
  );
  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  await page.locator('input[type="file"]').setInputFiles({ name: 'icon.png', mimeType: 'image/png', buffer: png });
  await page.click('button:has-text("Upload & classify")');
  await expect(page.locator('[data-testid="intake-error"]')).toContainText('1 x 1 pixels', { timeout: TIMEOUT.ui });
  await expect(page.locator('[data-testid="intake-error"]')).toContainText('600 x 300');
});
