import { flagReviewFields } from './finalize-helper';
import { readFileSync } from 'node:fs';
import { test, expect } from './coverage';
import { seedReport } from './helpers/api';

const document = readFileSync(new URL('./fixtures/synthetic-pick-fields-form.pdf', import.meta.url));

test('the original text of an HTML report is searchable as literal text', async ({ page, request }) => {
  const { reportId, attachmentId } = await seedReport(request, {
    model: 'LSRFortessa', reportType: 'repair', file: { name: 'text-review.pdf', contents: document },
  });
  const path = '**/attachments/' + attachmentId;
  await page.route(path + '/field-locations', route => route.fulfill({ status: 415 }));
  await page.route(path + '/pages', route => route.fulfill({ json: { page_count: 1, kind: 'text' } }));
  await page.route(path + '/file?inline=1', route => route.fulfill({
    contentType: 'text/plain; charset=utf-8',
    body: 'First part [A]\nSecond part [a]\n<button>Example</button>',
  }));
  await page.goto('/#/reports/' + reportId);
  const source = page.getByRole('dialog', { name: 'Original document' });
  const text = source.getByRole('region', { name: 'Original document text' });
  await expect(text).toContainText('<button>Example</button>');
  await expect(text.getByRole('button')).toHaveCount(0);
  const search = source.getByRole('searchbox', { name: 'Search document text' });
  await search.fill('[a]');
  await expect(source.getByRole('status')).toHaveText('1 of 2 matches');
  await search.press('Enter');
  await expect(source.getByRole('status')).toHaveText('2 of 2 matches');
  await source.getByRole('button', { name: 'Expand original scan' }).click();
  await expect(source.getByRole('status')).toHaveText('2 of 2 matches');
});

test('unmatched fields use one searchable original and keep the match when expanded @phone', async ({ page, request }) => {
  const { reportId, attachmentId } = await seedReport(request, {
    model: 'LSRFortessa', reportType: 'repair', file: { name: 'original-review.pdf', contents: document },
  });
  const path = '**/attachments/' + attachmentId;
  await page.route(path + '/field-locations', route => route.fulfill({
    json: { has_text: true, page_count: 1, fields: {}, excerpts: {} },
  }));
  const word = { text: 'צינור', x: .2, w: .1, h: .02, line: 1 };
  await page.route(path + '/pages/1/words', route => route.fulfill({
    json: { page: 1, has_text: true, words: [{ ...word, y: .1 }, { ...word, line: 2, y: .8 }] },
  }));
  await page.route(path + '/pages/1/words', route => route.abort(), { times: 1 });
  await page.goto('/#/reports/' + reportId);
  const group = page.getByRole('region', { name: 'Check against original' });
  await expect(group.locator('.scan-page')).toHaveCount(1);
  await expect(group.locator('[data-field=report_date]')).toBeVisible();
  await expect(group.locator('[data-field=labor_hours]')).toBeVisible();
  await page.getByRole('button', { name: 'Find in document' }).click();
  await page.getByLabel('Search document text').fill('צינור');
  await page.getByRole('button', { name: 'Retry text search' }).click();
  await page.getByRole('button', { name: 'Next match' }).click();
  const expand = page.getByRole('button', { name: 'Expand original scan' });
  await expand.click();
  await expect(page.locator('dialog:modal .scan-text-status')).toContainText('2 of 2');
  await page.getByRole('button', { name: 'Back to fields' }).click();
  await expect(expand).toBeFocused();
  await expect(group.locator('.scan-text-highlight.active')).toHaveCount(1);
});

test('a phone shows a field source inside the existing list and returns from the full scan', { tag: '@phone' }, async ({ page, request }) => {
  const { reportId } = await seedReport(request, {
    model: 'LSRFortessa',
    reportType: 'repair',
    reportDate: '2026-05-02',
    file: { name: 'inline-source.pdf', contents: document },
    finalize: false,
  });
  await page.goto(`/#/reports/${reportId}`);
  const field = page.getByRole('group', { name: 'Service date', exact: true });
  const excerpt = field.getByRole('region', { name: 'Original scan excerpt for Service date' });
  await expect(excerpt.getByRole('img')).toBeVisible();
  await expect(excerpt.getByRole('button')).toHaveCount(1);
  await expect(field.locator('input').first()).toBeEditable();
  // This form only has a date match. The description lives with the other unmatched fields.
  await expect(page.locator('[data-field="fault_description"]')).toBeHidden();

  await excerpt.getByRole('button', { name: 'View full scan' }).click();
  await expect(page.getByRole('img', { name: 'Scan page 1 of 1' })).toBeVisible();
  // Choose a zoom different from the initial fit so a reset cannot pass as persistence.
  await expect(page.getByLabel('Zoom level')).toHaveText('150%');
  await page.getByRole('button', { name: 'Zoom in' }).click();
  await expect(page.getByLabel('Zoom level')).toHaveText('200%');
  await page.getByRole('button', { name: 'Back to fields' }).click();
  await expect(excerpt.getByRole('button', { name: 'View full scan' })).toBeFocused();
  await expect(excerpt).toBeVisible();
  await excerpt.getByRole('button', { name: 'View full scan' }).click();
  await expect(page.getByLabel('Zoom level')).toHaveText('200%');
});

test('the field list retains its overview when desktop users open a source with the scan pane hidden', async ({ page, request }) => {
  const { reportId } = await seedReport(request, {
    model: 'LSRFortessa',
    reportType: 'repair',
    reportDate: '2026-05-02',
    file: { name: 'inline-source-desktop.pdf', contents: document },
  });
  await page.goto(`/#/reports/${reportId}`);
  const excerpt = page.getByRole('region', { name: 'Original scan excerpt for Service date' });
  await expect(excerpt.getByRole('img')).toBeVisible();
  await expect(page.getByRole('button', { name: /^(Hide|Show) source for/ })).toHaveCount(0);
  await expect(page.locator('[data-field="fault_description"]')).toBeVisible();
  await excerpt.getByRole('button', { name: 'View full scan' }).click();
  await expect(page.getByRole('dialog', { name: 'Original scan' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(excerpt.getByRole('button')).toBeFocused();
  await expect(page.getByTestId('field-list')).toBeVisible();
});

test('an uncertain location never replaces the correction or becomes a precise crop', async ({ page, request }) => {
  const { reportId, attachmentId } = await seedReport(request, {
    model: 'LSRFortessa', reportType: 'repair', reportDate: '2026-05-02',
    file: { name: 'source-context.pdf', contents: document },
  });
  const crop = { x: 0.05, y: 0.1, w: 0.6, h: 0.1 };
  await page.route('**/attachments/' + attachmentId + '/field-locations', route => route.fulfill({
    json: {
      has_text: true, page_count: 1,
      fields: { report_date: { page: 1, rects: [crop], source: 'text', ambiguous: false, matches: 7 } },
      excerpts: { fault_description: { page: 1, crop, kind: 'ocr' } },
    },
  }));
  await page.goto('/#/reports/' + reportId);
  const fault = page.locator('[data-field="fault_description"]');
  await fault.locator('textarea').fill('Correction in progress');
  await expect(fault.getByRole('status')).toContainText('OCR');
  await expect(fault.getByRole('img')).toBeVisible();
  await expect(page.locator('[data-field="report_date"] .review-source')).toHaveCount(0);
  await page.setViewportSize({ width: 843, height: 685 });
  await expect(page.getByRole('tablist', { name: 'Show fields or scan' })).toHaveCount(0);
  await fault.getByRole('button', { name: 'View full scan' }).click();
  await expect(page.getByRole('dialog', { name: 'Original scan' })).toBeVisible();
  await page.getByRole('button', { name: 'Back to fields' }).click();
  await expect(fault.locator('textarea')).toHaveValue('Correction in progress');
});

test('phone sections preserve corrections and desktop shows all fields continuously', { tag: '@phone' }, async ({ page, request }) => {
  const { reportId } = await seedReport(request, {
    model: 'LSRFortessa', reportType: 'repair', reportDate: '2026-05-02',
    file: { name: 'review-sections.pdf', contents: document },
  });
  await flagReviewFields(page, { report_date: 0.99 });
  await page.goto('/#/reports/' + reportId);
  const section = page.locator('.draft-step');
  const fault = page.locator('[data-field="fault_description"] textarea');
  const labor = page.locator('[data-field="labor_hours"]');
  await expect(section).toContainText('1 /');
  await expect(labor).toBeHidden();
  await expect(fault).toBeHidden();
  const writes: string[] = [];
  page.on('request', r => { if (r.method() === 'PATCH') writes.push(r.url()); });
  await page.locator('.draft-actions .primary').click();
  await expect(section).toContainText('2 /');
  await page.reload();
  await expect(section).toContainText('2 /');
  expect(writes).toEqual([]);
  await expect(section).toContainText('Check against original');
  await expect(labor).toBeVisible();
  await fault.fill('Edited before switching sections');
  await page.getByRole('button', { name: '← Back', exact: true }).click();
  await expect(section).toContainText('1 /');
  await expect(page.locator('.draft-actions [role=status]')).toContainText('Saved');
  await page.reload();
  await expect(section).toContainText('1 /');
  await expect(fault).toBeHidden();
  await page.locator('.draft-actions .primary').click();
  await expect(fault).toHaveValue('Edited before switching sections');
  await page.setViewportSize({ width: 1280, height: 850 });
  await expect(section).toBeHidden();
  await expect(labor).toBeVisible();
  await expect(fault).toHaveValue('Edited before switching sections');
});

test('a phone keyboard leaves the focused value and source visible together', { tag: '@phone' }, async ({ page, request }) => {
  const { reportId, attachmentId } = await seedReport(request, {
    model: 'LSRFortessa', reportType: 'repair', reportDate: '2026-05-02',
    file: { name: 'keyboard-source.pdf', contents: document },
  });
  await page.route('**/attachments/' + attachmentId + '/field-locations', route => route.fulfill({
    json: {
      has_text: true, page_count: 1, fields: {},
      excerpts: { labor_hours: { page: 1, crop: { x: .1, y: .3, w: .65, h: .09 }, kind: 'label' } },
    },
  }));
  await page.goto('/#/reports/' + reportId);
  await expect(page.locator('.draft-step')).toBeVisible();
  for (let i = 0; i < 12 && !(await page.locator('[data-field="labor_hours"]').count()); i++) {
    const marks = page.locator('.mark-checked');
    while (await marks.count()) await marks.first().click();
    await page.locator('.draft-actions .primary').click();
  }
  const field = page.locator('[data-field="labor_hours"]');
  await expect(field.locator('img')).toBeVisible();
  await field.locator('input').tap();
  // Android Chrome may resize only the visual viewport, leaving the layout at full height.
  await page.evaluate(() => {
    const viewport = window.visualViewport!;
    Object.defineProperty(viewport, 'height', { configurable: true, value: 385 });
    viewport.dispatchEvent(new Event('resize'));
  });
  await expect.poll(async () => field.evaluate(el => {
    const input = el.querySelector('input')!.getBoundingClientRect();
    const source = el.querySelector('.review-source-image')!.getBoundingClientRect();
    const actions = document.querySelector('.review-actions')!.getBoundingClientRect();
    return source.top >= 0 && source.bottom <= input.top && input.bottom <= Math.min(window.visualViewport!.height, actions.top);
  })).toBe(true);
});

test('zoomed original supports one-finger scrolling, page fit and width reset @phone', async ({ page, request, browserName }) => {
  const { reportId, attachmentId } = await seedReport(request, {
    model: 'LSRFortessa', reportType: 'repair', file: { name: 'touch-review.pdf', contents: document },
  });
  await page.route('**/attachments/' + attachmentId + '/field-locations', route => route.fulfill({
    json: { has_text: true, page_count: 1, fields: {}, excerpts: {} },
  }));
  await page.goto('/#/reports/' + reportId);
  const viewer = page.locator('.original-check-viewer');
  const pane = viewer.locator('.scan-pane');
  const image = pane.locator('img').first();
  await expect(image).toBeVisible();
  await expect.poll(() => image.evaluate(img => (img as HTMLImageElement).naturalHeight)).toBeGreaterThan(0);
  const preset = viewer.getByRole('combobox', { name: /Zoom preset/ });
  await preset.selectOption({ label: 'Fit page' });
  await expect.poll(async () => pane.evaluate(el => el.scrollHeight - el.clientHeight)).toBeLessThanOrEqual(2);
  const width = viewer.getByLabel('Zoom level');
  await preset.selectOption({ label: 'Fit width' });
  await expect(width).toHaveText('100%');
  await preset.selectOption({ label: '200%' });
  await expect(width).toHaveText('200%');
  await preset.selectOption({ label: 'Fit width' });
  await viewer.getByRole('button', { name: 'Zoom in' }).tap();
  await expect(width).toHaveText('150%');
  if (browserName === 'chromium') {
    // Chromium's touch input exercises native scrolling, unlike a synthetic DOM event.
    const session = await page.context().newCDPSession(page);
    const box = (await pane.boundingBox())!;
    const start = await pane.evaluate(el => el.scrollLeft);
    const direction = start > 50 ? 1 : -1;
    for (let i = 0; i <= 8; i++) {
      await session.send('Input.dispatchTouchEvent', {
        type: i ? 'touchMove' : 'touchStart',
        touchPoints: [{ x: box.x + box.width / 2 + direction * i * 12, y: box.y + box.height / 2 }],
      });
    }
    // Hold the finger in place before lifting it to test a drag, without a fling.
    await pane.evaluate(async () => {
      for (let frame = 0; frame < 12; frame++) await new Promise(requestAnimationFrame);
    });
    await session.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    await expect.poll(async () => Math.abs(await pane.evaluate(el => el.scrollLeft) - start)).toBeGreaterThan(20);
    await expect(width).toHaveText('150%');
    // Tapping during native momentum stops the scroll. Wait for a stable position.
    await expect.poll(() => pane.evaluate(async el => {
      const x = el.scrollLeft;
      for (let frame = 0; frame < 8; frame++) await new Promise(requestAnimationFrame);
      return x === el.scrollLeft;
    })).toBe(true);
    await session.detach();
  }
  await preset.selectOption({ label: 'Fit width' });
  await expect(width).toHaveText('100%');
  await expect.poll(() => pane.evaluate(el => el.scrollLeft)).toBe(0);
});

test('a split paragraph shows both pages above one editor with one expand action', async ({ page, request }) => {
  const { reportId, attachmentId } = await seedReport(request, {
    model: 'LSRFortessa', reportType: 'repair', file: { name: 'continued.pdf', contents: document },
  });
  const crop = { x: .1, y: .8, w: .6, h: .1 };
  await page.route('**/attachments/' + attachmentId + '/field-locations', route => route.fulfill({
    json: { has_text: true, page_count: 2, fields: {}, excerpts: {
      work_performed: { kind: 'value', page: 1, crop, continuation: [{ page: 2, crop: { ...crop, y: .05 } }] },
    } },
  }));
  await page.route('**/attachments/' + attachmentId + '/pages/2?*', async route => {
    await route.fulfill({ response: await route.fetch({ url: route.request().url().replace('/pages/2?', '/pages/1?') }) });
  });
  await page.goto('/#/reports/' + reportId);
  const field = page.locator('[data-field="work_performed"]');
  for (const width of [1200, 390]) {
    await page.setViewportSize({ width, height: 850 });
    await expect(field.getByRole('button', { name: 'View full scan' })).toHaveCount(1);
    await expect(field.getByRole('img')).toHaveCount(2);
    await expect(field.getByRole('img', { name: 'Continued on page 2' })).toBeVisible();
    await expect(field.locator('textarea')).toBeEditable();
  }
});
