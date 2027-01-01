import { test, expect } from './coverage';
import { uniqueFixture } from './unique-upload';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { TIMEOUT } from './timeouts';
import { openAdminSection } from './helpers/ui';

// The phone's four tabs (New report, Reports, Analytics, More; SL-240) are a bar at the bottom of the screen with icons; a save shows a short "Saved" message.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURE = path.join(__dirname, 'fixtures', 'synthetic-confident-scan.pdf');

test.describe('on a phone', { tag: '@phone' }, () => {

  test('the tabs are a bar at the bottom, four equal buttons with an icon and a label', async ({ page }) => {
    await page.goto('/#/new');
    // The screen of whichever phone this project emulates (Chromium: 412x915, the WebKit iPhone profile: 390x664).
    const PHONE = page.viewportSize()!;
    const bar = page.getByRole('navigation', { name: 'Main' });
    await expect(bar).toBeVisible();
    const barBox = (await bar.boundingBox())!;
    expect(Math.round(barBox.y + barBox.height)).toBe(PHONE.height); // flush with the bottom edge
    expect(barBox.width).toBe(PHONE.width);
    const tabs = page.locator('.view-tab:visible');
    expect(await tabs.count()).toBe(4);
    const widths = await tabs.evaluateAll((els) => els.map((el) => Math.round(el.getBoundingClientRect().width)));
    expect(Math.max(...widths) - Math.min(...widths)).toBeLessThanOrEqual(1);
    for (let i = 0; i < 4; i++) {
      await expect(tabs.nth(i).locator('svg.tab-icon')).toBeVisible();
      expect((await tabs.nth(i).boundingBox())!.height).toBeGreaterThanOrEqual(55);
    }
    // It stays put while the page scrolls.
    // Admin > Instruments, through More > Admin (Instruments has no tab of its own since SL-240).
    await openAdminSection(page, 'instruments');
    // Whether the page is long enough to scroll depends on how many instruments exist, so a tall block is added:
    // the test is about the bar staying put, not about the data (an empty database used to fail it).
    await page.evaluate(() => {
      const spacer = document.createElement('div');
      spacer.style.height = '3000px';
      document.body.appendChild(spacer);
    });
    // (window.scrollBy, not the mouse wheel: mobile WebKit has no mouse wheel.)
    await page.evaluate(() => window.scrollBy(0, 600));
    expect(await page.evaluate(() => window.scrollY), 'the page scrolled').toBeGreaterThan(0);
    const after = (await bar.boundingBox())!;
    expect(Math.round(after.y + after.height)).toBe(PHONE.height);
    await expect(page.locator('.view-tab.within')).toContainText('More');
    await expect(page.getByTestId('admin-nav-instruments')).toHaveAttribute('aria-current', 'page');
  });

  test('content is never hidden behind the bar: the last thing on a page can be scrolled clear of it', async ({ page }) => {
    await page.goto('/#/admin/templates');
    await expect(page.getByRole('navigation', { name: 'Main' })).toBeVisible();
    // The list fills in after the page opens and makes it taller, so scroll to the bottom again on each check
    // until it settles (scrolling once, too early, left the last row below the bar and made this test flaky).
    await expect
      .poll(
        async () => {
          await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
          const lastBottom = await page.evaluate(() => document.querySelector('.app-shell')!.getBoundingClientRect().bottom);
          const barTop = (await page.getByRole('navigation', { name: 'Main' }).boundingBox())!.y;
          return lastBottom <= barTop;
        },
        { message: 'the last thing on the page stays behind the tab bar' }
      )
      .toBe(true);
  });

  test('saving corrections shows "Saved" for a moment, then it goes', async ({ page }) => {
    await page.goto('/#/new');
    await page.getByTestId('tab-new').click();
    await page.locator('input[type="file"]').setInputFiles(uniqueFixture(FIXTURE));
    await page.click('button:has-text("Upload & read")');
    await page.waitForSelector('[data-testid="field-list"]', { timeout: TIMEOUT.flow });
    await page.click('button:has-text("Save corrections")');
    const toast = page.locator('.toast');
    await expect(toast).toHaveText('Saved');
    // It sits above the bottom bar, not under it.
    const [t, bar] = await Promise.all([toast.boundingBox(), page.getByRole('navigation', { name: 'Main' }).boundingBox()]);
    expect(t!.y + t!.height).toBeLessThanOrEqual(bar!.y);
    await expect(toast).toHaveCount(0, { timeout: 8000 });
  });
});

test('on a wide screen the tabs stay at the top as text, with no icons', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto('/#/new');
  const bar = page.getByRole('navigation', { name: 'Main' });
  await expect(bar).toBeVisible();
  expect((await bar.boundingBox())!.y).toBeLessThan(200);
  await expect(page.locator('svg.tab-icon').first()).toBeHidden();
});
