import { test, expect } from './coverage';
import { openReportFromList } from './helpers/ui';
import { API_BASE, seedReport } from './helpers/api';

// "Delete report" on the report detail screen: a confirm step first, then the
// report disappears from the list. A finalized report gets a stronger warning.

test('deleting a draft report asks for confirmation, then removes it from the list', async ({ page, request }) => {
  // A bare draft has no unit, so no lab manager to find it by in the list: it is opened by its address.
  const report = await (await request.post(`${API_BASE}/reports`, { data: {} })).json();
  await page.goto(`/#/reports/${report.id}`);

  await page.click('button:has-text("Delete report")');
  await expect(page.getByRole('alertdialog')).toContainText('cannot be undone');

  // Cancel keeps the report.
  await page.click('button:has-text("Cancel")');
  await expect(page.getByRole('alertdialog')).toHaveCount(0);
  expect((await request.get(`${API_BASE}/reports/${report.id}`)).status()).toBe(200);

  await page.click('button:has-text("Delete report")');
  await page.click('button:has-text("Confirm delete")');

  await page.waitForSelector('.report-table, .empty-hint');
  expect((await request.get(`${API_BASE}/reports/${report.id}`)).status()).toBe(404);
});

test('a finalized report is deleted only after a stronger warning', async ({ page, request }) => {
  const marker = `E2E-Delete-Final-${Date.now()}`;
  const report = {
    id: (await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker, finalize: true })).reportId,
  };

  await openReportFromList(page, marker);
  await page.click('button:has-text("Delete report")');
  await expect(page.getByRole('alertdialog')).toContainText('is finalized');
  await page.click('button:has-text("Confirm delete")');

  await page.waitForSelector('.report-table, .empty-hint');
  await expect(page.locator(`[data-testid="report-row"]:has-text("${marker}")`)).toHaveCount(0);
  expect((await request.get(`${API_BASE}/reports/${report.id}`)).status()).toBe(404);
});
