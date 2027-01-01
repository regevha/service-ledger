import { type APIRequestContext } from '@playwright/test';
import { test, expect } from './coverage';
import { openAdminSection } from './helpers/ui';
import { createNumericTemplate } from './numeric-fixture';
import { seedReport, API_BASE } from './helpers/api';

// The instrument detail page's trend chart (InstrumentTrendChart.tsx) — the
// real, generalized version of docs/instrument-timeline-demo.html's
// hardcoded per-detector drift mockup. Covers: the field picker populating
// from GET .../trend-fields, a number[detector] field rendering as a
// multi-series line chart with a legend, hover tooltip and table fallback,
// switching to a flat "number" field (single series, no legend, a direct
// end-value label), the single-report fallback message, and the
// no-numeric-fields-yet empty state.
//
// Every test here creates a brand-new instrument of its own, so "exactly N
// reports" is guaranteed regardless of what other specs do to the shared
// fleet: this suite has no per-test truncation, and the stub classifier gives
// other specs' uploads a hash-picked instrument and report type, so no model
// in the seeded fleet is safe to assert exact counts on.

async function createInstrument(request: APIRequestContext, marker: string): Promise<{ id: string; name: string }> {
  const instrument = await (
    await request.post(`${API_BASE}/instruments`, {
      data: { name: marker, model: marker, manufacturer: 'E2E Maker', serial_number: `SN-${marker}` },
    })
  ).json();
  await createNumericTemplate(request, marker);
  return { id: instrument.id as string, name: instrument.name as string };
}

async function openInstrumentDetail(page: import('@playwright/test').Page, instrumentId: string) {
  await page.goto('/#/new');
  await page.getByTestId('tab-reports').click();
  await page.getByLabel('Instrument', { exact: true }).selectOption(instrumentId);
  await page.click('button:has-text("View instrument details")');
  await expect(page.locator('.trend-section')).toBeVisible();
}

async function seedNumericReport(
  request: APIRequestContext,
  opts: { instrumentId: string; model: string; extractedFields: Record<string, unknown>; reportDate: string }
): Promise<void> {
  await seedReport(request, {
    instrumentId: opts.instrumentId,
    model: opts.model,
    reportType: 'installation_upgrade',
    fields: opts.extractedFields,
    reportDate: opts.reportDate,
    finalize: true,
  });
}

test('trend chart: multi-series detector map, hover tooltip, table view, and switching to a flat field', async ({
  page,
  request,
}) => {
  // Its own brand-new instrument (like the two tests below): the stub
  // classifier gives every other spec's upload a hash-picked instrument and
  // report type, so some run can finalize a report on FACSAria III and
  // an exact point count there is not guaranteed.
  const marker = `E2E-Trend-Multi-${Date.now()}`;
  const facsAria = await createInstrument(request, marker);
  const dates = ['2026-01-10', '2026-03-10', '2026-05-10', '2026-07-10'];
  const detector1 = [2.1, 2.3, 2.5, 2.7];
  const detector2 = [3.0, 3.2, 3.4, 3.6];
  const detector3 = [1.4, 1.5, 1.6, 1.7];
  const pressure = [4.9, 5.0, 5.1, 5.2]; // 5.0 is the regression case: must render "5.0 psi", not "5 psi"

  for (let i = 0; i < dates.length; i++) {
    await seedNumericReport(request, {
      instrumentId: facsAria.id,
      model: marker,
      reportDate: dates[i],
      extractedFields: {
        baseline_cv_percent: { detector_1: detector1[i], detector_2: detector2[i], detector_3: detector3[i] },
        fluidics_pressure_psi: pressure[i],
      },
    });
  }

  await openInstrumentDetail(page, facsAria.id);

  // ---- Field picker ----
  const picker = page.locator('[aria-label="Field to chart"]');
  await expect(picker).toBeVisible();
  await expect(picker.locator('option', { hasText: 'Baseline CV (%)' })).toHaveCount(1);
  await expect(picker.locator('option', { hasText: 'Fluidics pressure (psi)' })).toHaveCount(1);
  // The work dates come first even though the instrument has chartable fields (issue #449): the timeline and,
  // just below it, its table, both at once, and no Table | Chart switch.
  await expect(picker).toHaveValue('__work_dates__');
  await expect(page.getByTestId('timeline-dot')).toHaveCount(4);
  await expect(page.locator('.trend-table tbody tr')).toHaveCount(4);
  await expect(page.locator('.trend-section .view-switch')).toHaveCount(0);
  await picker.selectOption('baseline_cv_percent');

  // ---- Multi-series chart: legend, one entry per detector ----
  const legend = page.locator('.legend-row');
  await expect(legend).toBeVisible();
  await expect(legend.locator('.legend-item', { hasText: 'detector 1' })).toBeVisible();
  await expect(legend.locator('.legend-item', { hasText: 'detector 2' })).toBeVisible();
  await expect(legend.locator('.legend-item', { hasText: 'detector 3' })).toBeVisible();

  const svg = page.locator('.trend-chart-wrap svg');
  await expect(svg).toHaveAttribute('aria-label', 'Baseline CV across 4 reports');

  // ---- Hover near the last point shows a crosshair tooltip for every series ----
  const box = await svg.boundingBox();
  expect(box).not.toBeNull();
  // The chart scales with the page, so aim in chart units (640 wide, 16 of right margin), not pixels:
  // 4 units inside the plot's right edge, i.e. near the last point at any page width.
  await page.mouse.move(box!.x + box!.width * ((640 - 16 - 4) / 640), box!.y + box!.height / 2);
  const tooltip = page.locator('.trend-tooltip');
  await expect(tooltip).toBeVisible();
  await expect(tooltip).toContainText('Jul 10');
  await expect(tooltip.locator('.trend-tooltip-row', { hasText: 'detector 1' })).toContainText('2.7%');
  await expect(tooltip.locator('.trend-tooltip-row', { hasText: 'detector 2' })).toContainText('3.6%');
  await expect(tooltip.locator('.trend-tooltip-row', { hasText: 'detector 3' })).toContainText('1.7%');

  // ---- The table just below the chart: same data, every row reachable without hovering, no switch ----
  await expect(page.locator('.trend-section .view-switch')).toHaveCount(0);
  const table = page.locator('.trend-table');
  await expect(svg).toBeVisible();
  await expect(table.locator('th', { hasText: 'detector 1' })).toBeVisible();
  const julRow = table.locator('tr', { hasText: 'Jul 10' });
  await expect(julRow).toContainText('2.7%');
  await expect(julRow).toContainText('3.6%');
  await expect(julRow).toContainText('1.7%');
  // The table can scroll sideways, so the keyboard must be able to reach it.
  const scroller = page.getByRole('region', { name: 'Trend values, as a table' });
  await scroller.focus();
  await expect(scroller).toBeFocused();

  // ---- Switching to a flat "number" field: single series, no legend, a direct end-value label ----
  await picker.selectOption('fluidics_pressure_psi');
  await expect(page.locator('.legend-row')).toHaveCount(0);
  await expect(svg).toHaveAttribute('aria-label', 'Fluidics pressure across 4 reports');
  await expect(page.locator('.trend-end-label')).toContainText('5.2 psi');

  // Regression check: a whole-number reading (5.0) must not lose its
  // trailing zero next to 5.1/5.2 in the same column.
  const marRow = page.locator('.trend-table tr', { hasText: 'Mar 10' });
  await expect(marRow).toContainText('5.0 psi');
  await expect(marRow).not.toContainText('5 psi');
});

test('trend chart: a single finalized report shows the "needs at least two" fallback, not a chart', async ({
  page,
  request,
}) => {
  const marker = `E2E-Trend-Single-${Date.now()}`;
  const instrument = await createInstrument(request, marker);
  await seedNumericReport(request, {
    instrumentId: instrument.id,
    model: marker,
    reportDate: '2026-06-01',
    extractedFields: { baseline_cv_percent: { detector_1: 4.2 }, fluidics_pressure_psi: 6.3 },
  });

  await openInstrumentDetail(page, instrument.id);
  await page.locator('[aria-label="Field to chart"]').selectOption('baseline_cv_percent');

  const single = page.locator('.trend-single-point');
  await expect(single).toBeVisible();
  await expect(single).toContainText('detector_1: 4.2%');
  await expect(single).toContainText('Only one report');
  await expect(single).toContainText('Jun 1');
  await expect(page.locator('.trend-chart-wrap')).toHaveCount(0);

  await page.locator('[aria-label="Field to chart"]').selectOption('fluidics_pressure_psi');
  await expect(single).toContainText('6.3 psi');
});

test('trend chart: an instrument with no finalized reports shows the empty state', async ({ page, request }) => {
  const marker = `E2E-Trend-Empty-${Date.now()}`;
  const instrument = await createInstrument(request, marker);

  await openInstrumentDetail(page, instrument.id);

  // With no numeric field the picker still offers the work dates, and with no report there is nothing to show.
  await expect(page.locator('[aria-label="Field to chart"]')).toHaveValue('__work_dates__');
  await expect(page.locator('.trend-section')).toContainText('No reports on file for this instrument yet');
});

for (const width of [390, 1280]) {
  test(`timeline at ${width}px: undated reports come last, and a row opens its report by click or keyboard (SL-241)`, async ({ page, request }, testInfo) => {
    const marker = `E2E-Timeline-Rows-${width}-${Date.now()}`;
    const instrument = await createInstrument(request, marker);
    const dated = await seedReport(request, { instrumentId: instrument.id, model: marker, reportType: 'repair', reportDate: '2026-02-01', fields: {}, finalize: true });
    await seedReport(request, { instrumentId: instrument.id, model: marker, reportType: 'preventive_maintenance', reportDate: null, fields: {}, finalize: true });

    await page.setViewportSize({ width, height: 800 });
    await page.goto(`/#/reports/instrument/${instrument.id}`);
    const rows = page.getByTestId('work-dates-row');
    // Open on a phone too: the table shows without a tap.
    await expect(rows).toHaveCount(2);
    await expect(rows.nth(0).locator('[data-label="Report date"]')).not.toContainText('No date');
    await expect(rows.nth(1).locator('[data-label="Report date"]')).toContainText('No date');
    await expect(page.getByTestId('work-dates-undated-note')).toBeVisible();
    await expect(page.getByText('Report history', { exact: true })).toHaveCount(0);
    await page.getByTestId('trend-section').screenshot({ path: testInfo.outputPath(`instrument-timeline-${width}.png`) });

    await rows.nth(0).click();
    await expect(page).toHaveURL(new RegExp(`#/reports/${dated.reportId}$`));
    await page.getByRole('button', { name: '← Back to the instrument' }).click();
    await expect(rows).toHaveCount(2);

    await rows.nth(1).focus();
    await page.keyboard.press('Enter');
    await expect(page.getByTestId('field-list')).toBeVisible();
    await expect(page.getByRole('button', { name: '← Back to the instrument' })).toBeVisible();
  });
}

test('trend: "Work dates (timeline)" lists the dates of work as a table and draws them on a timeline', async ({ page, request }) => {
  const marker = `E2E-Trend-Dates-${Date.now()}`;
  const instrument = await createInstrument(request, marker);
  for (const [reportDate, reportType] of [
    ['2026-01-10', 'installation_upgrade'],
    ['2026-03-05', 'preventive_maintenance'],
    ['2026-03-05', 'repair'],
    ['2026-06-20', 'repair'],
  ] as const) {
    await seedReport(request, { instrumentId: instrument.id, model: marker, reportType, reportDate, fields: {}, finalize: true });
  }

  await openInstrumentDetail(page, instrument.id);
  await expect(page.locator('[aria-label="Field to chart"]')).toHaveValue('__work_dates__');

  // The table under the timeline, oldest first.
  const rows = page.locator('.trend-table tbody tr');
  await expect(rows).toHaveCount(4);
  await expect(rows.first()).toContainText('Jan 10, 2026');
  await expect(rows.first()).toContainText('Installation / upgrade');
  await expect(rows.last()).toContainText('Jun 20, 2026');

  // One marker per report, two of them on the same day, and a legend entry per report type.
  await expect(page.getByTestId('timeline-dot')).toHaveCount(4);
  await expect(page.locator('.legend-row .legend-item')).toHaveCount(3);
});

test('timeline: ticks sit on round dates, and a dot opens a card with an Open link', async ({ page, request }) => {
  const marker = `E2E-Timeline-Card-${Date.now()}`;
  const instrument = await createInstrument(request, marker);
  for (const [reportDate, reportType] of [
    ['2024-02-27', 'repair'],
    ['2025-09-02', 'preventive_maintenance'],
    ['2025-09-08', 'installation_upgrade'],
  ] as const) {
    await seedReport(request, { instrumentId: instrument.id, model: marker, reportType, reportDate, fields: {}, finalize: true });
  }

  await openInstrumentDetail(page, instrument.id);
  await expect(page.locator('[aria-label="Field to chart"]')).toHaveValue('__work_dates__');

  // Regular, round labels (a year, or a month on a wide screen), never a day: the padded edge dates are gone.
  const ticks = page.getByTestId('timeline-tick');
  expect(await ticks.count()).toBeGreaterThanOrEqual(2);
  for (const text of await ticks.allTextContents()) expect(text).toMatch(/^(\d{4}|[A-Z][a-z]{2} \d{4})$/);

  // A tap on a dot shows a card first; its Open link goes to that report.
  const dots = page.getByTestId('timeline-dot');
  await expect(dots).toHaveCount(3);
  await dots.last().click();
  const card = page.getByTestId('timeline-card');
  await expect(card).toContainText('Sep 8, 2025');
  await expect(card).toContainText('Installation / upgrade');
  await expect(card.getByTestId('timeline-open')).toHaveAttribute('href', /#\/reports\/.+/);

  // Escape closes it; the keyboard opens it again.
  await page.keyboard.press('Escape');
  await expect(card).toHaveCount(0);
  await dots.first().focus();
  await page.keyboard.press('Enter');
  await expect(card).toContainText('Feb 27, 2024');
});

test('timeline: zoom in separates close dots, and Reset brings every report back', async ({ page, request }) => {
  const marker = `E2E-Timeline-Zoom-${Date.now()}`;
  const instrument = await createInstrument(request, marker);
  // Two reports six days apart in the middle of the range, one report well before and one well after.
  for (const reportDate of ['2025-01-10', '2025-05-02', '2025-05-08', '2025-09-20']) {
    await seedReport(request, { instrumentId: instrument.id, model: marker, reportType: 'repair', reportDate, fields: {}, finalize: true });
  }

  await openInstrumentDetail(page, instrument.id);
  await expect(page.locator('[aria-label="Field to chart"]')).toHaveValue('__work_dates__');

  const dots = page.getByTestId('timeline-dot');
  await expect(dots).toHaveCount(4);
  await expect(page.getByRole('button', { name: 'Zoom out' })).toBeDisabled();

  // Zoomed in on the middle of the range (about a month across), only the two close reports are left.
  for (let i = 0; i < 3; i++) await page.getByRole('button', { name: 'Zoom in' }).click();
  await expect(dots).toHaveCount(2);

  await page.getByRole('button', { name: 'Reset' }).click();
  await expect(dots).toHaveCount(4);
});

test('reports list: a Trend link opens the instrument page with the Trend section', async ({ page, request }) => {
  const marker = `E2E-Trend-Link-${Date.now()}`;
  const instrument = await createInstrument(request, marker);
  await seedReport(request, { instrumentId: instrument.id, model: marker, reportType: 'repair', reportDate: '2026-02-01', fields: {}, finalize: true });

  await page.goto('/#/reports');
  const group = page.getByTestId('report-group').filter({ hasText: marker });
  await group.getByTestId('group-trend-link').click();
  await expect(page).toHaveURL(new RegExp(`#/reports/instrument/${instrument.id}/trend$`));
  await expect(page.getByTestId('trend-section')).toBeVisible();

  // Admin > Instruments has the same shortcut.
  await openAdminSection(page, 'instruments');
  await page.getByTestId('instrument-row').filter({ hasText: marker }).getByTestId('instrument-trend-link').click();
  await expect(page.getByTestId('trend-section')).toBeVisible();
});

async function openTimeline(page: import('@playwright/test').Page, instrumentId: string) {
  await openInstrumentDetail(page, instrumentId);
  await expect(page.locator('[aria-label="Field to chart"]')).toHaveValue('__work_dates__');
  await expect(page.getByTestId('timeline-dot').first()).toBeVisible();
}

test('timeline: the tick labels change scale with the window, from months to weeks', async ({ page, request }) => {
  const marker = `E2E-Timeline-Scale-${Date.now()}`;
  const instrument = await createInstrument(request, marker);
  for (const reportDate of ['2026-01-10', '2026-09-20']) {
    await seedReport(request, { instrumentId: instrument.id, model: marker, reportType: 'repair', reportDate, fields: {}, finalize: true });
  }
  await openTimeline(page, instrument.id);

  // Eight months across: a label per month start ("Mar 2026"), all on the first of a month.
  const ticks = page.getByTestId('timeline-tick');
  const monthLabel = /^[A-Z][a-z]{2} 2026$/;
  for (const text of await ticks.allTextContents()) expect(text).toMatch(monthLabel);
  expect(await ticks.count()).toBeGreaterThanOrEqual(2);

  // Zoomed in to about two weeks, the labels become dates.
  for (let i = 0; i < 4; i++) await page.getByRole('button', { name: 'Zoom in' }).click();
  const dayLabel = /^[A-Z][a-z]{2} \d{1,2}, 2026$/;
  for (const text of await ticks.allTextContents()) expect(text).toMatch(dayLabel);
  expect(await ticks.count()).toBeGreaterThanOrEqual(2);
});

test('timeline: dragging a zoomed timeline moves it, and does not open a card', async ({ page, request }) => {
  const marker = `E2E-Timeline-Pan-${Date.now()}`;
  const instrument = await createInstrument(request, marker);
  for (const reportDate of ['2024-01-10', '2025-06-15', '2026-09-20']) {
    await seedReport(request, { instrumentId: instrument.id, model: marker, reportType: 'repair', reportDate, fields: {}, finalize: true });
  }
  await openTimeline(page, instrument.id);

  // Not zoomed: nothing to drag, and the hint is absent.
  await expect(page.getByText('Drag the timeline to move')).toHaveCount(0);

  for (let i = 0; i < 3; i++) await page.getByRole('button', { name: 'Zoom in' }).click();
  await expect(page.getByText('Drag the timeline to move')).toBeVisible();

  const ticks = page.getByTestId('timeline-tick');
  const before = await ticks.allTextContents();

  // Drag along the top of the drawing, clear of every dot, from right to left (later dates come into view).
  const box = await page.locator('.timeline-svg').boundingBox();
  if (!box) throw new Error('timeline has no box');
  const y = box.y + 3;
  await page.mouse.move(box.x + box.width * 0.8, y);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.5, y, { steps: 8 });
  await page.mouse.move(box.x + box.width * 0.2, y, { steps: 8 });
  await page.mouse.up();

  expect(await ticks.allTextContents()).not.toEqual(before);
  await expect(page.getByTestId('timeline-card')).toHaveCount(0);
});

test('reports list, Group by Model: each unit has its own Trend button', async ({ page, request }) => {
  const marker = `E2E-Trend-Units-${Date.now()}`;
  const first = await createInstrument(request, marker);
  const second = await (
    await request.post(`${API_BASE}/instruments`, {
      data: { name: `${marker}-B`, model: marker, manufacturer: 'E2E Maker', serial_number: `SN-B-${marker}` },
    })
  ).json();
  for (const id of [first.id, second.id as string]) {
    await seedReport(request, { instrumentId: id, model: marker, reportType: 'repair', reportDate: '2026-02-01', fields: {}, finalize: true });
  }

  await page.goto('/#/reports');
  await page.waitForSelector('[data-testid="group-select"]');
  await page.getByTestId('group-select').selectOption('model');

  // One card for the model, with no single Trend button of its own but one per unit.
  const group = page.getByTestId('report-group').filter({ hasText: marker });
  await expect(group).toHaveCount(1);
  await expect(group.getByTestId('group-trend-link')).toHaveCount(0);
  const units = group.getByTestId('unit-trend-link');
  await expect(units).toHaveCount(2);

  // The second unit's button opens that unit, not the first.
  await units.filter({ hasText: `SN-B-${marker}` }).click();
  await expect(page).toHaveURL(new RegExp(`#/reports/instrument/${second.id}/trend$`));
  await expect(page.locator('.instrument-meta')).toContainText(`SN-B-${marker}`);
});

test('phone: the Trend link brings the open Trend section into view', async ({ page, request }) => {
  const marker = `E2E-Trend-Phone-${Date.now()}`;
  const instrument = await createInstrument(request, marker);
  await seedReport(request, { instrumentId: instrument.id, model: marker, reportType: 'repair', reportDate: '2026-02-01', fields: {}, finalize: true });

  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto(`/#/reports/instrument/${instrument.id}/trend`);

  const toggle = page.locator('.trend-section .trend-toggle');
  await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  await expect(page.getByTestId('trend-section')).toBeInViewport();

  // Without the link the section is open too (SL-241: the work timeline replaced Report history, so it shows without a tap).
  await page.goto('/#/new');
  await page.goto(`/#/reports/instrument/${instrument.id}`);
  await expect(page.locator('.trend-section .trend-toggle')).toHaveAttribute('aria-expanded', 'true');
});
