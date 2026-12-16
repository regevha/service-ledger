import { type APIRequestContext } from '@playwright/test';
import { test, expect } from './coverage';
import { API_BASE, seedReport } from './helpers/api';

// The instrument detail page (App.tsx's InstrumentDetailScreen) — reached
// from the Reports tab's instrument filter via "View instrument details",
// and from a report's own detail view via "View instrument: ...". Neither
// path existed before this: GET /instruments/{id}/trend and
// docs/instrument-timeline-demo.html were the only prior hints this screen
// should exist, and nothing wired either into the running app.
//
// This suite has no per-test truncation, so a unique lab manager marker
// identifies this test's own seeded report regardless of what other specs
// (or earlier runs of this one) left behind on the fixed 3-instrument fleet
// — assertions check that this run's report appears, not exact fleet-wide
// counts, which would be flaky depending on run order. The marker is the
// lab manager of a throwaway copy of the fleet unit (seedReport's `technician`),
// so the page shown is that copy's, under the fleet unit's name.

async function seedFinalizedReport(
  request: APIRequestContext,
  opts: { model: string; serial?: string; reportType: string; technician: string; extractedFields: Record<string, unknown> }
): Promise<{ reportId: string; instrumentId: string }> {
  const { reportId, instrumentId } = await seedReport(request, {
    model: opts.model,
    serial: opts.serial,
    reportType: opts.reportType,
    technician: opts.technician,
    fields: opts.extractedFields,
    finalize: true,
  });
  return { reportId, instrumentId };
}

test('instrument detail page: reached from the reports filter, shows history, and nav stack unwinds correctly', async ({
  page,
  request,
}) => {
  const technician = `E2E-Tech-${Date.now()}`;
  const { instrumentId } = await seedFinalizedReport(request, {
    model: 'FACSAria III',
    // A copy of the seeded unit, by serial: a model alone can match another
    // FACSAria III another spec added.
    serial: 'P900001A0003',
    reportType: 'repair',
    technician,
    extractedFields: { labor_hours: 2, fault_category: 'electronics' },
  });
  const serial = ((await (await request.get(`${API_BASE}/instruments/${instrumentId}`)).json()) as { serial_number: string }).serial_number;

  await page.goto('/#/new');
  await page.getByTestId('tab-reports').click();

  // Filter to this instrument, then follow the new "View instrument
  // details" link the filter row only shows once an instrument is picked.
  await page.getByLabel('Instrument', { exact: true }).selectOption(instrumentId);
  await expect(page.locator('button:has-text("View instrument details")')).toBeVisible();
  await page.click('button:has-text("View instrument details")');

  // ---- Instrument header + stats ----
  // .section-title also now labels the trend chart and the "Report history"
  // heading below it (InstrumentTrendChart.tsx), so the instrument's own
  // name — always the page's first .section-title — needs .first() here.
  await expect(page.locator('.section-title').first()).toContainText('FACSAria III');
  await expect(page.locator('.instrument-meta')).toContainText('FACSAria III');
  await expect(page.locator('.instrument-meta')).toContainText(serial);
  // The header line ends with the unit's lab manager.
  await expect(page.locator('.instrument-meta')).toContainText(`Lab manager: ${technician}`);
  await expect(page.locator('.status-pill.instrument-status-active')).toContainText('Active');

  const reportsOnFile = page.locator('.stat-tile').first().locator('.stat-value');
  await expect(reportsOnFile).toBeVisible();
  // Polled: the tile is visible (showing 0) before the instrument's history has loaded,
  // so a single read straight after toBeVisible() can see the placeholder.
  await expect.poll(async () => Number(await reportsOnFile.textContent())).toBeGreaterThanOrEqual(1);

  // ---- This run's report shows up in the instrument's own history table ----
  const row = page.locator('.instrument-report-row-body', { hasText: technician });
  await expect(row).toBeVisible();
  await expect(row).toContainText('Malfunction / repair');
  await expect(row.locator('.status-pill')).toContainText('Finalized');

  // ---- Opening it, "back" returns to the instrument page, not the list ----
  await row.click();
  await expect(page.getByTestId('field-list')).toBeVisible();
  await expect(page.locator('button:has-text("View instrument: FACSAria III")')).toBeVisible();

  await page.click('button:has-text("← Back to the instrument")');
  await expect(page.locator('.instrument-meta')).toContainText(serial);
  await expect(page.locator('.instrument-report-row-body', { hasText: technician })).toBeVisible();

  // One more "back" from the instrument page returns to the top-level list.
  await page.click('button:has-text("← Back to reports")');
  await expect(page.locator('.filter-row')).toBeVisible();
});

test('a report opened straight from the list still returns to the list, not an instrument page', async ({
  page,
  request,
}) => {
  const technician = `E2E-Tech-List-${Date.now()}`;
  await seedFinalizedReport(request, {
    model: 'LSRFortessa',
    reportType: 'preventive_maintenance',
    technician,
    extractedFields: { labor_hours: 1.5 },
  });

  await page.goto('/#/new');
  await page.getByTestId('tab-reports').click();

  const row = page.getByTestId('report-row').filter({ hasText: technician });
  await expect(row).toBeVisible();
  await row.click();

  await expect(page.locator('button:has-text("View instrument: LSRFortessa")')).toBeVisible();
  await page.click('button:has-text("← Back to reports")');

  // Back at the plain list, not an instrument page.
  await expect(page.locator('.filter-row')).toBeVisible();
  await expect(page.locator('.instrument-meta')).toHaveCount(0);
});
