import { test, expect } from './coverage';
import { seedReport } from './helpers/api';
import { openReviewFromList } from './helpers/ui';
import { heightOverWindow, hoverRulesOutsideGuard, vhRulesWithoutDynamicFallback } from './helpers/ios';

// iOS layout rules (issue #644), checked on the CSS the page loads, so they hold in Chromium and WebKit alike:
// hover styles only on pointer screens (a tap leaves a :hover style stuck), no 100vh without a dvh/svh fallback
// (iOS Safari's 100vh is taller than the visible area), and a full-height panel fits the window.
// Runs in the phone and ipad projects (and their WebKit profiles).

const PAGES = ['/#/home', '/#/new', '/#/reports', '/#/analytics', '/#/admin/instruments', '/#/admin/templates', '/#/admin'];

test.describe('iOS layout rules', { tag: ['@phone', '@ipad'] }, () => {

  test('no :hover style outside an @media (hover: hover) guard, on the main screens', async ({ page }) => {
    const offenders: string[] = [];
    for (const hash of PAGES) {
      await page.goto(hash);
      await page.waitForLoadState('networkidle');
      offenders.push(...(await hoverRulesOutsideGuard(page)));
    }
    expect(offenders, 'hover rules without @media (hover: hover)').toEqual([]);
  });

  test('no 100vh rule lacks a 100dvh or 100svh declaration after it, on the main screens', async ({ page, request }) => {
    const marker = `E2E-iOS-Vh-${Date.now()}`;
    await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker });
    const offenders: string[] = [];
    for (const hash of PAGES) {
      await page.goto(hash);
      await page.waitForLoadState('networkidle');
      offenders.push(...(await vhRulesWithoutDynamicFallback(page)));
    }
    await openReviewFromList(page, marker);
    offenders.push(...(await vhRulesWithoutDynamicFallback(page)));
    expect(offenders, '100vh rules without a dvh/svh fallback').toEqual([]);
  });

  test('the review screen panel that is as tall as the window fits inside it', async ({ page, request }) => {
    const marker = `E2E-iOS-Panel-${Date.now()}`;
    await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker });
    // The scan panel is the full-height one. It shows only on a wide window (900px and up), so the test sets the
    // landscape iPad size; it also turns the panel on (it starts hidden for every spec).
    await page.setViewportSize({ width: 1194, height: 834 });
    await page.addInitScript(() => localStorage.setItem('sl.review.showScan', 'on'));
    await openReviewFromList(page, marker);
    const scan = page.locator('.review-scan');
    await expect(scan).toBeAttached();
    // Its height, not its bottom edge: it is sticky and starts below the header, so its bottom is always lower.
    expect(await heightOverWindow(page, '.review-scan'), 'the scan panel is taller than the window').toBeLessThanOrEqual(0);
  });
});
