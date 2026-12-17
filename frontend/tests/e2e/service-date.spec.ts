import { tagNextReport } from './helpers/tagReport';
import { test, expect } from './coverage';
import { uniqueFixture } from './unique-upload';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { TIMEOUT } from './timeouts';
import { confirmClassification } from './helpers/ui';

import { finalizeFromReview } from './finalize-helper';
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURE = path.join(__dirname, 'fixtures', 'synthetic-confident-scan.pdf');

// The service-visit date (Report.report_date) is read off the document by
// extraction, shown on the review screen for the technician to check, and
// saved with any correction. Before this, nothing in the UI ever set it, so
// every report created in the app was invisible to the Reports date filters.
test('the extracted service date is shown on review, can be corrected, and is saved', async ({ page }) => {
  const technician = `E2E Service Date ${Date.now()}`;

  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  await tagNextReport(page, technician);
  await page.locator('input[type="file"]').setInputFiles(uniqueFixture(FIXTURE));
  await page.getByTestId('intake-upload').click();

  // The stub classifier picks from the whole fleet, which other specs add
  // to (instrument-management.spec.ts adds two instruments sharing a model),
  // so depending on run order this may stop at the manual pick. Either path
  // ends on the same review screen, which is what this test is about.
  await page.waitForSelector('[data-testid="field-list"], .class-row', { timeout: TIMEOUT.flow });
  if (await page.locator('.class-row').count()) {
    const instrumentSelect = page.locator('.class-row select').first();
    const firstInstrument = await instrumentSelect.locator('option:not([disabled])').first().getAttribute('value');
    await instrumentSelect.selectOption(firstInstrument!);
    await confirmClassification(page);
  }

  const dateInput = page.locator('#review-report-date');
  await expect(dateInput).toBeVisible({ timeout: TIMEOUT.flow });
  // Stub extraction always reads some date within the past year.
  await expect(dateInput).toHaveValue(/^\d{2}\/\d{2}\/\d{4}$/);
  // The suite runs without an API key, so the badge says "placeholder" rather
  // than showing a percentage that nothing measured, and a notice says why.
  await expect(page.locator('.field', { has: dateInput }).getByText(/^placeholder$/i)).toBeVisible();
  await expect(page.locator('#placeholder-notice')).toBeVisible();

  const extractedDate = await dateInput.inputValue();
  await dateInput.fill('31/04/2025');
  await expect(dateInput).toHaveAttribute('aria-invalid', 'true');
  await dateInput.blur();
  await expect(dateInput).toHaveValue(extractedDate);

  await dateInput.fill('14/03/2025');
  await finalizeFromReview(page);
  await expect(page.locator('.success-panel')).toBeVisible({ timeout: TIMEOUT.ui });

  // The corrected date is what's stored — and the date filter finds it.
  await page.getByTestId('tab-reports').click();
  await page.locator('input[aria-label="From date"]').fill('2025-03-14');
  await page.locator('input[aria-label="To date"]').fill('2025-03-14');
  const row = page.getByTestId('report-row').filter({ hasText: technician });
  await expect(row).toBeVisible();
  await expect(row).toContainText('2025-03-14');
});
