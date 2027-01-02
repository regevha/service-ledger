import { test, expect } from './coverage';
import { TIMEOUT } from './timeouts';

// Issue #712 (SL-250): on a phone, Admin > Instruments squeezed its four tabs into one row and "Manufacturers" ran
// into "Places". They now sit two by two, each label whole inside its own tab.

for (const width of [390, 412]) {
  test(`the Instruments tabs fit a ${width}px phone, two by two`, { tag: '@phone' }, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 860 });
    await page.goto('/#/admin/instruments');
    const tabs = page.getByRole('tablist', { name: 'Instruments, models, manufacturers or places' }).getByRole('tab');
    await expect(tabs).toHaveCount(4, { timeout: TIMEOUT.ui });
    const boxes = await tabs.evaluateAll((els) => els.map((el) => {
      const r = el.getBoundingClientRect();
      return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, height: r.height, fits: el.scrollWidth <= el.clientWidth + 1 };
    }));
    for (const [i, b] of boxes.entries()) {
      expect(b.fits, `tab ${i + 1}: its label overflows`).toBe(true);
      expect(b.height, `tab ${i + 1}: height`).toBeGreaterThanOrEqual(44);
    }
    // Two rows of two, with no two tabs touching.
    expect(Math.abs(boxes[0].top - boxes[1].top)).toBeLessThan(2);
    expect(boxes[2].top).toBeGreaterThan(boxes[0].bottom);
    for (const [a, b] of [[0, 1], [2, 3]]) expect(boxes[b].left - boxes[a].right, 'space between tabs').toBeGreaterThanOrEqual(2);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
    await page.screenshot({ path: testInfo.outputPath(`instrument-tabs-${width}.png`), fullPage: false });
  });
}
