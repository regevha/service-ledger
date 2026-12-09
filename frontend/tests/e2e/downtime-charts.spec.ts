import { type APIRequestContext, type Page } from '@playwright/test';
import { test, expect } from './coverage';
import { API_BASE, okJson, seedReport } from './helpers/api';
import { openTrendFold } from './helpers/ui';

// Downtime charts (SL-139): the instrument's Work dates timeline draws a bar for a repair with downtime and
// its table has a Downtime column (blank when unknown); the model page has a monthly Downtime table and chart
// that say how many repairs they could count. The working week is Sunday to Thursday (Friday morning only).

async function setup(request: APIRequestContext, model: string) {
  const unit = await okJson<{ id: string }>(
    await request.post(`${API_BASE}/instruments`, {
      data: { name: `E2E Down ${model}`, model, manufacturer: 'E2E Maker', serial_number: `SN-DOWN-${model}` },
    }),
    'create instrument'
  );
  const template = await okJson<{ id: string }>(
    await request.post(`${API_BASE}/report-templates`, {
      data: { instrument_type: 'flow_cytometer', report_type: 'repair', model, fields: [{ name: 'labor_hours', type: 'number' }] },
    }),
    'create template'
  );
  return { instrumentId: unit.id, templateId: template.id };
}

/** A finalized repair; with a fault date it is entered before the report is finalized. */
async function repair(request: APIRequestContext, s: { instrumentId: string; templateId: string }, day: string, fault: string | null) {
  const { reportId } = await seedReport(request, {
    instrumentId: s.instrumentId,
    templateId: s.templateId,
    model: '',
    reportType: 'repair',
    technician: 'Dana Levi',
    fields: { labor_hours: 2 },
    reportDate: day,
  });
  if (fault) await okJson(await request.patch(`${API_BASE}/reports/${reportId}/fields`, { data: { fault_noticed_date: fault } }), 'set fault date');
  await okJson(await request.post(`${API_BASE}/reports/${reportId}/finalize`), 'finalize');
}

async function seedFourRepairs(request: APIRequestContext, model: string) {
  const s = await setup(request, model);
  await repair(request, s, '2026-01-07', '2026-01-05'); // Mon morning to Wed afternoon: 3 days
  await repair(request, s, '2026-01-29', '2026-01-28'); // Wed to Thu: 2 days
  await repair(request, s, '2026-03-12', '2026-03-11'); // Wed to Thu: 2 days
  await repair(request, s, '2026-03-20', null); // no fault date: unknown
  return s;
}

test('the model page shows downtime per month and how many repairs it counted', async ({ page, request }) => {
  const model = `E2E-Down-${Date.now()}`;
  await seedFourRepairs(request, model);

  await page.goto('/#/new');
  await page.getByTestId('tab-instruments').click();
  await page.click('.sub-switch button:has-text("Models")');
  await page.locator('.model-name', { hasText: new RegExp(`^${model}$`) }).click();

  const section = page.locator('#model-downtime');
  await expect(section.getByTestId('downtime-counted')).toContainText('From 3 of 4 repairs.');

  // The table comes first; February has no downtime but keeps its place.
  const rows = section.getByTestId('downtime-month-row');
  await expect(rows).toHaveCount(3);
  await expect(rows.nth(0)).toHaveText('Jan 20265');
  await expect(rows.nth(1)).toHaveText('Feb 20260');
  await expect(rows.nth(2)).toHaveText('Mar 20262');
  await expect(section.getByRole('region', { name: 'Downtime per month, as a table' })).toBeVisible();

  await section.getByRole('button', { name: 'Chart', exact: true }).click();
  await expect(section.getByTestId('downtime-chart')).toBeVisible();
  await expect(section.getByTestId('downtime-bar')).toHaveCount(2); // no bar for the zero month
});

test('a model with no downtime entered says so', async ({ page, request }) => {
  const model = `E2E-DownNone-${Date.now()}`;
  const s = await setup(request, model);
  await repair(request, s, '2026-02-04', null);

  await page.goto('/#/new');
  await page.getByTestId('tab-instruments').click();
  await page.click('.sub-switch button:has-text("Models")');
  await page.locator('.model-name', { hasText: new RegExp(`^${model}$`) }).click();

  const section = page.locator('#model-downtime');
  await expect(section.getByTestId('downtime-counted')).toContainText('From 0 of 1 repair.');
  await expect(section).toContainText('No downtime entered yet');
  await expect(section).toContainText('lab manager enters the fault date');
});

test('the instrument Work dates timeline draws a bar for downtime, and its table has the days', async ({ page, request }) => {
  const model = `E2E-DownInst-${Date.now()}`;
  const s = await seedFourRepairs(request, model);

  await page.goto('/#/new');
  await page.getByTestId('tab-reports').click();
  await page.getByLabel('Instrument', { exact: true }).selectOption(s.instrumentId);
  await page.click('button:has-text("View instrument details")');
  await expect(page.locator('.trend-section')).toBeVisible();
  await openTrendFold(page);
  await page.getByLabel('Field to chart').selectOption({ label: 'Work dates (timeline)' });

  // The table first: 3, 2, 2 and a blank for the repair without a fault date.
  const cells = page.getByTestId('downtime-cell');
  await expect(page.getByRole('columnheader', { name: 'Downtime (working days)' })).toBeVisible();
  await expect(cells).toHaveText(['3', '2', '2', '']);

  await page.locator('.trend-section').getByRole('button', { name: 'Timeline', exact: true }).click();
  await expect(page.getByTestId('timeline-bar')).toHaveCount(3);
  await expect(page.getByTestId('timeline-dot')).toHaveCount(1);

  // A bar opens the same card as a dot, with the downtime line.
  await page.getByTestId('timeline-bar').first().click();
  await expect(page.getByTestId('timeline-card')).toContainText('Down 3 working days');
  await expect(page.getByTestId('timeline-open')).toBeVisible();
});
