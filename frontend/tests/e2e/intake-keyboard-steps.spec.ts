import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test, expect } from './coverage';
import { uniqueFixture } from './unique-upload';
import { TIMEOUT } from './timeouts';
import { API_BASE } from './helpers/api';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURE = path.join(__dirname, 'fixtures', 'synthetic-confident-scan.pdf');

test('the file chooser is keyboard accessible and keeps the selected file', async ({ page }) => {
  await page.goto('/#/new');
  const picker = page.getByRole('button', { name: /Choose files/ });
  await picker.focus();
  await expect(picker).toBeFocused();
  const chooser = page.waitForEvent('filechooser');
  await page.keyboard.press('Enter');
  await (await chooser).setFiles(uniqueFixture(FIXTURE));

  await expect(page.getByTestId('intake-dropzone')).toContainText('confident-scan');
  await expect(page.getByRole('button', { name: 'Upload', exact: true })).toBeEnabled();
  await page.getByRole('button', { name: 'Clear selection' }).focus();
  await page.keyboard.press('Shift+Tab');
  await expect(page.getByTestId('intake-dropzone')).toBeFocused();
  await expect(page.getByTestId('intake-dropzone')).toHaveCSS('outline-style', 'solid');
});

test('upload progress stays visible until the upload finishes and classification begins', async ({ page }) => {
  let release!: () => void;
  const gate = new Promise<void>((resolve) => (release = resolve));
  let classifying = false;
  const classification = page.waitForRequest((request) => request.method() === 'POST' && /\/attachments\/[^/]+\/classify$/.test(request.url()));
  void classification.then(() => { classifying = true; }).catch(() => undefined);
  await page.route('**/reports/*/attachments', async (route) => {
    if (route.request().method() !== 'POST') return route.continue();
    await gate;
    await route.continue();
  });
  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  await page.getByTestId('intake-file-input').setInputFiles(uniqueFixture(FIXTURE));
  await page.getByTestId('intake-upload').click();

  try {
    await expect(page.getByTestId('intake-working').getByRole('status')).toContainText('Uploading scan');
    expect(classifying).toBe(false);
  } finally {
    release();
  }
  await classification;
});

test('a classification failure identifies the document and offers a retry', async ({ page }) => {
  await page.route('**/attachments/*/classify', (route) =>
    route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ detail: 'The reading service is down.' }) })
  );
  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  await page.getByTestId('intake-file-input').setInputFiles(uniqueFixture(FIXTURE));
  await page.getByTestId('intake-upload').click();

  const error = page.getByTestId('intake-error');
  await expect(error).toBeVisible({ timeout: TIMEOUT.flow });
  await expect(error).toContainText('Reading the document failed');
  await expect(error).toContainText('confident-scan');
  await expect(error).toContainText('The reading service is down.');
  await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible();
});

test('a refused file offers another file, not the same retry, and removes the empty draft', async ({ page, request }) => {
  await page.route('**/reports/*/attachments', (route) =>
    route.request().method() === 'POST'
      ? route.fulfill({ status: 413, contentType: 'application/json', body: JSON.stringify({ detail: 'This image is 6.0 MB; the limit is 5 MB.' }) })
      : route.continue()
  );
  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  await page.getByTestId('intake-file-input').setInputFiles(uniqueFixture(FIXTURE));
  const created = page.waitForResponse((response) => response.request().method() === 'POST' && /\/reports$/.test(response.url()));
  await page.getByTestId('intake-upload').click();
  const response = await created;
  expect(response.status()).toBe(201);
  const { id } = await response.json() as { id: string };

  await expect(page.getByTestId('intake-error')).toContainText('The upload failed', { timeout: TIMEOUT.ui });
  await expect(page.getByTestId('intake-error')).toContainText('the limit is 5 MB');
  await expect(page.getByRole('button', { name: 'Try again' })).toHaveCount(0);
  expect((await request.get(`${API_BASE}/reports/${id}`)).status()).toBe(404);

  await page.getByRole('button', { name: 'Choose another file' }).click();
  await expect(page.getByTestId('intake-dropzone')).toBeVisible();
  await expect(page.getByTestId('intake-dropzone')).toContainText('Choose files');
  await expect(page.getByTestId('intake-upload')).toHaveCount(0);
});
