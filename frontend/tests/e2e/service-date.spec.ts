import { test, expect } from './coverage';
import { uniqueFixture } from './unique-upload';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { TIMEOUT } from './timeouts';
import { confirmClassification, nextReportId } from './helpers/ui';
import { API_BASE } from './helpers/api';

import { finalizeFromReview } from './finalize-helper';
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURE = path.join(__dirname, 'fixtures', 'synthetic-confident-scan.pdf');

// The service-visit date (Report.report_date) is read off the document by
// extraction, shown on the review screen for the technician to check, and
// saved with any correction. Before this, nothing in the UI ever set it, so
// every report created in the app was invisible to the Reports date filters.
test('the extracted service date is shown on review, can be corrected, and is saved', async ({ page, request }) => {
  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  const made = nextReportId(page);
  await page.locator('input[type="file"]').setInputFiles(uniqueFixture(FIXTURE));
  await page.click('button:has-text("Upload & read")');
  const reportId = await made;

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
  await expect(dateInput).toHaveValue(/^\d{4}-\d{2}-\d{2}$/);
  // The suite runs without an API key, so the badge says "placeholder" rather
  // than showing a percentage that nothing measured, and a notice says why.
  await expect(page.locator('.field', { has: dateInput }).locator('.badge')).toContainText('sample value');
  await expect(page.locator('#placeholder-notice')).toBeVisible();

  await dateInput.fill('2025-03-14');
  await finalizeFromReview(page);
  await expect(page.locator('.success-panel')).toBeVisible({ timeout: TIMEOUT.ui });

  // The corrected date is what's stored — and the date filter finds it (the report is on a fleet unit, with no
  // lab manager to pick its row out by, so the filter's own answer is checked by id).
  expect((await (await request.get(`${API_BASE}/reports/${reportId}`)).json()).report_date).toBe('2025-03-14');
  const found = await (await request.get(`${API_BASE}/reports`, { params: { date_from: '2025-03-14', date_to: '2025-03-14' } })).json();
  expect(found.map((r: { id: string }) => r.id)).toContain(reportId);
  await page.getByTestId('tab-reports').click();
  await page.locator('input[aria-label="From date"]').fill('2025-03-14');
  await page.locator('input[aria-label="To date"]').fill('2025-03-14');
  const rows = page.getByTestId('report-row');
  await expect(rows.first()).toContainText('Mar 14, 2025', { timeout: TIMEOUT.ui });
  for (const text of await rows.allTextContents()) expect(text).toContain('Mar 14, 2025');
});
