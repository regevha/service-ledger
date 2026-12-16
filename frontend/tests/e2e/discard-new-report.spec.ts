import path from 'node:path';
import type { Page } from '@playwright/test';
import { fileURLToPath } from 'node:url';
import { test, expect } from './coverage';
import { listReportIds } from './helpers/api';
import { uniqueFixture } from './unique-upload';
import { TIMEOUT } from './timeouts';

// Issue #558 (SL-201): a new upload can be given up on Classify and on Review. One question, then the draft is
// deleted and New report starts over.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SAMPLE = path.join(__dirname, 'fixtures', 'synthetic-sample-work-order.pdf');

async function uploadToClassify(page: Page) {
  await page.goto('/#/new');
  await page.locator('input[type="file"]').setInputFiles(uniqueFixture(SAMPLE));
  await page.click('button:has-text("Upload & classify")');
  await page.waitForSelector('.class-row', { timeout: TIMEOUT.flow });
}

test('Discard on Classify asks first, then deletes the draft and starts over', async ({ page, request }) => {
  const before = new Set(await listReportIds(request));
  await uploadToClassify(page);
  const made = (await listReportIds(request)).filter((id) => !before.has(id));
  expect(made).toHaveLength(1);

  await page.getByRole('button', { name: 'Discard this report' }).click();
  const dialog = page.getByRole('alertdialog', { name: 'Discard this report' });
  await expect(dialog).toContainText('This cannot be undone.');
  await dialog.getByRole('button', { name: 'Keep it' }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.locator('.class-row').first()).toBeVisible();

  await page.getByRole('button', { name: 'Discard this report' }).click();
  await dialog.getByRole('button', { name: 'Discard report' }).click();
  await expect(page.locator('button:has-text("Upload & classify")')).toBeVisible({ timeout: TIMEOUT.ui });
  await expect.poll(async () => (await listReportIds(request)).includes(made[0]), { timeout: TIMEOUT.ui }).toBe(false);
});

test('Discard on Review deletes the draft too', async ({ page, request }) => {
  const before = new Set(await listReportIds(request));
  await uploadToClassify(page);
  await page.locator('.class-row').nth(1).locator('select').selectOption('repair');
  await page.getByRole('button', { name: /Confirm & continue/ }).click();
  await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.flow });
  const made = (await listReportIds(request)).filter((id) => !before.has(id));
  expect(made).toHaveLength(1);

  await page.getByRole('button', { name: 'Discard this report' }).click();
  await page.getByRole('alertdialog', { name: 'Discard this report' }).getByRole('button', { name: 'Discard report' }).click();
  await expect(page.locator('button:has-text("Upload & classify")')).toBeVisible({ timeout: TIMEOUT.ui });
  await expect.poll(async () => (await listReportIds(request)).includes(made[0]), { timeout: TIMEOUT.ui }).toBe(false);
});
