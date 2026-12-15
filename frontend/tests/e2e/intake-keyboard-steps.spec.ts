import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test, expect } from './coverage';
import { uniqueFixture } from './unique-upload';
import { TIMEOUT } from './timeouts';
import { listReportIds } from './helpers/api';

// Intake review of 2026-10-29: the file can be chosen with the keyboard (item 2), the step bar follows
// the real step and keeps showing the one that failed (item 6), a refused file offers another file
// instead of the same failing retry (item 5). (The name box of item 15 is gone: a report's lab manager comes
// from its instrument.)

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURE = path.join(__dirname, 'fixtures', 'synthetic-confident-scan.pdf');

const activeStep = (page: import('@playwright/test').Page) => page.locator('.steps .step.active');

test('Shift+Tab from the control after it reaches the file picker', async ({ page }) => {
  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  await expect(page.getByLabel('Your name (optional)')).toHaveCount(0);
  await page.getByTestId('open-batch').focus();
  await page.keyboard.press('Shift+Tab');
  const picker = page.getByLabel('Choose a scan or PDF');
  await expect(picker).toBeFocused();
  // The drop zone shows where the focus is.
  expect(await page.getByTestId('intake-dropzone').evaluate((el) => getComputedStyle(el).outlineStyle)).not.toBe('none');

  await picker.setInputFiles(uniqueFixture(FIXTURE));
  await expect(page.getByTestId('intake-dropzone')).toContainText('confident-scan');
  await expect(page.getByRole('button', { name: /Upload & classify/ })).toBeEnabled();
});

test('the step bar counts the upload as step 1 until it is finished', async ({ page }) => {
  let release!: () => void;
  const gate = new Promise<void>((resolve) => (release = resolve));
  await page.route('**/reports/*/attachments', async (route) => {
    if (route.request().method() !== 'POST') return route.continue();
    await gate;
    await route.continue();
  });
  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  await page.getByTestId('intake-file-input').setInputFiles(uniqueFixture(FIXTURE));
  await page.click('button:has-text("Upload & classify")');

  await expect(page.getByTestId('intake-working')).toContainText('Uploading');
  await expect(activeStep(page)).toHaveText(/Upload/);
  await expect(page.locator('.steps .step.done')).toHaveCount(0);

  release();
  await expect(activeStep(page)).toHaveText(/Classify|Review/, { timeout: TIMEOUT.flow });
});

test('when reading the document fails, the step bar stays on Classify and the message names the step', async ({ page }) => {
  await page.route('**/attachments/*/classify', (route) =>
    route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ detail: 'The reading service is down.' }) })
  );
  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  await page.getByTestId('intake-file-input').setInputFiles(uniqueFixture(FIXTURE));
  await page.click('button:has-text("Upload & classify")');

  const error = page.getByTestId('intake-error');
  await expect(error).toBeVisible({ timeout: TIMEOUT.flow });
  await expect(error).toContainText('Reading the document failed');
  await expect(error).toContainText('confident-scan');
  await expect(error).toContainText('The reading service is down.');
  await expect(activeStep(page)).toHaveText(/Classify/);
  await expect(page.locator('.steps .step.failed')).toHaveText(/Classify/);
  await expect(page.locator('.steps .step.done')).toHaveCount(1); // Upload is done
});

test('a refused file offers another file, not the same retry, and removes the empty draft', async ({ page, request }) => {
  const before = new Set(await listReportIds(request));
  await page.route('**/reports/*/attachments', (route) =>
    route.request().method() === 'POST'
      ? route.fulfill({ status: 413, contentType: 'application/json', body: JSON.stringify({ detail: 'This image is 6.0 MB; the limit is 5 MB.' }) })
      : route.continue()
  );
  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  await page.getByTestId('intake-file-input').setInputFiles(uniqueFixture(FIXTURE));
  await page.click('button:has-text("Upload & classify")');

  await expect(page.getByTestId('intake-error')).toContainText('The upload failed', { timeout: TIMEOUT.ui });
  await expect(page.getByTestId('intake-error')).toContainText('the limit is 5 MB');
  await expect(page.getByRole('button', { name: 'Try again' })).toHaveCount(0);
  await expect(activeStep(page)).toHaveText(/Upload/);

  await expect.poll(async () => (await listReportIds(request)).filter((id) => !before.has(id)), { timeout: TIMEOUT.ui }).toEqual([]);

  await page.getByRole('button', { name: 'Choose another file' }).click();
  await expect(page.getByTestId('intake-dropzone')).toBeVisible();
  await expect(page.getByLabel('Choose a scan or PDF')).toBeAttached();
});
