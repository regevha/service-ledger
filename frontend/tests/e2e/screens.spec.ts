import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import type { APIRequestContext, Page } from '@playwright/test';
import { test, expect } from '@playwright/test';
import { API_BASE, okJson, seedReport } from './helpers/api';
import { createNumericModel } from './numeric-fixture';
import { TIMEOUT } from './timeouts';

// Screenshots of every screen for a UX review (SL-190). Not a test of behaviour: it seeds a small set of invented
// data, opens each screen at desktop, iPad mini and phone widths, and saves a full-page picture of each into
// screens/ (uploaded by the "Screenshots for UX review" workflow). Runs only in the `screens` project, which
// exists only with E2E_SCREENS=1, so the normal suite never runs it. Invented names and serials only.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const NO_FACE = path.join(__dirname, 'photo-fixtures', 'no_face.jpg');
const OUT = path.join(__dirname, '..', '..', 'screens');

const SIZES = [
  { name: 'desktop', width: 1280, height: 800 },
  { name: 'ipad-mini', width: 768, height: 1024 },
  { name: 'phone', width: 390, height: 844 },
] as const;

type Seeded = { reviewId: string; finalizedId: string; trendInstrumentId: string };

/** Invented data: a numeric model with six finalized reports (for the Trend), and two fleet reports with photos. */
async function seed(request: APIRequestContext): Promise<Seeded> {
  const model = await createNumericModel(request, 'Screens-Model');
  let trendInstrumentId = '';
  const dates = ['2025-10-15', '2025-12-15', '2026-02-15', '2026-04-15', '2026-06-15', '2026-08-15'];
  for (const [i, reportDate] of dates.entries()) {
    const seeded = await seedReport(request, {
      model,
      reportType: 'installation_upgrade',
      reportDate,
      fields: {
        baseline_cv_percent: { detector_1: 2.1 + i * 0.2, detector_2: 3.0 + i * 0.15, detector_3: 1.4 + i * 0.1 },
        fluidics_pressure_psi: 4.9 + i * 0.1,
      },
      finalize: true,
    });
    trendInstrumentId = seeded.instrumentId;
  }

  const review = await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: 'Screens Lab Manager', reportDate: '2026-11-20' });
  const finalized = await seedReport(request, {
    model: 'LSRFortessa',
    reportType: 'preventive_maintenance',
    technician: 'Screens Lab Manager',
    reportDate: '2026-10-02',
    finalize: false,
  });
  for (const reportId of [review.reportId, finalized.reportId]) {
    for (let k = 0; k < 2; k++) {
      await okJson(
        await request.post(`${API_BASE}/reports/${reportId}/photos`, { data: readFileSync(NO_FACE), headers: { 'Content-Type': 'image/jpeg' } }),
        'add photo'
      );
    }
  }
  await okJson(await request.post(`${API_BASE}/reports/${finalized.reportId}/finalize`), 'finalize');
  return { reviewId: review.reportId, finalizedId: finalized.reportId, trendInstrumentId };
}

/** Lets the page settle (fonts, lazy thumbnails, charts measured), then saves a full-page picture. */
async function shot(page: Page, size: string, name: string): Promise<void> {
  await page.waitForLoadState('networkidle', { timeout: TIMEOUT.ui }).catch(() => undefined);
  await page.evaluate(() => document.fonts.ready);
  await page.mouse.move(0, 0);
  await page.waitForTimeout(400);
  await page.screenshot({ path: path.join(OUT, size, `${name}.png`), fullPage: true });
}

async function go(page: Page, hash: string, ready?: string): Promise<void> {
  await page.goto(`/${hash}`);
  if (ready) await expect(page.locator(ready).first()).toBeVisible({ timeout: TIMEOUT.ui });
}

test('screenshots of every screen at desktop, iPad mini and phone widths', { tag: '@screens' }, async ({ page, request }) => {
  test.setTimeout(10 * 60_000);
  const s = await seed(request);

  for (const size of SIZES) {
    await page.setViewportSize({ width: size.width, height: size.height });
    const n = size.name;

    await go(page, '#/home');
    await shot(page, n, '01-home');

    await go(page, '#/new');
    await shot(page, n, '02-new-report');

    await go(page, '#/batch');
    await shot(page, n, '03-several-pdfs');

    await go(page, '#/reports', '[data-testid="report-group"], .report-table, .empty-hint');
    await shot(page, n, '04-reports-list');

    await go(page, `#/reports/${s.reviewId}`, '[data-testid="field-list"]');
    await shot(page, n, '05-report-in-review');

    const tile = page.getByTestId('photo-tile').first();
    if (await tile.count()) {
      await tile.click();
      await expect(page.locator('.photo-viewer-img.is-loaded')).toBeVisible({ timeout: TIMEOUT.ui });
      await shot(page, n, '06-photo-viewer');
      await page.keyboard.press('Escape');
    }

    await go(page, `#/reports/${s.finalizedId}`, '[data-testid="field-list"]');
    await shot(page, n, '07-report-finalized');

    await go(page, `#/reports/instrument/${s.trendInstrumentId}`, '[data-testid="trend-section"]');
    const toggle = page.locator('.trend-section .trend-toggle');
    if ((await toggle.count()) && (await toggle.getAttribute('aria-expanded')) === 'false') await toggle.click();
    await shot(page, n, '08-instrument-trend-work-dates');
    const picker = page.locator('[aria-label="Field to chart"]');
    if (await picker.count()) {
      await picker.selectOption('baseline_cv_percent');
      await expect(page.locator('.trend-chart-wrap svg[role="img"]')).toBeVisible({ timeout: TIMEOUT.ui });
      await shot(page, n, '09-instrument-trend-field');
    }

    await go(page, '#/analytics');
    await shot(page, n, '10-analytics');

    await go(page, '#/instruments');
    await shot(page, n, '11-instruments');
    const tabs = page.getByRole('tablist', { name: 'Instruments, models, makers or places' }).getByRole('tab');
    for (const [label, file] of [['Models', '12-models'], ['Makers', '13-makers'], ['Places', '14-places']] as const) {
      const tab = tabs.filter({ hasText: label });
      if (await tab.count()) {
        await tab.first().click();
        await shot(page, n, file);
      }
    }

    await go(page, '#/templates');
    await shot(page, n, '15-templates');

    for (const section of ['export', 'aliases', 'appearance', 'accuracy', 'translation-review', 'email']) {
      await go(page, `#/admin/${section}`);
      await shot(page, n, `16-admin-${section}`);
    }

    await go(page, '#/more');
    await shot(page, n, '17-more');
  }
});
