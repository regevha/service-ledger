import { test, expect } from './coverage';
import { uniquePdf } from './unique-upload';
import { TIMEOUT } from './timeouts';
import { confirmClassification, nextReportId } from './helpers/ui';
import { API_BASE } from './helpers/api';

import { finalizeFromReview } from './finalize-helper';
// Installation / upgrade is a report type of its own (BD task code T107). The
// stub treats a file name containing "sample-work-order" as an uncertain report
// type (manual-confirm.spec.ts), which is the easiest way to reach the confirm
// screen, where the technician can now pick the new type and land on its
// template's fields.
test('a technician can confirm a report as an installation / upgrade and review its fields', async ({ page, request }) => {
  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  const made = nextReportId(page);
  await page.locator('input[type="file"]').setInputFiles({
    name: `sample-work-order-upgrade-${Date.now()}.pdf`,
    mimeType: 'application/pdf',
    buffer: uniquePdf('%PDF-1.4 software upgrade'),
  });
  await page.click('button:has-text("Upload & classify")');
  await page.waitForSelector('.class-row', { timeout: TIMEOUT.flow });
  const reportId = await made;

  const typeSelect = page.locator('select:has(option:has-text("Installation / upgrade"))');
  await typeSelect.selectOption({ label: 'Installation / upgrade' });
  await confirmClassification(page);

  const fields = page.getByTestId('field-list');
  await expect(fields).toBeVisible({ timeout: TIMEOUT.flow });
  await expect(fields).toContainText('Service description');
  await expect(fields).toContainText('Components replaced');
  await expect(fields).toContainText('Labor');
  // The repair template's fields are not on this report.
  await expect(fields).not.toContainText('Fault category');

  await finalizeFromReview(page);
  await expect(page.locator('.success-panel')).toBeVisible({ timeout: TIMEOUT.ui });

  // It is filterable by its type: the API's type filter finds it, and the reports list filtered by that type
  // shows only installation / upgrade rows.
  const listed = await (await request.get(`${API_BASE}/reports`, { params: { report_type: 'installation_upgrade' } })).json();
  expect(listed.map((r: { id: string }) => r.id)).toContain(reportId);
  await page.getByTestId('tab-reports').click();
  await page.locator('select[aria-label="Report type"]').selectOption('installation_upgrade');
  const rows = page.getByTestId('report-row');
  await expect(rows.first()).toContainText('Installation / upgrade', { timeout: TIMEOUT.ui });
  for (const text of await rows.allTextContents()) expect(text).toContain('Installation / upgrade');
});
