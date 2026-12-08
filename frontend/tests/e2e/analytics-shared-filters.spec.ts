import { test, expect } from './coverage';
import { TIMEOUT } from './timeouts';
import { deleteReports, seedReport } from './helpers/api';

// The Analytics tab and the Reports tab use one filter bar (ReportFilterBar), so they offer the
// same controls and mean the same by them.

const CONTROLS = ['Search reports', 'Instrument', 'Report type', 'Status', 'From date', 'To date', 'Lab manager'];

test('Analytics offers the same filters as the Reports tab', async ({ page }) => {
  await page.goto('/#/reports');
  const reportsBar = page.locator('.filter-row');
  for (const label of CONTROLS) await expect(reportsBar.getByLabel(label, { exact: true })).toBeVisible();
  await expect(page.getByLabel('Saved filters', { exact: false }).first()).toBeVisible();

  await page.goto('/#/analytics');
  const bar = page.getByTestId('analytics-filters');
  await expect(bar).toBeVisible({ timeout: TIMEOUT.ui });
  for (const label of CONTROLS) await expect(bar.getByLabel(label, { exact: true })).toBeVisible();
  await expect(page.getByLabel('Saved filters', { exact: false }).first()).toBeVisible();
  // Analytics' own extra: the maker.
  await expect(bar.getByLabel('Manufacturer')).toBeVisible();
});

test('Analytics: lab manager, search and status narrow the numbers', async ({ page }) => {
  await page.goto('/#/analytics');
  const bar = page.getByTestId('analytics-filters');
  const basis = page.getByTestId('analytics-basis');
  await expect(bar).toBeVisible({ timeout: TIMEOUT.ui });
  await expect(bar.getByLabel('Status')).toHaveValue('');
  await expect(bar.getByLabel('Status').locator('option').first()).toHaveText('Finalized');

  await bar.getByLabel('Lab manager').fill('zz-nobody-has-this-name');
  await expect(basis).toContainText('Based on 0 finalized reports matching the filters');
  await bar.getByRole('button', { name: 'Clear filters' }).click();
  await expect(bar.getByLabel('Lab manager')).toHaveValue('');

  await bar.getByLabel('Search reports').fill('zzqqxxnothingmatches');
  await expect(basis).toContainText('Based on 0 finalized reports matching the filters');
  // Search covers finalized reports only, so a draft status leaves nothing either.
  await bar.getByLabel('Status').selectOption('draft');
  await expect(basis).toContainText('Based on 0');
  await bar.getByRole('button', { name: 'Clear filters' }).click();

  // "All statuses" is a separate choice from the default.
  await bar.getByLabel('Status').selectOption('all');
  await expect(basis).toContainText('matching the filters');
});

test('Analytics shows report counts as tables first, with the bar charts one click away', async ({ page, request }) => {
  // At least one count above zero, so the order and the totals have something to get wrong.
  const seeded = await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: `E2E-Counts-${Date.now()}`, finalize: true });
  await page.goto('/#/analytics');
  const instruments = page.getByTestId('reports-per-instrument-table');
  const models = page.getByTestId('reports-per-model-table');
  await expect(instruments).toBeVisible({ timeout: TIMEOUT.ui });
  await expect(models).toBeVisible();
  await expect(page.getByTestId('reports-per-instrument-chart')).toHaveCount(0);
  await expect(instruments.getByRole('columnheader', { name: 'Finalized reports' })).toBeVisible();

  // Every listed instrument has a row, also with 0 reports, and the total row is the sum.
  const counts = (await instruments.locator('tbody .count-num').allTextContents()).map(Number);
  expect(counts.length).toBeGreaterThanOrEqual(5);
  const sum = counts.reduce((a, b) => a + b, 0);
  await expect(instruments.locator('tfoot .count-num')).toHaveText(String(sum));
  expect(counts).toEqual([...counts].sort((a, b) => b - a));
  expect(sum).toBeGreaterThan(0);

  // The model table: its units add up to the instruments listed, its reports to the same total.
  const units = (await models.locator('tbody td.count-num:first-of-type').allTextContents()).map(Number);
  await expect(models.locator('tfoot .count-num').first()).toHaveText(String(counts.length));
  expect(units.reduce((a, b) => a + b, 0)).toBe(counts.length);
  await expect(models.locator('tfoot .count-num').last()).toHaveText(String(sum));

  // The chart shows the same numbers.
  const switchTo = page.getByRole('group', { name: 'Show reports per instrument as' });
  await switchTo.getByRole('button', { name: 'Chart' }).click();
  const bars = page.getByTestId('reports-per-instrument-chart').locator('.count-bar');
  await expect(bars).toHaveCount(counts.length);
  for (const [i, n] of counts.entries()) await expect(bars.nth(i)).toContainText(n > 0 ? String(n) : 'none');
  await expect(instruments).toHaveCount(0);
  const modelSwitch = page.getByRole('group', { name: 'Show reports per instrument model as' });
  await modelSwitch.getByRole('button', { name: 'Chart' }).click();
  await expect(page.getByTestId('reports-per-model-chart')).toBeVisible();
  await modelSwitch.getByRole('button', { name: 'Table' }).click();
  await switchTo.getByRole('button', { name: 'Table' }).click();

  // With the status filter changed, the titles and the column stop saying "Finalized".
  await page.getByTestId('analytics-filters').getByLabel('Status').selectOption('all');
  await expect(page.locator('.chart-title', { hasText: /^Reports per instrument$/ })).toBeVisible();
  await expect(instruments.getByRole('columnheader', { name: 'Reports', exact: true })).toBeVisible();
  await expect(models.getByRole('columnheader', { name: 'Reports', exact: true })).toBeVisible();
  await deleteReports(request, [seeded.reportId]);
});

test('Analytics report counts stay on screen with long names, and say which reports no row holds', async ({ page }) => {
  // A long name and serial, and two matching reports with no instrument: neither is in the seeded data.
  await page.route('**/analytics/fleet**', async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    const first = body.report_counts_by_instrument[0];
    first.name = 'Spectral analyzer in the shared basement room';
    first.model = 'SpectralAnalyzerExtendedConfiguration';
    first.serial_number = 'SN000000000000000000000000';
    body.finalized_report_count += 2;
    await route.fulfill({ response, json: body });
  });
  await page.goto('/#/analytics');
  const region = page.getByRole('region', { name: 'Reports per instrument, as a table' });
  await expect(region).toBeVisible({ timeout: TIMEOUT.ui });
  for (const width of [1280, 1100, 1024, 900, 768, 621]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => region.evaluate((el) => el.scrollWidth - el.clientWidth), { message: `no sideways scroll at ${width}px` }).toBe(0);
  }
  await expect(page.getByText('2 reports have no instrument and are not counted here.')).toHaveCount(2);
});
