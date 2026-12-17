import { test, expect } from './coverage';
import { TIMEOUT } from './timeouts';
import { API_BASE, seedReport } from './helpers/api';
import { showFlatList } from './helpers/ui';

// Phone review 2 (2026-10-26), the third group: one sort menu, the page without a card inside a card,
// Delete in a menu on Instruments, a tidy Templates header, Analytics bars with the number on the name's line,
// and the wording of the upload box.


test.describe('on a phone', { tag: '@phone' }, () => {

  test('Reports: one Sort by menu replaces the row of column names, and it sorts', async ({ page, request }) => {
    await request.post(`${API_BASE}/reports`, { data: { technician_name: `E2E-Sort-${Date.now()}` } });
    await page.goto('/#/reports');
    await showFlatList(page);
    const select = page.getByTestId('sort-select');
    await expect(select).toBeVisible({ timeout: TIMEOUT.ui });
    await expect(page.locator('.report-row-head')).toBeHidden();
    await select.selectOption('date:desc');
    await expect(page.locator('[data-testid="result-count"]')).toContainText('sorted by report date');
    await select.selectOption('');
    await expect(page.locator('[data-testid="result-count"]')).not.toContainText('sorted by');
  });

  test('the page is not a card inside a card: the content uses the whole width', async ({ page }) => {
    await page.goto('/#/reports');
    const box = await page.locator('.app-shell').boundingBox();
    expect(box!.x).toBeLessThan(1);
    expect(box!.width).toBeGreaterThan(page.viewportSize()!.width - 1); // the emulated phone's own width
  });

  test('Instruments: Delete is in a ⋯ menu, and still asks before deleting', async ({ page }) => {
    await page.goto('/#/instruments');
    await expect(page.getByTestId('instrument-row').first()).toBeVisible({ timeout: TIMEOUT.ui });
    await expect(page.getByRole('button', { name: 'Delete', exact: true })).toHaveCount(0);
    await page.getByRole('button', { name: /^More actions for/ }).first().click();
    await page.getByRole('menuitem', { name: 'Delete' }).click();
    await expect(page.locator('.banner-warn, [role="alertdialog"]').first()).toBeVisible();
  });

  test('Templates: the title has its own line and Compare, field aliases, export and import are in the menu', async ({ page }) => {
    await page.goto('/#/templates');
    const title = page.locator('.templates-head .section-title');
    await expect(title).toBeVisible({ timeout: TIMEOUT.ui });
    const newBtn = page.getByRole('button', { name: '+ New template' });
    const [t, n] = await Promise.all([title.boundingBox(), newBtn.boundingBox()]);
    expect(n!.y).toBeGreaterThan(t!.y + t!.height - 1); // under the title, not beside it
    await expect(page.locator('#compare-templates')).toHaveCount(0);
    await page.getByRole('button', { name: 'More template actions' }).click();
    await expect(page.getByRole('menuitem')).toHaveText(['Compare templates', 'Field aliases', 'Export templates', 'Import templates']);
  });

  test('Analytics bars: the number is on the name line, the bar under it, and an empty bar is just "none"', async ({ page }) => {
    await page.goto('/#/analytics');
    const toggle = page.locator('.chart-toggle', { hasText: 'Finalized reports per instrument' }).first();
    await expect(toggle).toBeVisible({ timeout: TIMEOUT.ui });
    if ((await toggle.getAttribute('aria-expanded')) !== 'true') await toggle.click();
    // The table comes first: the model, institution and serial sit under the name, and the switch scrolls away.
    const table = page.getByTestId('reports-per-instrument-table');
    await expect(table.locator('.count-sub').first()).toBeVisible();
    await expect(table.locator('thead .count-wide').first()).toBeHidden();
    const viewSwitch = page.getByRole('group', { name: 'Show reports per instrument as' });
    await expect(viewSwitch).toHaveCSS('position', 'static');
    await viewSwitch.getByRole('button', { name: 'Chart' }).click();
    const row = page.getByTestId('reports-per-instrument-chart').locator('.bar-row').first();
    await expect(row).toBeVisible();
    const [label, value, track] = await Promise.all([
      row.locator('.bar-row-label').boundingBox(),
      row.locator('.bar-value').boundingBox(),
      row.locator('.bar-track').boundingBox(),
    ]);
    expect(Math.abs(label!.y - value!.y)).toBeLessThan(label!.height); // same line
    expect(value!.x).toBeGreaterThan(label!.x);
    if (track) expect(track.y).toBeGreaterThan(label!.y + 8);
    const empty = page.locator('.bar-row-empty .bar-track');
    for (let i = 0; i < (await empty.count()); i++) await expect(empty.nth(i)).toBeHidden();
  });

  test('New report: the upload box talks about taking a photo', async ({ page }) => {
    await page.goto('/#/new');
    await expect(page.getByRole('button', { name: 'Take photo' })).toBeVisible();
    await expect(page.getByRole('button', { name: /Choose files/ })).toBeVisible();
  });
});

test('on a wide screen: Delete is a button, the list has a sort row, and the picker supports dropping files', async ({ page, request }) => {
  // The sort row only shows above a list with reports in it.
  await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: `E2E-WideSort-${Date.now()}` });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto('/#/instruments');
  await expect(page.getByRole('button', { name: 'Delete', exact: true }).first()).toBeVisible({ timeout: TIMEOUT.ui });
  await page.goto('/#/reports');
  await showFlatList(page);
  await expect(page.locator('.sort-select-wrap')).toBeHidden();
  await expect(page.getByTestId('sort-date')).toBeVisible({ timeout: TIMEOUT.ui });
  await page.goto('/#/new');
  await expect(page.getByRole('button', { name: /Choose files/ })).toContainText('Drop anywhere');
});
