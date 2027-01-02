import { test, expect } from './coverage';
import { seedReport } from './helpers/api';
import { openAdminSection, showFlatList, tabTestId } from './helpers/ui';

// Layout regressions from the 2026-10-24 UI review: the table captions must sit
// over their columns (header and rows are separate grids, so an "auto" column
// used to size itself per row), and a phone-width screen must not scroll sideways
// (the tabs are wider than a phone).

async function maxColumnDrift(page: import('@playwright/test').Page, head: string, body: string) {
  return page.evaluate(
    ([h, b]) => {
      const lefts = (el: Element) => [...el.children].map((c) => Math.round(c.getBoundingClientRect().left));
      const headEl = document.querySelector(h);
      const rows = [...document.querySelectorAll(b)];
      if (!headEl || rows.length === 0) return null;
      const headLefts = lefts(headEl);
      return Math.max(...headLefts.flatMap((x, i) => rows.map((r) => Math.abs(lefts(r)[i] - x))));
    },
    [head, body]
  );
}

for (const width of [1440, 1100]) {
  test(`table captions line up with their columns at ${width}px`, async ({ page, request }) => {
    // The Reports table needs a row to measure; nothing else in the run is relied on to leave one.
    await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: `E2E-TableLayout-${Date.now()}` });
    await page.setViewportSize({ width, height: 900 });
    await page.goto('/#/new');

    await openAdminSection(page, 'instruments');
    await expect(page.getByTestId('instrument-row').first()).toBeVisible();
    expect(await maxColumnDrift(page, '.instrument-row.template-row-head', '[data-testid="instrument-row"]')).toBe(0);

    await page.getByTestId('tab-reports').click();
    await showFlatList(page);
    await expect(page.getByTestId('report-row').first()).toBeVisible();
    expect(await maxColumnDrift(page, '.report-row-head', '[data-testid="report-row"]')).toBe(0);
  });
}

test('no screen scrolls sideways at phone width', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/#/new');
  const noSideScroll = async (screen: string) => {
    const [scrollWidth, innerWidth] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
    expect(scrollWidth, screen).toBeLessThanOrEqual(innerWidth);
  };
  for (const tab of ['New report', 'Reports', 'Analytics', 'More']) {
    await page.getByTestId(tabTestId(tab)).click();
    await noSideScroll(`${tab} tab`);
  }
  // Admin sits behind the More tab on a phone; Templates and Instruments are Admin sections (SL-240).
  await page.getByTestId('more-screen-admin').click();
  await noSideScroll('Admin');
  for (const section of ['templates', 'instruments'] as const) {
    // On a phone the menu beside a tool is hidden: Back to Admin, then the next card (SL-248).
    if (await page.getByTestId('admin-back').isVisible()) await page.getByTestId('admin-back').click();
    await page.getByTestId(`admin-nav-${section}`).click();
    await expect(page.getByTestId(`admin-nav-${section}`)).toHaveAttribute('aria-current', 'page');
    await noSideScroll(`Admin > ${section}`);
  }
});

test('the Reports search box is styled like the other filters', async ({ page }) => {
  await page.goto('/#/new');
  await page.getByTestId('tab-reports').click();
  const [search, lab] = await Promise.all([
    page.locator('input[type="search"]').evaluate((e) => getComputedStyle(e).borderRadius),
    page.locator('.filter-row select').first().evaluate((e) => getComputedStyle(e).borderRadius),
  ]);
  expect(search).toBe(lab);
});

test('a template with a seeded choice field can be opened and saved', async ({ page }) => {
  await page.goto('/#/new');
  await openAdminSection(page, 'templates');
  // The generic repair row (any model) carries the fault_category choice field.
  const row = page.getByTestId('template-row').filter({ hasText: 'Malfunction / repair' }).filter({ hasText: '(any model)' }).first();
  await row.getByRole('button', { name: 'Edit' }).click();
  await expect(page.getByText('needs at least one option')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Save changes' })).toBeEnabled();
});
