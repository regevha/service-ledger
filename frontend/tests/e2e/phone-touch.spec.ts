import { test, expect } from './coverage';
import { TIMEOUT } from './timeouts';
import { API_BASE } from './helpers/api';
import { showFlatList, tabTestId } from './helpers/ui';

// Phone review of 2026-10-25, item 8 and 19: controls are big enough for a thumb, the tab labels are
// readable, and the keyboard leaves serial and part numbers alone.

// The bottom bar's tabs; Admin sits behind the More tab on a phone, and Templates and Instruments are Admin sections
// (SL-240: they have no tab of their own).
const TABS = ['New report', 'Reports', 'Analytics'];
const ADMIN_SECTIONS = ['templates', 'instruments'] as const;

async function tooSmall(page: import('@playwright/test').Page): Promise<string[]> {
  return page.evaluate(() => {
    const out: string[] = [];
    const sel = "button, select, input:not([type=checkbox]):not([type=radio]):not([type=file]):not([type=hidden]):not(.date-input-native)";
    for (const el of document.querySelectorAll(sel)) {
      const r = el.getBoundingClientRect();
      const s = getComputedStyle(el);
      if (r.width === 0 || r.height === 0 || s.visibility === 'hidden' || s.display === 'none') continue;
      if (el.closest('.tag-chip')) continue; // the tiny remove x inside a chip is not a primary control
      // The Edit / "…" buttons on a list card are deliberately slimmer: 36px, with a gap between them.
      const min = el.closest('.template-row-actions') ? 35.5 : 43.5;
      if (r.height < min) out.push(`${el.tagName.toLowerCase()} ${Math.round(r.width)}x${Math.round(r.height)} "${(el.textContent || el.getAttribute('aria-label') || '').trim().slice(0, 24)}"`);
    }
    return out;
  });
}

test.describe('on a phone', { tag: '@phone' }, () => {

  test('buttons, selects and text boxes are at least 44px high on every tab', async ({ page, request }) => {
    // A report in the list, so the sort buttons above the cards are measured too.
    await request.post(`${API_BASE}/reports`, { data: {} });
    const measure = async (screen: string) => {
      await page.waitForLoadState('networkidle');
      // Open the filters where there are some, so their controls are measured too.
      const show = page.locator('button:has-text("Show filters")');
      if (await show.count()) await show.first().click();
      if (screen === 'Reports') await showFlatList(page);
      if (screen === 'Reports') await expect(page.locator('.sort-select').first()).toBeVisible();
      expect(await tooSmall(page), screen).toEqual([]);
    };
    await page.goto('/#/new');
    for (const tab of TABS) {
      await page.getByTestId(tabTestId(tab)).click();
      // The tab is selected and its data has arrived, so every control is on the page to be measured.
      await expect(page.getByRole('navigation', { name: 'Main' }).locator('[aria-current="page"]')).toContainText(tab);
      await measure(tab);
    }
    await page.getByTestId('tab-more').click();
    await page.getByTestId('more-screen-admin').click();
    await expect(page.locator('.view-tab.within')).toContainText('More');
    await measure('Admin');
    for (const section of ADMIN_SECTIONS) {
    // On a phone the menu beside a tool is hidden: Back to Admin, then the next card (SL-248).
    if (await page.getByTestId('admin-back').isVisible()) await page.getByTestId('admin-back').click();
      await page.getByTestId(`admin-nav-${section}`).click();
      await expect(page.getByTestId(`admin-nav-${section}`)).toHaveAttribute('aria-current', 'page');
      await measure(`Admin > ${section}`);
    }
  });

  test('the tab labels are readable and all four still fit without the page scrolling sideways', async ({ page }) => {
    await page.goto('/#/new');
    const size = await page.locator('.view-tab:visible').first().evaluate((el) => parseFloat(getComputedStyle(el).fontSize));
    expect(size).toBeGreaterThanOrEqual(12);
    const fits = await page.evaluate(() => {
      const tabs = document.querySelector('.view-tabs')!;
      return { scroll: tabs.scrollWidth, client: tabs.clientWidth, doc: document.documentElement.scrollWidth, vw: document.documentElement.clientWidth };
    });
    expect(fits.scroll).toBeLessThanOrEqual(fits.client + 1);
    expect(fits.doc).toBeLessThanOrEqual(fits.vw);
  });

  test('a serial number box asks the keyboard for capitals and no correction', async ({ page }) => {
    await page.goto('/#/admin/instruments');
    await page.click('button:has-text("New instrument")');
    const serial = page.locator('label', { hasText: 'Serial number' }).locator('input');
    await expect(serial).toHaveAttribute('autocapitalize', 'characters');
    await expect(serial).toHaveAttribute('autocorrect', 'off');
    await expect(serial).toHaveAttribute('spellcheck', 'false');
  });
});

test('on a wide screen the compact buttons are unchanged', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/#/admin/templates');
  const small = page.locator('.btn.small').first();
  await expect(small).toBeVisible({ timeout: TIMEOUT.ui });
  expect((await small.boundingBox())!.height).toBeLessThan(40);
});
