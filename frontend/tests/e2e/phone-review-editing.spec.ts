import { type Locator, type Page } from '@playwright/test';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test, expect } from './coverage';
import { draftActions, draftSaved, flagReviewFields } from './finalize-helper';
import { uniqueFixture } from './unique-upload';

// Exercise the phone review actions with touch and check their on-screen geometry.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const CONFIDENT_SCAN = path.join(__dirname, 'fixtures', 'synthetic-confident-scan.pdf');

async function openIntakeReview(page: Page) {
  await page.goto('/#/new');
  await page.getByTestId('intake-file-input').setInputFiles(uniqueFixture(CONFIDENT_SCAN));
  await page.getByTestId('intake-upload').tap();
  await page.waitForSelector('[data-testid="field-list"]', { timeout: 30_000 });
}

const editable = (page: Page) => page.locator('[data-testid="field-list"] textarea, [data-testid="field-list"] input[type="number"]').first();

async function insideScreen(page: Page, locator: Locator, what: string) {
  const box = (await locator.boundingBox())!;
  const { width, height } = page.viewportSize()!;
  expect(box.x, `${what} starts left of the screen`).toBeGreaterThanOrEqual(-0.5);
  expect(box.x + box.width, `${what} ends right of the screen`).toBeLessThanOrEqual(width + 0.5);
  expect(box.y, `${what} starts above the screen`).toBeGreaterThanOrEqual(-0.5);
  expect(box.y + box.height, `${what} ends below the screen`).toBeLessThanOrEqual(height + 0.5);
}

async function thumbSized(buttons: Locator, what: string) {
  for (let i = 0; i < (await buttons.count()); i++) {
    const box = (await buttons.nth(i).boundingBox())!;
    expect(box.height, `${what} button ${i + 1} is too small to tap`).toBeGreaterThanOrEqual(43.5);
  }
}

test.describe('editing a report on a phone', { tag: '@phone' }, () => {
  test('typing a value keeps the save bar in view, and the value saves automatically', async ({ page }) => {
    await openIntakeReview(page);
    const field = editable(page);
    await field.tap();
    await field.fill('12');
    await insideScreen(page, page.locator('.review-actions'), 'the save bar');
    await expect(draftSaved(page)).toHaveText('✓ Saved');
    await expect(field).toHaveValue('12');
  });

  test('one flagged field uses Confirm & next, and the last action finishes', async ({ page }) => {
    await flagReviewFields(page, { report_date: 0.1 });
    await openIntakeReview(page);
    const date = page.locator('[data-field="report_date"]');
    await expect(date).toHaveClass(/pending/);
    await expect(date.getByRole('button', { name: /^Mark as checked:/ })).toHaveCount(0);
    const bar = draftActions(page);
    const confirm = bar.getByRole('button', { name: 'Confirm & next →' });
    await expect(confirm).toBeVisible();
    await insideScreen(page, bar, 'the review actions');
    await thumbSized(confirm, 'confirm');
    await confirm.tap();
    await expect(date).toBeHidden();

    await bar.getByRole('button', { name: '← Back', exact: true }).tap();
    await expect(date.locator('.review-field-state')).toContainText('Checked');
    await bar.getByRole('button', { name: 'Next →', exact: true }).tap();
    const finish = bar.getByRole('button', { name: 'Confirm & finish', exact: true });
    const next = bar.getByRole('button', { name: /^(Confirm & next|Next) →$/ });
    const check = page.getByTestId('field-list').getByRole('button', { name: /^Mark as checked:/ });
    while (!(await finish.isVisible())) {
      while (await check.count()) await check.first().tap();
      if (!(await finish.isVisible())) await next.tap();
    }
    while (await check.count()) await check.first().tap();
    await expect(page.getByTestId('intake-success')).toHaveCount(0);
    await thumbSized(finish, 'finish');
    await finish.tap();
    await expect(page.getByTestId('intake-success')).toBeVisible({ timeout: 15_000 });
  });

  test('leaving with unsaved edits: the question fits the screen; Stay keeps the edit, Discard changes leaves', async ({ page }) => {
    await page.route('**/reports/*/fields', (route) =>
      route.request().method() === 'PATCH'
        ? route.fulfill({ status: 500, json: { detail: 'Simulated save failure' } })
        : route.continue()
    );
    await openIntakeReview(page);
    const field = editable(page);
    await field.fill('12');
    await expect(draftActions(page).getByRole('alert')).toHaveText('Not saved');

    await page.getByTestId('tab-reports').tap();
    const dialog = page.locator('#leave-dialog');
    await expect(dialog).toBeVisible();
    await insideScreen(page, dialog, 'the unsaved-changes question');
    await thumbSized(dialog.getByRole('button'), 'unsaved-changes question');

    await dialog.getByRole('button', { name: 'Stay' }).tap();
    await expect(dialog).toHaveCount(0);
    await expect(field).toHaveValue('12');

    await page.getByTestId('tab-reports').tap();
    await page.locator('#leave-dialog').getByRole('button', { name: 'Discard changes' }).tap();
    await expect(page.getByTestId('tab-reports')).toHaveAttribute('aria-current', 'page');
  });

  test('a failed auto-save keeps what was typed and Retry saves', async ({ page }) => {
    let failNext = true;
    await page.route('**/reports/*/fields', (route) => {
      if (route.request().method() === 'PATCH' && failNext) {
        failNext = false;
        return route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ detail: 'Simulated save failure' }) });
      }
      return route.continue();
    });
    await openIntakeReview(page);
    const field = editable(page);
    await field.fill('12');

    const error = draftActions(page).getByRole('alert');
    await expect(error).toHaveText('Not saved');
    await expect(field).toHaveValue('12');
    const retry = draftActions(page).getByRole('button', { name: 'Retry', exact: true });
    await thumbSized(retry, 'Retry');
    await retry.tap();
    await expect(draftSaved(page)).toHaveText('✓ Saved');
    await expect(error).toHaveCount(0);
    await expect(field).toHaveValue('12');
  });

  // A failed auto-save is reported in the sticky review actions.
  test('a failed save is in view without scrolling back up', async ({ page }) => {
    await page.route('**/reports/*/fields', (route) =>
      route.request().method() === 'PATCH'
        ? route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ detail: 'Simulated save failure' }) })
        : route.continue()
    );
    await openIntakeReview(page);
    await editable(page).fill('12');
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
    const error = draftActions(page).getByRole('alert');
    await expect(error).toHaveText('Not saved');
    await expect(async () => insideScreen(page, error, 'the save error')).toPass({ timeout: 3_000 });
  });
});
