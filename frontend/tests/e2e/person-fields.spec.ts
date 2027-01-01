import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { type APIRequestContext, type Page } from '@playwright/test';
import { test, expect } from './coverage';
import { BACKEND_PORT } from '../../playwright.config';
import { okJson, seedReport } from './helpers/api';
import { confirmClassification, openAdminSection, openReviewFromList } from './helpers/ui';
import { startEditing } from './edit-helper';
import { uniqueFixture } from './unique-upload';
import { TIMEOUT } from './timeouts';

// Fields the form does not print. One a person fills in is always flagged for checking, however confident
// the model was (review of 2026-10-29, item 7, option B). One the model infers (fault category) is accepted
// from its own level, with a "not sure" badge below the global threshold (issue #645).

const API = `http://localhost:${BACKEND_PORT}`;
const WORK_ORDER = path.join(path.dirname(fileURLToPath(import.meta.url)), 'fixtures', 'synthetic-sample-work-order.pdf');

/** The seeded repair template's fields; the person tests add one that a person fills in. */
async function repairFields(request: APIRequestContext) {
  const templates = await (
    await request.get(`${API}/report-templates`, { params: { report_type: 'repair', model: 'LSRFortessa' } })
  ).json();
  return templates[0].field_schema.fields as { name: string; filled_by_person?: boolean; inferred_by_model?: boolean; accept_level?: number }[];
}

// What each test made (a unit, its model and its template), removed after it; the reports go with the unit.
const made: { instrumentId: string; templateId: string; model: string }[] = [];

test.afterEach(async ({ request }) => {
  for (const m of made.splice(0)) {
    await expect
      .poll(async () => (await request.delete(`${API}/instruments/${m.instrumentId}`)).status(), { intervals: [200, 500], timeout: TIMEOUT.ui })
      .not.toBe(409);
    await request.delete(`${API}/report-templates/${m.templateId}`);
    const models = await (await request.get(`${API}/instrument-models`)).json();
    const record = models.find((r: { name: string }) => r.name === m.model);
    if (record) await request.delete(`${API}/instrument-models/${record.id}`);
  }
});

/**
 * A repair report found in the list by `marker` (its lab manager). No seeded template has a field a person fills
 * in, so this makes a model of its own whose repair template has one, `repair_outcome`.
 */
async function seedPersonReport(request: APIRequestContext, marker: string, finalize = false): Promise<string> {
  const model = `E2E-PersonModel-${marker}`;
  const instrument = await okJson<{ id: string }>(
    await request.post(`${API}/instruments`, {
      data: { name: model, model, manufacturer: 'E2E Maker', serial_number: `SN-${model}`, lab_manager: marker },
    }),
    'make instrument'
  );
  const fields = [...(await repairFields(request)), { name: 'repair_outcome', type: 'text', unit: null, notes: null, filled_by_person: true }];
  const template = await okJson<{ id: string }>(
    await request.post(`${API}/report-templates`, { data: { instrument_type: 'flow_cytometer', report_type: 'repair', model, fields } }),
    'make template'
  );
  made.push({ instrumentId: instrument.id, templateId: template.id, model });
  const { reportId } = await seedReport(request, { model, reportType: 'repair', templateId: template.id, instrumentId: instrument.id, finalize });
  return reportId;
}

test('the repair template marks fault category as inferred by the model, accepted from 60%', async ({ request }) => {
  const fields = await repairFields(request);
  expect(fields.filter((f) => f.filled_by_person)).toEqual([]);
  expect(fields.find((f) => f.name === 'fault_category')).toMatchObject({ inferred_by_model: true, accept_level: 0.6 });
  expect(fields.find((f) => f.name === 'serial_number')?.inferred_by_model).toBeUndefined();
});

test('a person field is flagged until it is marked as checked', async ({ page, request }) => {
  const marker = `E2E-PersonNew-${Date.now()}`;
  await seedPersonReport(request, marker);
  await openReviewFromList(page, marker);

  const field = page.locator('[data-field="repair_outcome"]');
  await expect(field).toHaveClass(/pending/);
  await expect(field.getByTestId('person-field-badge')).toHaveText('suggested, check it');
  // Fault category is no longer a person field.
  await expect(page.locator('[data-field="fault_category"]').getByTestId('person-field-badge')).toHaveCount(0);
  const pending = await page.locator('.field.pending').count();

  await field.getByRole('button', { name: 'Mark as checked' }).click();
  await expect(field).not.toHaveClass(/pending/);
  await expect(field.getByTestId('person-field-badge')).toHaveText('checked');
  await expect(page.locator('.field.pending')).toHaveCount(pending - 1);
});

test('a finalized report does not flag a person field', async ({ page, request }) => {
  const finalId = await seedPersonReport(request, `E2E-PersonFinal-${Date.now()}`, true);
  await page.goto(`/#/reports/${finalId}`);
  await expect(page.getByTestId('field-list')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId('person-field-badge')).toHaveCount(0);
});

test('a finalized report reopened with Edit does not flag fault category', async ({ page, request }) => {
  const marker = `E2E-InferredFinal-${Date.now()}`;
  await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker, finalize: true });
  await openReviewFromList(page, marker);
  await startEditing(page);
  const field = page.locator('[data-field="fault_category"]');
  await expect(field).not.toHaveClass(/pending/);
  await expect(field.getByRole('button', { name: /Mark as checked/ })).toHaveCount(0);
});

/**
 * Reads the sample work order with every confidence at 90% except fault category's. The stub's own confidences
 * vary from run to run, and it calls every value a sample, so the live flag is turned on to read the badge text.
 */
async function readWithFaultConfidence(page: Page, confidence: number) {
  await page.route('**/config', async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), live_claude: true } });
  });
  await page.route('**/extraction-jobs/*', async (route) => {
    const response = await route.fetch();
    const job = await response.json();
    if (job?.field_confidences) {
      for (const name of Object.keys(job.field_confidences)) job.field_confidences[name] = 0.9;
      job.field_confidences.fault_category = confidence;
    }
    await route.fulfill({ response, json: job });
  });
  await page.goto('/#/new');
  await page.locator('input[type="file"]').setInputFiles(uniqueFixture(WORK_ORDER));
  await page.click('button:has-text("Upload & read")');
  await page.waitForSelector('.class-row', { timeout: TIMEOUT.flow });
  await confirmClassification(page);
  await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.flow });
}

test('fault category below 60% is flagged and finalizing asks first', async ({ page }) => {
  await readWithFaultConfidence(page, 0.55);
  const field = page.locator('[data-field="fault_category"]');
  await expect(field).toHaveClass(/pending/);
  await expect(field.locator('.badge')).toHaveText('55% confident · review');
  await page.click('button:has-text("Save & finalize report")');
  await expect(page.locator('#finalize-confirm')).toBeVisible();
});

test('fault category from 60% is accepted as "not sure" and finalizing does not ask', async ({ page }) => {
  await readWithFaultConfidence(page, 0.65);
  const field = page.locator('[data-field="fault_category"]');
  await expect(field).not.toHaveClass(/pending/);
  await expect(field.locator('.badge')).toHaveText('65% confident · not sure');
  await expect(field.locator('.badge')).toHaveClass(/badge-warn/);
  await expect(field.getByRole('button', { name: /Mark as checked/ })).toHaveCount(0);
  await expect(page.locator('.field.pending')).toHaveCount(0);
  await page.click('button:has-text("Save & finalize report")');
  await expect(page.locator('.success-panel')).toBeVisible({ timeout: TIMEOUT.flow });
});

test('fault category at 70% or above is a normal confident reading', async ({ page }) => {
  await readWithFaultConfidence(page, 0.75);
  const badge = page.locator('[data-field="fault_category"] .badge');
  await expect(badge).toHaveText('75% confident');
  await expect(badge).toHaveClass(/badge-good/);
});

test('the template editor sets and clears "Filled in by a person"', async ({ page, request }) => {
  const model = `E2E-PersonTpl-${Date.now()}`;
  await page.goto('/#/new');
  await openAdminSection(page, 'templates');
  await page.click('button:has-text("+ New template")');
  await page.getByTestId('form-label').filter({ hasText: 'Model' }).locator('input').fill(model);
  await page.click('button:has-text("+ Add field")');
  const row = page.locator('.schema-field-row').nth(0);
  await row.locator('[aria-label="Field name"]').fill('outcome');
  const check = row.getByRole('checkbox', { name: /Filled in by a person/ });
  await expect(check).not.toBeChecked();
  await check.check();
  // Changing the type keeps the choice.
  await row.locator('[aria-label="Field type"]').selectOption('boolean');
  await expect(check).toBeChecked();
  await page.click('button:has-text("Create template")');
  await expect(page.getByTestId('template-row').filter({ hasText: model })).toBeVisible();

  const all = await (await request.get(`${API}/report-templates/all`)).json();
  const saved = all.find((t: { model: string | null }) => t.model === model);
  expect(saved.field_schema.fields[0].filled_by_person).toBe(true);

  await page.getByTestId('template-row').filter({ hasText: model }).locator('button:has-text("Edit")').click();
  const reopened = page.locator('.schema-field-row').nth(0).getByRole('checkbox', { name: /Filled in by a person/ });
  await expect(reopened).toBeChecked();
});

test('the template editor sets "Inferred by the model" and its accept level, not with a person field', async ({ page, request }) => {
  const model = `E2E-InferredTpl-${Date.now()}`;
  await page.goto('/#/new');
  await openAdminSection(page, 'templates');
  await page.click('button:has-text("+ New template")');
  await page.getByTestId('form-label').filter({ hasText: 'Model' }).locator('input').fill(model);
  await page.click('button:has-text("+ Add field")');
  const row = page.locator('.schema-field-row').nth(0);
  await row.locator('[aria-label="Field name"]').fill('cause_group');
  const person = row.getByRole('checkbox', { name: /Filled in by a person/ });
  const inferred = row.getByRole('checkbox', { name: /Inferred by the model/ });
  const level = row.getByRole('spinbutton', { name: /Accept from/ });
  await expect(level).toHaveCount(0);
  await person.check();
  await inferred.check();
  await expect(person).not.toBeChecked();
  await level.fill('60');
  await page.click('button:has-text("Create template")');
  await expect(page.getByTestId('template-row').filter({ hasText: model })).toBeVisible();

  const all = await (await request.get(`${API}/report-templates/all`)).json();
  const saved = all.find((t: { model: string | null }) => t.model === model);
  expect(saved.field_schema.fields[0]).toMatchObject({ inferred_by_model: true, accept_level: 0.6 });
  expect(saved.field_schema.fields[0].filled_by_person).toBeUndefined();

  await page.getByTestId('template-row').filter({ hasText: model }).locator('button:has-text("Edit")').click();
  const reopened = page.locator('.schema-field-row').nth(0);
  await expect(reopened.getByRole('checkbox', { name: /Inferred by the model/ })).toBeChecked();
  await expect(reopened.getByRole('spinbutton', { name: /Accept from/ })).toHaveValue('60');
});
