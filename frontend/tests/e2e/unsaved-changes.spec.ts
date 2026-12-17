import type { Page } from '@playwright/test';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test, expect } from './coverage';
import { uniqueFixture } from './unique-upload';
import { draftActions, draftSaved } from './finalize-helper';
import { API_BASE, seedReport } from './helpers/api';

// Leaving a screen that has unsaved edits (PR 3 of the review-and-finalize plan): a tab, the browser's
// Back button, a screen's own Back and "Back to report details" all ask first: Stay, Discard changes, Save and leave.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const CONFIDENT_SCAN = path.join(__dirname, 'fixtures', 'synthetic-confident-scan.pdf');

const dialog = (page: Page) => page.locator('#leave-dialog');
const firstText = (page: Page) => page.getByTestId('field-list').locator('textarea').first();

const fieldsPath = '**/reports/*/fields';
async function keepEditUnsaved(page: Page, value: string) {
  await page.route(fieldsPath, (route) =>
    route.request().method() === 'PATCH'
      ? route.fulfill({ status: 500, json: { detail: 'Simulated save failure' } })
      : route.continue()
  );
  await firstText(page).fill(value);
  await expect(draftActions(page).getByRole('alert')).toHaveText('Not saved');
}

async function openIntakeReview(page: Page, startAt = '/') {
  await page.goto(startAt);
  await page.getByTestId('tab-new').click();
  await page.locator('input[type="file"]').setInputFiles(uniqueFixture(CONFIDENT_SCAN));
  await page.getByTestId('intake-upload').click();
  await page.waitForSelector('[data-testid="field-list"]', { timeout: 30_000 });
}

async function openSavedReport(page: Page, marker: string) {
  await page.goto('/#/new');
  await page.getByTestId('tab-reports').click();
  await page.waitForSelector('.report-table');
  await page.click(`[data-testid="report-row"]:has-text("${marker}")`);
  await expect(page.getByTestId('field-list')).toBeVisible({ timeout: 15_000 });
}

test('a new report with unsaved edits: a tab asks first; Stay keeps everything where it was', async ({ page }) => {
  await openIntakeReview(page);
  await keepEditUnsaved(page, 'Typed on the review screen');

  await page.getByTestId('tab-reports').click();
  await expect(dialog(page)).toBeVisible();
  await expect(dialog(page)).toContainText('not saved');
  await expect(dialog(page).getByRole('button', { name: 'Stay' })).toBeFocused();

  await dialog(page).getByRole('button', { name: 'Stay' }).click();
  await expect(dialog(page)).toHaveCount(0);
  await expect(page).toHaveURL(/#\/new$/);
  await expect(page.getByTestId('field-list')).toBeVisible();
  await expect(firstText(page)).toHaveValue('Typed on the review screen');
});

test('Escape means Stay', async ({ page }) => {
  await openIntakeReview(page);
  await keepEditUnsaved(page, 'Typed on the review screen');
  await page.getByTestId('tab-analytics').click();
  await expect(dialog(page)).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(dialog(page)).toHaveCount(0);
  await expect(firstText(page)).toHaveValue('Typed on the review screen');
});

test('Discard changes leaves, and the edits are not saved', async ({ page }) => {
  await openIntakeReview(page);
  await keepEditUnsaved(page, 'Typed and then discarded');
  await page.getByTestId('tab-reports').click();
  await dialog(page).getByRole('button', { name: 'Discard changes' }).click();
  await expect(page.locator('.report-table, .empty-hint').first()).toBeVisible();
  await expect(page).toHaveURL(/#\/reports$/);
  await expect(dialog(page)).toHaveCount(0);
});

test('Save and leave saves the edits, then leaves', async ({ page, request }) => {
  const marker = `Saved-by-leaving-${Date.now()}`;
  await openIntakeReview(page);
  await keepEditUnsaved(page, marker);
  await page.unroute(fieldsPath);
  const saveRequest = page.waitForRequest((r) => r.method() === 'PATCH' && /\/reports\/[^/]+\/fields$/.test(r.url()));

  await page.getByTestId('tab-reports').click();
  await dialog(page).getByRole('button', { name: 'Save and leave' }).click();
  const reportId = (await saveRequest).url().match(/\/reports\/([^/]+)\/fields$/)![1];

  await expect(page).toHaveURL(/#\/reports$/);
  await expect(dialog(page)).toHaveCount(0);
  const saved = await (await request.get(`${API_BASE}/reports/${reportId}`)).json();
  expect(JSON.stringify(saved.extracted_fields)).toContain(marker);
});

test('Save and leave with a failing save stays on the screen and shows why', async ({ page }) => {
  await openIntakeReview(page);
  await keepEditUnsaved(page, 'Typed before a failing save');
  await page.getByTestId('tab-reports').click();
  await dialog(page).getByRole('button', { name: 'Save and leave' }).click();

  await expect(dialog(page)).toHaveCount(0);
  await expect(page).toHaveURL(/#\/new$/);
  await expect(page.locator('#save-error')).toContainText('Simulated save failure');
  await expect(firstText(page)).toHaveValue('Typed before a failing save');
});

test('nothing unsaved: tabs and Back to report details just go, with no question', async ({ page }) => {
  await openIntakeReview(page);
  await page.getByTestId('tab-reports').click();
  await expect(page).toHaveURL(/#\/reports$/);
  await expect(dialog(page)).toHaveCount(0);

  await page.getByTestId('tab-new').click();
  await expect(page.locator('.report-target')).toBeVisible(); // the intake flow was left, as before

  // Saved edits are no longer unsaved edits.
  await page.locator('input[type="file"]').setInputFiles(uniqueFixture(CONFIDENT_SCAN));
  await page.getByTestId('intake-upload').click();
  await page.waitForSelector('[data-testid="field-list"]', { timeout: 30_000 });
  await firstText(page).fill('Typed and saved');
  await expect(draftSaved(page)).toHaveText('✓ Saved');
  await page.getByTestId('tab-analytics').click();
  await expect(page).toHaveURL(/#\/analytics$/);
  await expect(dialog(page)).toHaveCount(0);
});

test('the browser Back button asks too; Stay puts the address back', async ({ page }) => {
  await openIntakeReview(page, '/#/reports');
  await expect(page).toHaveURL(/#\/new$/);
  await keepEditUnsaved(page, 'Typed before pressing Back');

  await page.goBack();
  await expect(dialog(page)).toBeVisible();
  await dialog(page).getByRole('button', { name: 'Stay' }).click();
  await expect(page).toHaveURL(/#\/new$/);
  await expect(page.getByTestId('field-list')).toBeVisible();
  await expect(firstText(page)).toHaveValue('Typed before pressing Back');

});

test('the browser Back button: Discard changes goes back', async ({ page }) => {
  await openIntakeReview(page, '/#/reports');
  await keepEditUnsaved(page, 'Typed before pressing Back');
  await page.goBack();
  await dialog(page).getByRole('button', { name: 'Discard changes' }).click();
  await expect(page).toHaveURL(/#\/reports$/);
  await expect(page.getByTestId('field-list')).toHaveCount(0);
});

test('"Back to report details" with unsaved edits says re-reading replaces them', async ({ page }) => {
  await openIntakeReview(page);
  await keepEditUnsaved(page, 'Typed before going back');

  await page.getByTestId('back-to-classify').click();
  await expect(dialog(page)).toContainText('Reading the report again will replace');
  await dialog(page).getByRole('button', { name: 'Stay' }).click();
  await expect(page.getByTestId('field-list')).toBeVisible();
  await expect(firstText(page)).toHaveValue('Typed before going back');

  await page.getByTestId('back-to-classify').click();
  await dialog(page).getByRole('button', { name: 'Discard changes' }).click();
  await expect(page.getByTestId('field-list')).toHaveCount(0);
  await expect(page.getByTestId('back-to-classify')).toHaveCount(0);
});

test('a saved report with unsaved edits: Back and the tabs ask first', async ({ page, request }) => {
  const marker = `E2E-Leave-${Date.now()}`;
  await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker });
  await openSavedReport(page, marker);
  await keepEditUnsaved(page, 'Edited on the saved report');

  await page.getByRole('button', { name: 'Back to reports' }).click();
  await expect(dialog(page)).toBeVisible();
  await dialog(page).getByRole('button', { name: 'Stay' }).click();
  await expect(firstText(page)).toHaveValue('Edited on the saved report');

  await page.getByTestId('tab-analytics').click();
  await expect(dialog(page)).toBeVisible();
  await dialog(page).getByRole('button', { name: 'Stay' }).click();
  await expect(page).toHaveURL(/#\/reports\/[0-9a-f-]{36}$/);

  await page.getByRole('button', { name: 'Back to reports' }).click();
  await dialog(page).getByRole('button', { name: 'Discard changes' }).click();
  await expect(page.locator('.report-table')).toBeVisible();
  await expect(page).toHaveURL(/#\/reports$/);
});

test('a saved report: Save and leave keeps the edits', async ({ page, request }) => {
  const marker = `E2E-LeaveSave-${Date.now()}`;
  const { reportId: id } = await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker });
  await openSavedReport(page, marker);
  await keepEditUnsaved(page, 'Saved on the way out');
  await page.unroute(fieldsPath);

  await page.getByTestId('tab-analytics').click();
  await dialog(page).getByRole('button', { name: 'Save and leave' }).click();
  await expect(page).toHaveURL(/#\/analytics$/);

  const saved = await (await request.get(`${API_BASE}/reports/${id}`)).json();
  expect(JSON.stringify(saved.extracted_fields)).toContain('Saved on the way out');
});

test('deleting a saved report is not a question about its edits', async ({ page, request }) => {
  const marker = `E2E-LeaveDelete-${Date.now()}`;
  await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker });
  await openSavedReport(page, marker);
  await firstText(page).fill('Edited, then the report is deleted');

  await page.getByRole('button', { name: 'Report actions' }).click();
  await page.getByRole('menuitem', { name: 'Delete report' }).click();
  await page.click('button:has-text("Confirm delete")');
  await expect(page.locator('.report-table, .empty-hint').first()).toBeVisible({ timeout: 15_000 });
  await expect(dialog(page)).toHaveCount(0);
});
