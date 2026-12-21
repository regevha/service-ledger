import { test, expect } from './coverage';
import { seedReport } from './helpers/api';
import { openReviewFromList } from './helpers/ui';
import { shellWidth, sidewaysOverflow } from './helpers/ios';

// iPad review (issue #644): on an iPad, portrait filled the screen, but after rotating to landscape the page stayed
// as narrow as portrait. These tests run in the `ipad` project (Chromium, portrait 834 x 1194) and, with
// E2E_WEBKIT=1, in `ipad-webkit` (the iPad Pro 11 WebKit profile). Landscape is set with setViewportSize, as the
// browser does on rotation; a reload follows in the second test.

const PORTRAIT = { width: 834, height: 1194 };
const LANDSCAPE = { width: 1194, height: 834 };

// The shell is min(1680px, 96vw) wide, so in either orientation it must fill most of the window.
async function expectShellFillsWindow(page: import('@playwright/test').Page) {
  const win = await page.evaluate(() => ({ w: window.innerWidth, h: window.innerHeight }));
  const width = await shellWidth(page);
  expect(width, `shell ${width}px in a ${win.w}px window`).toBeGreaterThan(win.w * 0.9);
  expect(await sidewaysOverflow(page), 'page scrolls sideways').toBeLessThanOrEqual(0);
}

test.describe('iPad portrait and landscape', { tag: '@ipad' }, () => {

  test('Home, Reports, Analytics and a report review fill the window in portrait and in landscape', async ({ page, request }) => {
    const marker = `E2E-iPad-Orient-${Date.now()}`;
    await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker });

    await page.setViewportSize(PORTRAIT);
    await page.goto('/#/home');
    await expect(page.locator('.wrap').first()).toBeVisible();
    await expectShellFillsWindow(page);

    await page.goto('/#/reports');
    await expect(page.getByLabel('Lab manager', { exact: true })).toBeAttached();
    await expectShellFillsWindow(page);

    await page.goto('/#/analytics');
    await expectShellFillsWindow(page);

    await openReviewFromList(page, marker);
    await expectShellFillsWindow(page);

    await page.setViewportSize(LANDSCAPE);
    await expectShellFillsWindow(page);

    await page.goto('/#/analytics');
    await expectShellFillsWindow(page);

    await page.goto('/#/reports');
    await expectShellFillsWindow(page);

    await page.goto('/#/home');
    await expectShellFillsWindow(page);
  });

  test('rotating from portrait to landscape without a reload widens the shell, and a reload keeps it wide', async ({ page }) => {
    await page.setViewportSize(PORTRAIT);
    await page.goto('/#/home');
    await expect(page.locator('.wrap').first()).toBeVisible();
    const portraitWidth = await shellWidth(page);
    expect(portraitWidth).toBeLessThanOrEqual(PORTRAIT.width);

    // The rotation itself: same page, no navigation, no reload.
    await page.setViewportSize(LANDSCAPE);
    await expect.poll(() => shellWidth(page)).toBeGreaterThan(portraitWidth + 200);
    await expectShellFillsWindow(page);

    await page.reload();
    await expect(page.locator('.wrap').first()).toBeVisible();
    await expectShellFillsWindow(page);
  });
});
