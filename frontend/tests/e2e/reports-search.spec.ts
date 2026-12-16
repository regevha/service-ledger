import { test, expect } from './coverage';
import { startEditing } from './edit-helper';
import { TIMEOUT } from './timeouts';
import { finalizeFromReview } from './finalize-helper';
import { seedReport } from './helpers/api';

// The reports search/list screen (§7/§9) — filters, the empty state, and the
// click-through into the review screen for an already-created report.
//
// Report rows are seeded directly against the API rather than through the
// upload UI (already covered by happy-path/manual-confirm.spec.ts): this
// suite has no per-test truncation, so every spec's lab manager (seedReport's
// `technician`, set on a throwaway unit) is a unique marker string, and
// assertions look for that marker among the visible rows rather than asserting
// an absolute row count — which stays correct regardless of what other specs
// in the same run created.

test.describe('reports search screen', () => {
  test('filters by report type and status, and shows an empty state', async ({ page, request }) => {
    const marker = `E2E-Search-${Date.now()}`;
    await seedReport(request, { model: 'FACSDiscover S8', reportType: 'installation_upgrade', technician: marker, finalize: true });

    await page.goto('/#/new');
    await page.getByTestId('tab-reports').click();
    await page.waitForSelector('.report-table, .empty-hint');

    // No filters: the seeded row is visible somewhere in the table.
    await expect(page.getByTestId('report-row').filter({ hasText: marker })).toBeVisible();

    // Matching filters keep it.
    await page.getByLabel('Report type', { exact: true }).selectOption('installation_upgrade');
    await page.getByLabel('Status', { exact: true }).selectOption('finalized');
    await expect(page.getByTestId('report-row').filter({ hasText: marker })).toBeVisible();

    // Scoped to this test's own marker: the report above is finalized, so
    // filtering to "classified" while still searching for its technician
    // marker must match nothing. (An unscoped "classified" filter is not
    // reliably empty: other specs can leave confirmed-but-unextracted
    // reports in that status, depending on run order.) Proves the empty
    // state renders and the export link (tied 1:1 to a non-empty result set)
    // disappears with it.
    await page.getByLabel('Report type', { exact: true }).selectOption('');
    await page.getByLabel('Status', { exact: true }).selectOption('classified');
    await page.locator('input[aria-label="Lab manager"]').fill(marker);
    await expect(page.getByTestId('report-row')).toHaveCount(0);
    await expect(page.locator('.empty-hint')).toBeVisible();
    await expect(page.locator('a.btn:has-text("Export CSV")')).toHaveCount(0);

    await page.click('button:has-text("Clear filters")');
    await expect(page.getByTestId('report-row').filter({ hasText: marker })).toBeVisible();
  });

  test('filters by technician with a case-insensitive partial match', async ({ page, request }) => {
    // Two distinct markers sharing no substring, so filtering by a piece of
    // one can only ever surface that row — proves the ILIKE partial match
    // (§7) narrows the list rather than just happening to include both.
    const marker = `E2E-Tech-Match-${Date.now()}`;
    const otherMarker = `E2E-Tech-Other-${Date.now()}`;
    await seedReport(request, { model: 'FACSDiscover S8', reportType: 'installation_upgrade', technician: marker, finalize: true });
    await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: otherMarker, finalize: true });

    await page.goto('/#/new');
    await page.getByTestId('tab-reports').click();
    await page.waitForSelector('.report-table, .empty-hint');
    await expect(page.getByTestId('report-row').filter({ hasText: marker })).toBeVisible();
    await expect(page.getByTestId('report-row').filter({ hasText: otherMarker })).toBeVisible();

    // A lowercased substring of just one marker's distinguishing part — the
    // input is debounced (300ms), so wait for the list to actually narrow
    // rather than asserting immediately after typing.
    await page.fill('input[aria-label="Lab manager"]', 'tech-match');
    await expect(page.getByTestId('report-row').filter({ hasText: marker })).toBeVisible();
    await expect(page.getByTestId('report-row').filter({ hasText: otherMarker })).toHaveCount(0);

    await page.click('button:has-text("Clear filters")');
    await expect(page.locator('input[aria-label="Lab manager"]')).toHaveValue('');
    await expect(page.getByTestId('report-row').filter({ hasText: otherMarker })).toBeVisible();
  });

  test('opens a report, hides finalize while finalized, offers it again once Edit reopens it, and back-navigates', async ({ page, request }) => {
    const marker = `E2E-Detail-${Date.now()}`;
    await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker, finalize: true });

    await page.goto('/#/new');
    await page.getByTestId('tab-reports').click();
    await page.waitForSelector('.report-table');
    await page.click(`[data-testid="report-row"]:has-text("${marker}")`);

    await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.ui });
    await expect(page.locator('.report-heading-meta')).toContainText('Finalized');
    // A finalized report opens read-only, with nothing to save or finalize: finalize_report (backend §9) 409s
    // outside extracted/in_review, so the button is withheld rather than surfacing that error after the click.
    await expect(page.locator('button:has-text("Save corrections")')).toHaveCount(0);
    await expect(page.locator('button:has-text("Save & finalize report")')).toHaveCount(0);
    // Edit reopens it (issue #504): back in review, with the normal actions.
    await startEditing(page);
    await expect(page.locator('.report-heading-meta')).toContainText('In review');
    await expect(page.locator('button:has-text("Save corrections")')).toBeVisible();
    await expect(page.locator('button:has-text("Save & finalize report")')).toBeVisible();

    await page.click('.back-link');
    await expect(page.locator('.report-table')).toBeVisible();
    await expect(page.getByTestId('report-row').filter({ hasText: marker })).toBeVisible();
  });

  test('a report still in "extracted" status can be finalized from the detail view', async ({ page, request }) => {
    const marker = `E2E-Finalize-${Date.now()}`;
    await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker, finalize: false });

    await page.goto('/#/new');
    await page.getByTestId('tab-reports').click();
    await page.waitForSelector('.report-table');
    await page.click(`[data-testid="report-row"]:has-text("${marker}")`);

    await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.ui });
    await expect(page.locator('.report-heading-meta')).toContainText('Ready to check');
    const finalizeButton = page.locator('button:has-text("Save & finalize report")');
    await expect(finalizeButton).toBeVisible();

    await finalizeFromReview(page);
    await expect(page.locator('.report-heading-meta')).toContainText('Finalized', { timeout: TIMEOUT.ui });
    await expect(page.locator('button:has-text("Save & finalize report")')).toHaveCount(0);
  });
});
