import { type Page } from '@playwright/test';
import { test, expect } from './coverage';
import { API_BASE } from './helpers/api';
import { openAdminSection } from './helpers/ui';

// SL-194 (UX review D1): the forms outside New report and the report page (here the template form and
// the maker form) ask before unsaved edits are lost: on their own Back and Cancel, on a tab, on the
// browser's Back button, and (the browser's own question) on a reload.

const dialog = (page: Page) => page.locator('#leave-dialog');
const templateModel = (page: Page) => page.getByTestId('form-label').filter({ hasText: 'Model' }).locator('input');

/** Opens a new template form (Admin > Templates since SL-240), with Admin's first page one step back in the browser's history. */
async function openNewTemplate(page: Page) {
  await page.goto('/#/reports');
  await openAdminSection(page, 'templates');
  await expect(page).toHaveURL(/#\/admin\/templates$/);
  await page.click('button:has-text("+ New template")');
  await expect(page.locator('.section-title').first()).toContainText('New template');
}

async function openNewMaker(page: Page) {
  await page.goto('/#/new');
  await openAdminSection(page, 'instruments');
  await page.click('.sub-switch button:has-text("Manufacturers")');
  await expect(page.locator('#makers-section')).toBeVisible();
  await page.click('button:has-text("+ New manufacturer")');
  await expect(page.locator('.section-title').first()).toContainText('New manufacturer');
}

/** Whether a reload or closing the tab now would get the browser's "leave site?" question. */
const reloadWouldAsk = (page: Page) =>
  page.evaluate(() => {
    const event = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(event);
    return event.defaultPrevented;
  });

test('the template form with nothing typed: Back leaves without a question, and a reload does not ask', async ({ page }) => {
  await openNewTemplate(page);
  expect(await reloadWouldAsk(page)).toBe(false);
  await page.click('button:has-text("← Back to templates")');
  await expect(dialog(page)).toHaveCount(0);
  await expect(page.locator('.section-title').first()).toContainText('Report templates');
});

test('the template form with edits: Back asks and Stay keeps them; Cancel asks and Discard leaves', async ({ page }) => {
  await openNewTemplate(page);
  await templateModel(page).fill('E2E Leave Model');
  expect(await reloadWouldAsk(page)).toBe(true);

  await page.click('button:has-text("← Back to templates")');
  await expect(dialog(page)).toBeVisible();
  await dialog(page).getByRole('button', { name: 'Stay' }).click();
  await expect(dialog(page)).toHaveCount(0);
  await expect(templateModel(page)).toHaveValue('E2E Leave Model');

  await page.locator('.cta-row').getByRole('button', { name: 'Cancel' }).click();
  await expect(dialog(page)).toBeVisible();
  await dialog(page).getByRole('button', { name: 'Discard changes' }).click();
  await expect(page.locator('.section-title').first()).toContainText('Report templates');
  expect(await reloadWouldAsk(page)).toBe(false);
});

test('the template form: the browser Back button asks, and Stay keeps the form and the address', async ({ page }) => {
  await openNewTemplate(page);
  await templateModel(page).fill('E2E Back Model');
  await page.goBack();
  await expect(dialog(page)).toBeVisible();
  await dialog(page).getByRole('button', { name: 'Stay' }).click();
  await expect(page).toHaveURL(/#\/admin\/templates$/);
  await expect(templateModel(page)).toHaveValue('E2E Back Model');
});

test('the template form: a tab asks, and Save and leave saves the template with the form’s own save', async ({ page, request }) => {
  const model = `E2E-Leave-${Date.now()}`;
  await openNewTemplate(page);
  await templateModel(page).fill(model);
  await page.click('button:has-text("+ Add field")');
  await page.locator('.schema-field-row').nth(0).locator('[aria-label="Field name"]').fill('fault_description');

  await page.getByTestId('tab-reports').click();
  await expect(dialog(page)).toBeVisible();
  await dialog(page).getByRole('button', { name: 'Save and leave' }).click();
  await expect(dialog(page)).toHaveCount(0);
  await expect(page).toHaveURL(/#\/reports$/);

  const templates: { model: string | null }[] = await (await request.get(`${API_BASE}/report-templates/all`)).json();
  expect(templates.some((t) => t.model === model)).toBe(true);
});

test('the template form: Save and leave with a problem stays on the form and says why', async ({ page }) => {
  await openNewTemplate(page);
  await templateModel(page).fill('E2E No Fields');
  await page.getByTestId('tab-reports').click();
  await dialog(page).getByRole('button', { name: 'Save and leave' }).click();
  await expect(dialog(page)).toHaveCount(0);
  await expect(page).toHaveURL(/#\/admin\/templates$/);
  await expect(page.getByText('Not saved: fix the problems listed below the fields first.')).toBeVisible();
  await expect(templateModel(page)).toHaveValue('E2E No Fields');
});

test('the maker form: Cancel, the section switcher and a tab ask; Save and leave adds the maker', async ({ page }) => {
  const name = `E2E Leave Maker ${Date.now()}`;
  await openNewMaker(page);
  const nameBox = page.getByTestId('form-label').filter({ hasText: /^Name/ }).locator('input');
  await nameBox.fill(name);
  expect(await reloadWouldAsk(page)).toBe(true);

  await page.locator('.cta-row').getByRole('button', { name: 'Cancel' }).click();
  await expect(dialog(page)).toBeVisible();
  await dialog(page).getByRole('button', { name: 'Stay' }).click();
  await expect(nameBox).toHaveValue(name);

  // The Instruments / Models / Makers / Places switcher above the form asks too.
  await page.click('.sub-switch button:has-text("Places")');
  await expect(dialog(page)).toBeVisible();
  await dialog(page).getByRole('button', { name: 'Stay' }).click();
  await expect(nameBox).toHaveValue(name);

  // A tab asks: the Admin tab (the maker form is inside Admin > Instruments since SL-240), which opens Email intake.
  await page.getByTestId('tab-admin').click();
  await expect(dialog(page)).toBeVisible();
  await dialog(page).getByRole('button', { name: 'Save and leave' }).click();
  await expect(page).toHaveURL(/#\/admin$/);

  await openAdminSection(page, 'instruments');
  await page.click('.sub-switch button:has-text("Manufacturers")');
  await expect(page.locator('[data-testid="maker-row"] [data-label="Manufacturer"]', { hasText: name })).toBeVisible();
});
