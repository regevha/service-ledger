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
  await page.getByTestId('intake-file-input').setInputFiles(uniqueFixture(FIXTURE));
  await page.getByTestId('intake-upload').click();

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
  await page.getByTestId('intake-file-input').setInputFiles(uniqueFixture(FIXTURE));
  await page.getByTestId('intake-upload').click();

  await expect(page.locator('[data-testid="intake-error"]')).toBeVisible({ timeout: TIMEOUT.ui });
  await expect(page.locator('[data-testid="intake-error"]')).toContainText('Simulated classification failure');
  expect(classifyAttempts).toBe(1);

  await page.click('button:has-text("Try again")');
  await expect(page.locator('[data-testid="intake-error"]')).toBeVisible({ timeout: TIMEOUT.ui });
  expect(classifyAttempts).toBe(2);

  await page.click('button:has-text("Start over")');
  await expect(page.getByTestId('intake-dropzone')).toBeVisible();
  await expect(page.locator('[data-testid="intake-error"]')).toHaveCount(0);
});

test('a file whose bytes do not match an accepted format is refused by the server', async ({ page }) => {
  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  await page.getByTestId('intake-file-input').setInputFiles({
    name: 'notes.pdf',
    mimeType: 'application/pdf',
    buffer: Buffer.from('just some notes, not a scan'),
  });
  await page.getByTestId('intake-upload').click();

  await expect(page.locator('[data-testid="intake-error"]')).toContainText('Unsupported file type', { timeout: TIMEOUT.ui });
  await expect(page.locator('[data-testid="intake-error"]')).toContainText('PDF');
  await expect(page.getByRole('button', { name: 'Choose another file' })).toBeVisible();
});

test('an image scan is accepted and sent to classification', async ({ page }) => {
  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  const dataUrl = await page.evaluate(() => {
    const canvas = document.createElement('canvas');
    canvas.width = 640;
    canvas.height = 800;
    const context = canvas.getContext('2d')!;
    context.fillStyle = 'white';
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.fillStyle = 'black';
    context.fillText('Synthetic service report', 30, 40);
    return canvas.toDataURL('image/png');
  });
  const png = Buffer.from(dataUrl.split(',')[1], 'base64');
  await page.getByTestId('intake-file-input').setInputFiles({ name: 'scan.png', mimeType: 'image/png', buffer: png });
  const uploaded = page.waitForResponse((response) => response.request().method() === 'POST' && /\/reports\/[^/]+\/attachments$/.test(response.url()));
  await page.getByTestId('intake-upload').click();
  const response = await uploaded;
  expect(response.status()).toBe(201);
  expect((await response.json()).file_type).toBe('image/jpeg');

  // Past the upload step: it reaches classification (the manual pick or the
  // review screen, depending on how many instruments share the guessed model).
  await expect(page.locator('[data-testid="field-list"], .section-title:has-text("Detected from the document")').first()).toBeVisible({ timeout: TIMEOUT.flow });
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
  await page.getByTestId('intake-file-input').setInputFiles({ name: 'icon.png', mimeType: 'image/png', buffer: png });
  await page.getByTestId('intake-upload').click();
  await expect(page.locator('[data-testid="intake-error"]')).toContainText('1 x 1 pixels', { timeout: TIMEOUT.ui });
  await expect(page.locator('[data-testid="intake-error"]')).toContainText('600 x 300');
});
