import { test, expect } from './coverage';
import { createNumericModel } from './numeric-fixture';
import { seedReport } from './helpers/api';
import { openReviewFromList, openReportFromList } from './helpers/ui';
import { saveAndFinalize, startEditing } from './edit-helper';

// Downtime entry on repair reports (SL-138): the fault date with its morning/afternoon, the half of the
// service day the service ended in, and the working days the server works out from them.
// Service date 2026-12-10 is a Thursday; the fault dates below are the Tuesday before and the Friday after.

const SERVICE_DATE = '2026-12-10';

const result = (page: import('@playwright/test').Page) => page.getByTestId('downtime-result');

test('a fault date can be entered, saved, corrected and cleared on a draft repair', async ({ page, request }) => {
  const marker = `E2E-Downtime-${Date.now()}`;
  await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker, reportDate: SERVICE_DATE });
  await openReviewFromList(page, marker);

  const field = page.locator('[data-field="downtime"]');
  await expect(field).toBeVisible();
  await expect(result(page)).not.toContainText('Downtime:');
  // The halves wait for a fault date.
  await expect(page.getByLabel('Fault noticed: morning or afternoon')).toBeDisabled();
  await expect(page.getByLabel('Service ended')).toBeDisabled();

  // Tuesday morning to Thursday afternoon: three full days.
  await page.fill('#review-fault-date', '2026-12-08');
  await expect(page.getByLabel('Service ended')).toBeEnabled();
  await page.click('button:has-text("Save corrections")');
  await expect(result(page)).toHaveText('Downtime: 3 working days');

  // Corrected to Tuesday afternoon: half a day less.
  await page.getByLabel('Fault noticed: morning or afternoon').selectOption('pm');
  await page.click('button:has-text("Save corrections")');
  await expect(result(page)).toHaveText('Downtime: 2.5 working days');

  // It is still there after leaving and coming back.
  await openReviewFromList(page, marker);
  await expect(page.locator('#review-fault-date')).toHaveValue('2026-12-08');
  await expect(result(page)).toHaveText('Downtime: 2.5 working days');

  // Clearing the date clears the downtime: unknown, not zero.
  await page.fill('#review-fault-date', '');
  await page.click('button:has-text("Save corrections")');
  await expect(result(page)).not.toContainText('Downtime:');
  await expect(page.getByLabel('Fault noticed: morning or afternoon')).toBeDisabled();
});

test('an impossible entry shows the error and keeps the form', async ({ page, request }) => {
  const marker = `E2E-DowntimeBad-${Date.now()}`;
  await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker, reportDate: SERVICE_DATE });
  await openReviewFromList(page, marker);

  await page.fill('#review-fault-date', '2026-12-11'); // the day after the service
  await page.click('button:has-text("Save corrections")');
  await expect(page.getByRole('alert')).toBeVisible();
  await expect(page.locator('#review-fault-date')).toHaveValue('2026-12-11');
  await expect(result(page)).not.toContainText('Downtime:');
});

test('the fault date can be added and corrected on a finalized repair', async ({ page, request }) => {
  const marker = `E2E-DowntimeFinal-${Date.now()}`;
  await seedReport(request, {
    model: 'LSRFortessa',
    reportType: 'repair',
    technician: marker,
    reportDate: SERVICE_DATE,
    finalize: true,
  });
  await openReportFromList(page, marker);
  await startEditing(page);

  await page.fill('#review-fault-date', '2026-12-09'); // Wednesday morning to Thursday afternoon
  await page.click('button:has-text("Save corrections")');
  await expect(result(page)).toHaveText('Downtime: 2 working days');

  // Saving keeps the reopened report in review, so the next correction needs no second Edit.
  await page.getByLabel('Service ended').selectOption('am');
  await saveAndFinalize(page);
  await expect(result(page)).toHaveText('Downtime: 1.5 working days');
});

test('other report types do not show the downtime fields', async ({ page, request }) => {
  const marker = `E2E-DowntimeOther-${Date.now()}`;
  const model = await createNumericModel(request, 'E2E-DtOther');
  await seedReport(request, { model, reportType: 'installation_upgrade', technician: marker });
  await openReviewFromList(page, marker);
  await expect(page.getByTestId('field-list')).toBeVisible();
  await expect(page.locator('[data-field="downtime"]')).toHaveCount(0);
});
