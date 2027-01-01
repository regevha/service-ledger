import { type APIRequestContext, type Page } from '@playwright/test';
import { test, expect } from './coverage';
import { createNumericTemplate } from './numeric-fixture';
import { TIMEOUT } from './timeouts';
import { startEditing } from './edit-helper';
import { seedReport, API_BASE } from './helpers/api';
import { openTrendFold, showTrendChart } from './helpers/ui';

// Phone review of 2026-10-25 (Galaxy A55, 412 x 915): bugs and filter defaults.

const PHONE = { width: 412, height: 915 };

async function newInstrument(request: APIRequestContext, marker: string): Promise<string> {
  const res = await request.post(`${API_BASE}/instruments`, {
    data: { name: marker, model: marker, manufacturer: 'E2E Maker', serial_number: `SN-${marker}` },
  });
  expect(res.status()).toBe(201);
  await createNumericTemplate(request, marker);
  return (await res.json()).id as string;
}

async function openInstrument(page: Page, instrumentId: string) {
  await page.goto('/#/new');
  await page.getByTestId('tab-reports').click();
  const bar = page.locator('button:has-text("Show filters")');
  if (await bar.count()) await bar.click();
  await page.getByLabel('Instrument', { exact: true }).selectOption(instrumentId);
  await page.click('button:has-text("View instrument details")');
}

async function seedFinalized(
  request: APIRequestContext,
  opts: { instrumentId: string; model: string; fields: Record<string, unknown>; reportDate: string }
): Promise<string> {
  const { reportId } = await seedReport(request, { ...opts, reportType: 'installation_upgrade', finalize: true });
  return reportId;
}

test.describe('filters on a phone', { tag: '@phone' }, () => {

  test('Reports and Analytics start with the filters folded, and From / To are labelled when opened', async ({ page }) => {
    for (const tab of ['reports', 'analytics']) {
      await page.goto(`/#/${tab}`);
      await expect(page.locator('.filters-summary-text')).toHaveText('No filters', { timeout: TIMEOUT.ui });
      await expect(page.getByLabel('Lab manager', { exact: true })).toHaveCount(0);
    }
    await page.goto('/#/reports');
    await page.click('button:has-text("Show filters")');
    const labels = page.locator('.date-pair-label');
    await expect(labels).toHaveText(['From', 'To']);
    await expect(labels.first()).toBeVisible();
  });

  test('a choice made on the phone is kept: opened stays opened after a reload', async ({ page }) => {
    await page.goto('/#/reports');
    await page.click('button:has-text("Show filters")');
    await page.reload();
    await expect(page.getByLabel('Lab manager', { exact: true })).toBeVisible();
  });
});

test('on a wide screen the filters still start open and the From / To captions are not shown', async ({ page }) => {
  // Below 1000px the filters are a row above the list (no captions); from 1000px they are a column, which
  // labels the two dates, so the no-captions check uses a width in between.
  await page.setViewportSize({ width: 900, height: 800 });
  await page.goto('/#/reports');
  await expect(page.getByLabel('Lab manager', { exact: true })).toBeVisible({ timeout: TIMEOUT.ui });
  await expect(page.locator('.date-pair-label').first()).toBeHidden();
});

test.describe('a finalized report on a phone', { tag: '@phone' }, () => {

  test('the date is drawn once and a long text is shown whole', async ({ page, request }) => {
    const marker = `E2E-Phone-Read-${Date.now()}`;
    const instrumentId = await newInstrument(request, marker);
    const longText = Array.from({ length: 40 }, (_, i) => `line ${i + 1} of a long maintenance narrative`).join(' ');
    const reportId = await seedFinalized(request, {
      instrumentId,
      model: marker,
      fields: { cst_beads_lot: longText },
      reportDate: '2026-09-08',
    });
    await page.goto(`/#/reports/${reportId}`);
    await expect(page.locator('[data-testid="field-list"][data-read-only="true"]').first()).toBeVisible({ timeout: TIMEOUT.ui });

    // The browser's own date box stays invisible, so only the app's YYYY-MM-DD text shows.
    const native = page.locator('.date-input-native').first();
    expect(await native.evaluate((el) => getComputedStyle(el).opacity)).toBe('0');
    await expect(page.locator('.date-input input[type="text"]').first()).toHaveValue('2026-09-08');

    // Nothing is cut off: the box is as tall as its text.
    const box = page.locator('[data-testid="field-list"][data-read-only="true"] textarea').first();
    await expect(box).toHaveValue(longText);
    // The box re-fits when the font loads, so wait for it to settle instead of reading it once.
    await expect.poll(() => box.evaluate((el) => el.scrollHeight - el.clientHeight)).toBeLessThanOrEqual(1);
    const client = await box.evaluate((el) => el.clientHeight);
    expect(client).toBeGreaterThan(100);

    // Editing brings the normal, resizable box back.
    await startEditing(page);
    const editBox = page.getByTestId('field-list').locator('textarea').first();
    const editHeight = await editBox.evaluate((el) => el.clientHeight);
    expect(editHeight).toBeLessThan(client);
  });
});

test.describe('the instrument page on a phone', { tag: '@phone' }, () => {

  test('the date in the "Most recent activity" tile stays on one line', async ({ page, request }) => {
    const marker = `E2E-Phone-Tile-${Date.now()}`;
    const instrumentId = await newInstrument(request, marker);
    await seedFinalized(request, { instrumentId, model: marker, fields: { fluidics_pressure_psi: 6 }, reportDate: '2026-10-25' });
    await openInstrument(page, instrumentId);
    const tile = page.locator('.stat-tile', { hasText: 'Most recent activity' }).locator('.stat-value');
    await expect(tile).toContainText('Oct 25, 2026');
    // One line, whatever the font: all the text's pieces share the same top edge.
    const lines = await tile.evaluate((el) => {
      const range = document.createRange();
      range.selectNodeContents(el);
      return new Set([...range.getClientRects()].map((r) => Math.round(r.top))).size;
    });
    expect(lines).toBe(1);
  });
});

for (const [name, first, second, below] of [
  ['falls into', 10, 6, true],
  ['rises into', 6, 10, false],
] as const) {
  test(`trend chart: the end label is not on the line when the line ${name} the last point`, async ({ page, request }) => {
    const marker = `E2E-Phone-Label-${name.replace(' ', '')}-${Date.now()}`;
    const instrumentId = await newInstrument(request, marker);
    await seedFinalized(request, { instrumentId, model: marker, fields: { fluidics_pressure_psi: first }, reportDate: '2026-05-01' });
    await seedFinalized(request, { instrumentId, model: marker, fields: { fluidics_pressure_psi: second }, reportDate: '2026-06-01' });
    await openInstrument(page, instrumentId);
    await openTrendFold(page);
    await page.locator('[aria-label="Field to chart"]').selectOption('fluidics_pressure_psi');
    await showTrendChart(page);
    const label = page.locator('.trend-end-label');
    await expect(label).toBeVisible();
    const lastDot = page.locator('.trend-chart-wrap svg circle').last();
    const [l, d] = await Promise.all([label.boundingBox(), lastDot.boundingBox()]);
    const labelMid = l!.y + l!.height / 2;
    const dotMid = d!.y + d!.height / 2;
    if (below) expect(labelMid).toBeGreaterThan(dotMid);
    else expect(labelMid).toBeLessThan(dotMid);
  });
}

test('a table that scrolls sideways shows soft edges (a hint that there is more)', async ({ page, request }) => {
  const marker = `E2E-Phone-Hint-${Date.now()}`;
  const instrumentId = await newInstrument(request, marker);
  await seedFinalized(request, { instrumentId, model: marker, fields: { fluidics_pressure_psi: 5 }, reportDate: '2026-05-01' });
  await seedFinalized(request, { instrumentId, model: marker, fields: { fluidics_pressure_psi: 6 }, reportDate: '2026-06-01' });
  await openInstrument(page, instrumentId);
  await openTrendFold(page);
  // The trend opens on the work dates, with their table under the timeline.
  const wrap = page.locator('.trend-table-wrap').first();
  await expect(wrap).toBeVisible();
  expect(await wrap.evaluate((el) => getComputedStyle(el).backgroundImage)).toContain('gradient');
});

// This file's other specs run at desktop width in the chromium project, so this one asks for a phone.
test.describe('on a phone', () => {
  test.use({ viewport: PHONE });

  test('the Trend section starts open on a phone, can be folded, and its table is capped to a few rows', async ({ page, request }) => {
    const marker = `E2E-Phone-Fold-${Date.now()}`;
    const instrumentId = await newInstrument(request, marker);
    for (let m = 1; m <= 9; m++) {
      await seedFinalized(request, { instrumentId, model: marker, fields: { fluidics_pressure_psi: 5 + m }, reportDate: `2026-0${m}-01` });
    }
    await openInstrument(page, instrumentId);

    // Open at first (SL-241: the work timeline replaced Report history, so it shows without a tap); the toggle folds it.
    const toggle = page.locator('.trend-section .trend-toggle');
    await expect(toggle).toHaveAttribute('aria-expanded', 'true');
    await toggle.click();
    await expect(toggle).toHaveAttribute('aria-expanded', 'false');
    await expect(page.locator('.trend-table-wrap')).toHaveCount(0);
    await expect(page.locator('[aria-label="Field to chart"]')).toHaveCount(0);

    await toggle.click();
    await expect(toggle).toHaveAttribute('aria-expanded', 'true');
    const wrap = page.locator('.trend-table-wrap').first();
    await expect(wrap).toBeVisible();
    // Nine rows, but the table only takes about four rows of the page and scrolls inside itself.
    const [box, scrollH] = await Promise.all([wrap.boundingBox(), wrap.evaluate((el) => el.scrollHeight)]);
    expect(box!.height).toBeLessThan(220);
    expect(scrollH).toBeGreaterThan(box!.height);
  });
});
