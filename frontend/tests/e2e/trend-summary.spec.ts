import { type APIRequestContext, type Page } from '@playwright/test';
import { test, expect } from './coverage';
import { API_BASE, okJson, seedReport } from './helpers/api';
import { TIMEOUT } from './timeouts';

// Issue #708 (SL-249): the Work dates table under an instrument's timeline says what each report was, in a Summary
// column: the fault description on a repair, the work performed on other reports. Invented data only.

const WIDTHS = [
  { name: 'phone', width: 390, height: 844 },
  { name: 'tablet', width: 820, height: 1180 },
  { name: 'desktop', width: 1440, height: 900 },
] as const;

async function template(request: APIRequestContext, model: string, reportType: string): Promise<string> {
  const made = await okJson<{ id: string }>(await request.post(`${API_BASE}/report-templates`, {
    data: {
      instrument_type: 'flow_cytometer', report_type: reportType, model,
      fields: [{ name: 'fault_description', type: 'text' }, { name: 'work_performed', type: 'text' }],
    },
  }), 'create template');
  return made.id;
}

async function openTable(page: Page, instrumentId: string) {
  await page.goto(`/#/reports/instrument/${instrumentId}`);
  await expect(page.locator('.trend-section')).toBeVisible({ timeout: TIMEOUT.ui });
  const toggle = page.locator('.trend-toggle');
  if (await toggle.isVisible() && (await toggle.getAttribute('aria-expanded')) === 'false') await toggle.click();
  await expect(page.locator('[aria-label="Field to chart"]')).toHaveValue('__work_dates__');
}

test('the Work dates table has a Summary column from the report\'s own fields', async ({ page, request }, testInfo) => {
  const marker = `E2E-Summary-${Date.now()}`;
  const instrument = await okJson<{ id: string }>(await request.post(`${API_BASE}/instruments`, {
    data: { name: marker, model: marker, manufacturer: 'E2E Maker', serial_number: `SN-${marker}` },
  }), 'create instrument');
  const repair = await template(request, marker, 'repair');
  const pm = await template(request, marker, 'preventive_maintenance');
  const long = 'Cleaned the flow cell, replaced the sheath filter and the waste tubing, aligned all three lasers and ran the daily quality beads twice';
  await seedReport(request, { instrumentId: instrument.id, model: marker, reportType: 'repair', templateId: repair, reportDate: '2026-03-05',
    fields: { fault_description: 'No signal on the violet laser', work_performed: 'Fibre swapped' }, finalize: true });
  await seedReport(request, { instrumentId: instrument.id, model: marker, reportType: 'preventive_maintenance', templateId: pm, reportDate: '2026-06-20',
    fields: { work_performed: long }, finalize: true });
  await seedReport(request, { instrumentId: instrument.id, model: marker, reportType: 'preventive_maintenance', templateId: pm, reportDate: '2026-09-01',
    fields: {}, extract: false }); // not read (so not finalized), and no field has text

  for (const size of WIDTHS) {
    await page.setViewportSize({ width: size.width, height: size.height });
    await openTable(page, instrument.id);
    const table = page.locator('.work-dates-table');
    await expect(table.locator('thead th')).toHaveText(['Date', 'Type', 'Summary', 'Downtime (working days)', 'Lab manager', 'Status']);
    const cells = page.getByTestId('summary-cell');
    await expect(cells).toHaveCount(3);
    await expect(cells.nth(0)).toHaveText('No signal on the violet laser');
    await expect(cells.nth(1)).toContainText('Cleaned the flow cell');
    await expect(cells.nth(1).locator('span')).toHaveAttribute('title', /aligned all three lasers/); // the summary as the server cut it (120 characters)
    await expect(cells.nth(2)).toHaveText('—');
    // Two lines at most.
    const lines = await cells.nth(1).locator('span').evaluate((el) => {
      const style = getComputedStyle(el);
      const lineHeight = parseFloat(style.lineHeight); // "normal" reads as NaN: about 1.2 times the font size then
      return el.getBoundingClientRect().height / (Number.isNaN(lineHeight) ? parseFloat(style.fontSize) * 1.2 : lineHeight);
    });
    expect(lines, `${size.name}: summary lines`).toBeLessThan(2.5);
    if (size.name !== 'phone') {
      const wrap = page.locator('.trend-table-wrap').last();
      const sideways = await wrap.evaluate((el) => el.scrollWidth - el.clientWidth);
      expect(sideways, `${size.name}: the table scrolls sideways`).toBeLessThanOrEqual(1);
    }
    await page.screenshot({ path: testInfo.outputPath(`trend-summary-${size.name}.png`), fullPage: true });
  }
});
