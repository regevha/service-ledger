import { type APIRequestContext } from '@playwright/test';
import { test, expect } from './coverage';
import { textPdf } from './text-pdf';
import { TIMEOUT } from './timeouts';
import { openReportFromList } from './helpers/ui';
import { API_BASE } from './helpers/api';

// The persistent duplicate indicator on a saved report's screen: whenever a
// report is opened later (not only during intake), a banner names any other
// report that holds the same scan, or the same work-order number on the same
// instrument, and offers to open it. Each test uses its own unique marker.

// Every unit a test makes is removed afterwards (deleting an instrument deletes
// its reports). These reports are confirmed to a template but never extracted,
// i.e. they sit in "classified", a status reports-search.spec.ts relies on
// nothing else being in; the extra units would also make later uploads of
// their model need a manual pick.
const createdUnits: string[] = [];

test.afterEach(async ({ request }) => {
  while (createdUnits.length) {
    await request.delete(`${API_BASE}/instruments/${createdUnits.pop()}`);
  }
});

async function createUnit(request: APIRequestContext, model: string, serial: string, labManager: string | null = null) {
  const res = await request.post(`${API_BASE}/instruments`, {
    data: { name: serial, model, manufacturer: 'E2E Maker', serial_number: serial, lab_manager: labManager },
  });
  expect(res.status()).toBe(201);
  const id = (await res.json()).id as string;
  createdUnits.push(id);
  return id;
}

// A report on `instrumentId` whose scan carries `workOrder` (read from the PDF's own text layer).
async function reportWithWorkOrder(
  request: APIRequestContext,
  opts: { instrumentId: string; model: string; workOrder: string; extraLine?: string },
) {
  const report = await (await request.post(`${API_BASE}/reports`, { data: {} })).json();
  const templates = await (
    await request.get(`${API_BASE}/report-templates`, { params: { report_type: 'repair', model: opts.model } })
  ).json();
  await request.patch(`${API_BASE}/reports/${report.id}/template`, {
    data: { instrument_id: opts.instrumentId, template_id: templates[0].id },
  });
  // A real one-page PDF whose text layer names the work order, the way a service report does.
  const pdf = textPdf(['Service Report', `WORK ORDER NUMBER: WO-${opts.workOrder}`, 'Technician: Dana Example', ...(opts.extraLine ? [opts.extraLine] : [])]);
  const upload = await request.post(`${API_BASE}/reports/${report.id}/attachments`, {
    multipart: { file: { name: 'wo.pdf', mimeType: 'application/pdf', buffer: pdf } },
  });
  expect(upload.status()).toBe(201);
  return report.id as string;
}

test('a saved report with the same work order on the same instrument shows a duplicate banner that opens the other one', async ({ page, request }) => {
  const model = `DUP-${Date.now()}`;
  // Both reports are on one unit, so both show its lab manager: they are told apart by their ids.
  const marker = `E2E-Dup-${Date.now()}`;
  const unit = await createUnit(request, model, `${model}-A`, marker);
  const wo = `${Date.now()}`.slice(-8);
  const firstId = await reportWithWorkOrder(request, { instrumentId: unit, model, workOrder: wo });
  const secondId = await reportWithWorkOrder(request, { instrumentId: unit, model, workOrder: wo, extraLine: 'rescan' });
  expect((await (await request.get(`${API_BASE}/reports/${secondId}/duplicates`)).json()).length).toBe(1);
  expect(firstId).not.toEqual(secondId);

  await page.goto(`/#/reports/${secondId}`);

  const banner = page.locator('#saved-duplicate-notice');
  await expect(banner).toContainText('Possible duplicate');
  await expect(banner).toContainText(`lab manager ${marker}`);
  await expect(banner).toContainText(`same work order (${wo}) on this instrument`);

  // The button opens the other report, which flags this one in turn.
  await banner.locator('button:has-text("Open that report")').click();
  await expect(page).toHaveURL(new RegExp(`#/reports/${firstId}$`));
  await expect(page.locator('#saved-duplicate-notice')).toContainText(`same work order (${wo}) on this instrument`);

  // Deleting one clears the indicator on the other (the one report left on the unit).
  await page.click('button:has-text("Delete report")');
  await page.click('button:has-text("Confirm delete")');
  await page.waitForSelector('.report-table, .empty-hint');
  await page.click(`[data-testid="report-row"]:has-text("${marker}")`);
  await expect(page).toHaveURL(new RegExp(`#/reports/${secondId}$`));
  await expect(page.locator('[data-testid="field-list"], .empty-hint').first()).toBeVisible({ timeout: TIMEOUT.ui });
  await expect(page.locator('#saved-duplicate-notice')).toHaveCount(0);
});

test('the same work order on a different instrument shows no banner', async ({ page, request }) => {
  const model = `DUP-Other-${Date.now()}`;
  // Unit B's lab manager is the marker its report is found by.
  const technician = `E2E-Solo-${Date.now()}`;
  const a = await createUnit(request, model, `${model}-A`);
  const b = await createUnit(request, model, `${model}-B`, technician); // same model, different serial
  const wo = `${Date.now()}`.slice(-8);
  await reportWithWorkOrder(request, { instrumentId: a, model, workOrder: wo });
  // Precondition: the work order really is read from the PDFs — a second report on the SAME instrument is flagged.
  const onA2 = await reportWithWorkOrder(request, { instrumentId: a, model, workOrder: wo, extraLine: 'again' });
  expect((await (await request.get(`${API_BASE}/reports/${onA2}/duplicates`)).json()).length).toBe(1);
  // …but the same work order on the other unit is not.
  const onB = await reportWithWorkOrder(request, { instrumentId: b, model, workOrder: wo, extraLine: 'other unit' });
  expect(await (await request.get(`${API_BASE}/reports/${onB}/duplicates`)).json()).toEqual([]);

  await openReportFromList(page, technician);

  await expect(page.locator('[data-testid="field-list"], .empty-hint').first()).toBeVisible({ timeout: TIMEOUT.ui });
  await expect(page.locator('#saved-duplicate-notice')).toHaveCount(0);
});
