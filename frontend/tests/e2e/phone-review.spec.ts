import { type APIRequestContext } from '@playwright/test';
import { test, expect } from './coverage';
import { uniqueFixture } from './unique-upload';
import { draftActions, draftSaved } from './finalize-helper';
import { createNumericTemplate } from './numeric-fixture';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { TIMEOUT } from './timeouts';
import { seedReport, API_BASE } from './helpers/api';

// Phone review of 2026-10-25, items 9, 10, 12 and 13: long notices fold to two lines, the save bar
// is one row, the report header is compact and says what the report is.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURE = path.join(__dirname, 'fixtures', 'synthetic-confident-scan.pdf');

async function reachReview(page: import('@playwright/test').Page) {
  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  await page.getByTestId('intake-file-input').setInputFiles(uniqueFixture(FIXTURE));
  await page.getByTestId('intake-upload').click();
  await page.waitForSelector('[data-testid="field-list"], [data-testid="intake-error"]', { timeout: TIMEOUT.flow });
  await expect(page.locator('#placeholder-notice')).toBeVisible();
}

async function seedFinalized(request: APIRequestContext, marker: string): Promise<{ reportId: string; instrumentName: string }> {
  await request.post(`${API_BASE}/instruments`, {
    data: { name: marker, model: marker, manufacturer: 'E2E Maker', serial_number: `SN-${marker}` },
  });
  await createNumericTemplate(request, marker);
  const { reportId } = await seedReport(request, {
    model: marker,
    reportType: 'installation_upgrade',
    fields: { fluidics_pressure_psi: 6 },
    reportDate: '2026-09-08',
    finalize: true,
  });
  return { reportId, instrumentName: marker };
}

test.describe('on a phone', { tag: '@phone' }, () => {

  test('a long notice shows two lines and a More button that opens it', async ({ page }) => {
    // A narrow phone, so the notice is more than two lines whatever the fonts of the machine are.
    await page.setViewportSize({ width: 360, height: 800 });
    await reachReview(page);
    const text = page.locator('#placeholder-notice .notice-text');
    const more = page.locator('#placeholder-notice .notice-more');
    const folded = await text.evaluate((el) => ({ scroll: el.scrollHeight, client: el.clientHeight }));
    expect(folded.scroll).toBeGreaterThan(folded.client + 1);
    await expect(more).toHaveText('More');
    await more.click();
    await expect(more).toHaveText('Less');
    const open = await text.evaluate((el) => ({ scroll: el.scrollHeight, client: el.clientHeight }));
    expect(open.scroll).toBeLessThanOrEqual(open.client + 1);
    await more.click();
    await expect(more).toHaveText('More');
  });

  test('the save status and the primary action fit in one row', async ({ page }) => {
    await reachReview(page);
    const bar = draftActions(page);
    const editable = page.getByTestId('field-list').locator('textarea').first();
    await editable.fill('Edited on the phone');
    const saved = draftSaved(page);
    await expect(saved).toHaveText('✓ Saved');
    const action = bar.getByRole('button').last();
    const [barBox, savedBox, actionBox] = await Promise.all([bar.boundingBox(), saved.boundingBox(), action.boundingBox()]);
    const mid = (box: NonNullable<typeof barBox>) => box.y + box.height / 2;
    expect(Math.abs(mid(savedBox!) - mid(actionBox!))).toBeLessThan(3);
    expect(barBox!.height).toBeLessThan(70);
    expect(actionBox!.x + actionBox!.width).toBeLessThanOrEqual(page.viewportSize()!.width);
  });

  test('a saved report: Back and the ⋯ menu share a row, the instrument is a link in the heading, the heading says what it is', async ({ page, request }) => {
    const { reportId, instrumentName } = await seedFinalized(request, `E2E-Phone-Head-${Date.now()}`);
    await page.goto(`/#/reports/${reportId}`);
    const del = page.locator('.review-header').getByRole('button', { name: 'Report actions' });
    await expect(del).toBeVisible({ timeout: TIMEOUT.ui });
    const [back, delBox] = await Promise.all([page.getByRole('button', { name: 'Back to reports' }).boundingBox(), del.boundingBox()]);
    expect(Math.abs(back!.y - delBox!.y)).toBeLessThan(3);
    expect(back!.height).toBe(44);
    expect(back!.width).toBe(44);
    expect(delBox!.height).toBe(44);
    expect(delBox!.width).toBe(44);
    // No full-width button any more: the instrument is a link on the line under the heading.
    await expect(page.locator('.detail-nav-row button:has-text("View instrument")')).toHaveCount(0);
    await expect(page.locator('.report-heading-meta .link-button')).toBeVisible();
    await expect(page.locator('.report-heading-meta')).toContainText(instrumentName);
    await expect(page.locator('.report-heading-meta')).toContainText('08/09/2026 · Finalized');
  });
});

test('on a wide screen the notice is whole, there is no More button, and the review action shows its full label', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await reachReview(page);
  const text = page.locator('#placeholder-notice .notice-text');
  const m = await text.evaluate((el) => ({ scroll: el.scrollHeight, client: el.clientHeight }));
  expect(m.scroll).toBeLessThanOrEqual(m.client + 1);
  await expect(page.locator('#placeholder-notice .notice-more')).toBeHidden();
  await expect(draftActions(page).getByRole('button')).toHaveText(/^(Review \d+ fields?|Confirm & finish)$/);
});
