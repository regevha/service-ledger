import { type Locator } from '@playwright/test';
import { test, expect } from './coverage';
import { seedReport } from './helpers/api';
import { installFakeSpeech } from './helpers/fakeSpeech';
import { openAnalytics, openReviewFromList } from './helpers/ui';
import { TIMEOUT } from './timeouts';

// iPad mini review of 19 Dec 2026 and the SL-221 screenshots (issues #626, #647, #648, #651, #652, #653).
// The iPad tests run in the `ipad` project (touch, coarse pointer) at the iPad mini's size; the phone test in `phone`.

const MINI_PORTRAIT = { width: 744, height: 1133 };
const MINI_LANDSCAPE = { width: 1133, height: 744 };

async function box(locator: Locator) {
  const b = await locator.boundingBox();
  expect(b, 'element is not laid out').not.toBeNull();
  return b!;
}

/** How many lines of text an element's own text takes. */
async function textLines(locator: Locator): Promise<number> {
  return locator.evaluate((el) => {
    const range = document.createRange();
    range.selectNodeContents(el);
    const tops = new Set(Array.from(range.getClientRects()).filter((r) => r.width > 0).map((r) => Math.round(r.top)));
    return tops.size;
  });
}

async function placeholderFits(input: Locator): Promise<{ text: number; room: number }> {
  return input.evaluate((el: HTMLInputElement) => {
    const style = getComputedStyle(el);
    const canvas = document.createElement('canvas').getContext('2d')!;
    canvas.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
    const room = el.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
    return { text: Math.ceil(canvas.measureText(el.placeholder).width), room: Math.floor(room) };
  });
}

test.describe('iPad mini layout', { tag: '@ipad' }, () => {
  test('New report in portrait: the heading sits right under the top bar (#626)', async ({ page }) => {
    await page.setViewportSize(MINI_PORTRAIT);
    await page.goto('/#/new');
    const heading = page.locator('.intake-heading');
    await expect(heading).toBeVisible({ timeout: TIMEOUT.ui });
    // Inside the page's card, the heading comes first: only the card's own padding is above it.
    const shell = await box(page.locator('.app-shell'));
    const gap = (await box(heading)).y - shell.y;
    const above = await page.evaluate(() => {
      const top = document.querySelector('.topbar')!.getBoundingClientRect().bottom;
      const head = document.querySelector('.intake-heading')!.getBoundingClientRect().top;
      return Array.from(document.querySelectorAll('body *')).map((el) => ({ el, r: el.getBoundingClientRect() }))
        .filter(({ r }) => r.height > 0 && r.top >= top - 1 && r.bottom <= head + 1)
        .map(({ el, r }) => `${el.tagName.toLowerCase()}.${el.className}@${Math.round(r.top)}+${Math.round(r.height)}`).slice(0, 12).join(' | ');
    });
    expect(gap, `${gap}px from the top of the page card to the heading; between the top bar and it: ${above}`).toBeLessThan(48);
  });

  test('Review in portrait: the Service ended date stays on one line (#648)', async ({ page, request }) => {
    const marker = `E2E-iPadEnd-${Date.now()}`;
    await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker, reportDate: '2026-12-04' });
    await page.setViewportSize(MINI_PORTRAIT);
    await openReviewFromList(page, marker);
    const end = page.getByTestId('downtime-end-date');
    await expect(end).toHaveText('04/12/2026');
    expect(await textLines(end)).toBe(1);
  });

  test('Analytics in portrait and landscape: "to" stays with the To date (#651)', async ({ page }) => {
    for (const size of [MINI_PORTRAIT, MINI_LANDSCAPE]) {
      await page.setViewportSize(size);
      await openAnalytics(page);
      const filters = page.getByTestId('analytics-filters');
      const sep = await box(filters.locator('.filter-sep'));
      const to = await box(filters.getByLabel('To date'));
      expect(Math.abs((sep.y + sep.height / 2) - (to.y + to.height / 2)), `${size.width}px: "to" and the To date on different lines`).toBeLessThan(8);
    }
  });

  test('Reports in landscape: the ask field\'s example fits, the microphone is its own size, the examples sit close (#652, #653)', async ({ page }) => {
    await installFakeSpeech(page); // so the microphone button shows
    await page.setViewportSize(MINI_LANDSCAPE);
    await page.goto('/#/reports');
    const column = page.locator('.reports-filters');
    const ask = column.getByTestId('ask-input');
    await expect(ask).toBeVisible({ timeout: TIMEOUT.ui });
    const fit = await placeholderFits(ask);
    expect(fit.text, `placeholder ${fit.text}px in a ${fit.room}px box`).toBeLessThanOrEqual(fit.room);
    const search = column.getByLabel('Search reports');
    const searchFit = await placeholderFits(search);
    expect(searchFit.text, `search placeholder ${searchFit.text}px in a ${searchFit.room}px box`).toBeLessThanOrEqual(searchFit.room);

    const micBox = await box(column.getByTestId('ask-voice'));
    expect(micBox.width, `microphone ${micBox.width}px wide`).toBeLessThan(80);
    const examples = column.locator('.ask-examples .link-button');
    const first = await box(examples.nth(0));
    const second = await box(examples.nth(1));
    expect(second.y - first.y, 'space from one example to the next').toBeLessThanOrEqual(36);
  });
});

test.describe('phone layout', { tag: '@phone' }, () => {
  test('Review: the calendar button\'s icon is in the middle of the Service date box (#647)', async ({ page, request }) => {
    const marker = `E2E-PhoneCal-${Date.now()}`;
    await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker, reportDate: '2026-12-04' });
    await openReviewFromList(page, marker);
    const field = page.locator('.date-input', { has: page.locator('#review-report-date') });
    const input = await box(field.locator('#review-report-date'));
    const icon = await box(field.locator('.date-input-pick svg'));
    const off = Math.abs((icon.y + icon.height / 2) - (input.y + input.height / 2));
    expect(off, `icon ${off}px off the middle of the box`).toBeLessThan(3);
  });
});
