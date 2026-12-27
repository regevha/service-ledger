import { type APIRequestContext } from '@playwright/test';
import { test, expect } from './coverage';
import { API_BASE, okJson, seedReport } from './helpers/api';
import { openReviewFromList } from './helpers/ui';
import { finalizeFromReview } from './finalize-helper';
import { TIMEOUT } from './timeouts';

// SL-195 (UX review must-fix 3): a yes/no field that nothing was read into used to be drawn as a dropdown set to
// "No", so "not read" and "No" looked the same, in review and on the finalized report. It now shows "Not stated"
// and stays null. A cleared per-detector number used to save as 0; it now saves as null.
// The seeded templates have no yes/no or per-detector field, so this spec makes its own model and template.

const FIELDS = [
  { name: 'beads_in_date', type: 'boolean', unit: null, notes: null },
  { name: 'baseline_cv_percent', type: 'number[detector]', unit: '%', notes: null },
];

async function createModel(request: APIRequestContext): Promise<string> {
  const model = `E2E-NotStated-${Date.now()}`;
  await okJson(
    await request.post(`${API_BASE}/instruments`, {
      data: { name: model, model, manufacturer: 'E2E Maker', serial_number: `SN-${model}` },
    }),
    'create instrument'
  );
  await okJson(
    await request.post(`${API_BASE}/report-templates`, {
      data: { instrument_type: 'flow_cytometer', report_type: 'installation_upgrade', model, fields: FIELDS },
    }),
    'create template'
  );
  return model;
}

test('an unread yes/no shows "Not stated" and stays null; a cleared per-detector number saves as null', async ({ page, request }) => {
  const marker = `E2E-NotStated-${Date.now()}`;
  const model = await createModel(request);
  const { reportId } = await seedReport(request, {
    model,
    reportType: 'installation_upgrade',
    technician: marker,
    fields: { beads_in_date: null, baseline_cv_percent: { detector_1: 2.5, detector_2: 3.1 } },
  });

  await openReviewFromList(page, marker);

  const yesNoField = page.locator('.field', { hasText: 'Beads in date' });
  const yesNo = yesNoField.getByLabel('Beads in date', { exact: true });
  await expect(yesNo).toHaveValue('');
  await expect(yesNo.locator('option:checked')).toHaveText('Not stated');

  // Choosing Yes and then "Not stated" again leaves the field empty, not No.
  await yesNo.selectOption({ label: 'Yes' });
  await expect(yesNo).toHaveValue('true');
  await yesNo.selectOption({ label: 'Not stated' });
  await expect(yesNo).toHaveValue('');

  const detectorBox = page.locator('.field', { hasText: 'Baseline CV' }).getByLabel('detector_1', { exact: true });
  await detectorBox.fill('');

  await page.click('button:has-text("Save corrections")');
  await expect(page.locator('.toast')).toHaveText('Saved', { timeout: TIMEOUT.ui });

  const saved = await okJson<{ extracted_fields: Record<string, unknown> }>(await request.get(`${API_BASE}/reports/${reportId}`), 'read report');
  expect(saved.extracted_fields.beads_in_date).toBeNull();
  expect(saved.extracted_fields.baseline_cv_percent).toEqual({ detector_1: null, detector_2: 3.1 });

  // The finalized (read-only) report says "Not stated" too.
  await finalizeFromReview(page);
  await expect(page.locator('.report-heading-meta')).toContainText('Finalized');
  const readOnlyYesNo = yesNoField.getByLabel('Beads in date', { exact: true });
  await expect(readOnlyYesNo).toBeDisabled();
  await expect(readOnlyYesNo.locator('option:checked')).toHaveText('Not stated');
});
