import type { APIRequestContext, Page } from '@playwright/test';
import { test, expect } from './coverage';
import { seedReport, okJson, waitForExtraction, API_BASE } from './helpers/api';
import { TIMEOUT } from './timeouts';

// Re-read this document (#643): a saved report is translated and read again, the new reading is shown beside
// the report, and only the fields the person chooses are taken. Stub mode, invented data: the stub's values
// depend on the scan's file name, so a value edited by hand reads differently the second time.
// SHOTS_DIR (optional) makes the spec save a screenshot of each new state there, for the UI review.

const MODEL = 'LSRFortessa';
const TYPE = 'repair';

async function shot(page: Page, name: string) {
  if (process.env.SHOTS_DIR) await page.screenshot({ path: `${process.env.SHOTS_DIR}/${name}.png` });
}

type SavedReport = { status: string; report_date: string | null; finalized_at: string | null; extracted_fields: Record<string, unknown> };
const getReport = async (request: APIRequestContext, id: string) => okJson<SavedReport>(await request.get(`${API_BASE}/reports/${id}`), 'read report');

/** A report with the stub's reading, then one text field and the service date changed by hand: the "corrected" report. */
async function correctedReport(request: APIRequestContext, opts: { file?: string; finalize?: boolean; hebrew?: boolean } = {}) {
  const seeded = await seedReport(request, {
    model: MODEL,
    reportType: TYPE,
    technician: `E2E-Reread-${Date.now()}-${Math.floor(Math.random() * 1e4)}`,
    file: { name: opts.file ?? 'reread-visit.pdf', contents: '%PDF-1.4 reread' },
    extract: !opts.hebrew,
  });
  if (opts.hebrew) {
    // A Hebrew document is read only from an accepted translation.
    const tj = await okJson<{ id: string }>(await request.post(`${API_BASE}/attachments/${seeded.attachmentId}/translate`, { data: {} }), 'translate');
    await waitForExtraction(request, tj.id);
    const tr = await okJson<{ id: string }>(await request.get(`${API_BASE}/attachments/${seeded.attachmentId}/translation`), 'translation');
    await okJson(await request.post(`${API_BASE}/translations/${tr.id}/accept`, { data: {} }), 'accept');
    const ej = await okJson<{ id: string }>(await request.post(`${API_BASE}/attachments/${seeded.attachmentId}/extract`), 'extract');
    await waitForExtraction(request, ej.id);
  }
  const report = await okJson<{ applied_template: { field_schema: { fields: { name: string; type: string }[] } }; extracted_fields: Record<string, unknown> }>(
    await request.get(`${API_BASE}/reports/${seeded.reportId}`),
    'read report',
  );
  const textField = report.applied_template.field_schema.fields.find(
    (f) => f.type === 'text' && typeof report.extracted_fields[f.name] === 'string' && String(report.extracted_fields[f.name]).startsWith('[stub]'),
  )!.name;
  const stubValue = String(report.extracted_fields[textField]);
  await okJson(
    await request.patch(`${API_BASE}/reports/${seeded.reportId}/fields`, {
      data: { extracted_fields: { ...report.extracted_fields, [textField]: 'Corrected by hand' }, report_date: '2020-01-01' },
    }),
    'correct fields',
  );
  if (opts.finalize) await okJson(await request.post(`${API_BASE}/reports/${seeded.reportId}/finalize`), 'finalize');
  return { ...seeded, textField, stubValue };
}

async function open(page: Page, reportId: string) {
  await page.goto(`/#/reports/${reportId}`);
  await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.ui });
}

const fieldInput = (page: Page, name: string) => page.locator(`[data-testid="field-list"] [data-field="${name}"] textarea, [data-testid="field-list"] [data-field="${name}"] input`).first();

test('re-read a report in review: compare, take only the chosen field, keep the rest', async ({ page, request }) => {
  const r = await correctedReport(request);
  await open(page, r.reportId);
  await page.getByTestId('reread-start').scrollIntoViewIfNeeded();
  await shot(page, 'review-with-button');

  await page.getByTestId('reread-start').click();
  const compare = page.getByTestId('reread-compare');
  await expect(compare).toBeVisible({ timeout: TIMEOUT.flow });
  // The report itself is untouched while the comparison is open.
  expect((await getReport(request, r.reportId)).extracted_fields[r.textField]).toBe('Corrected by hand');

  const row = compare.locator(`[data-field="${r.textField}"]`);
  await expect(row).toContainText('Corrected by hand');
  await expect(row).toContainText(r.stubValue);
  await expect(compare.locator('[data-field="report_date"]')).toBeVisible();
  await expect(page.getByTestId('reread-same')).toContainText('agree');
  await expect(row.getByLabel('Keep mine')).toBeChecked();
  await expect(compare.getByRole('button', { name: 'Apply', exact: true })).toBeDisabled();
  await shot(page, 'compare');

  await row.getByLabel('Use new reading').check();
  await compare.getByRole('button', { name: 'Apply 1 new reading' }).click();
  await expect(page.getByTestId('reread-compare')).toHaveCount(0);
  await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.ui });

  const after = await getReport(request, r.reportId);
  expect(after.extracted_fields[r.textField]).toBe(r.stubValue);
  expect(after.report_date).toBe('2020-01-01'); // kept: not chosen
  expect(after.status).not.toBe('finalized');
  await expect(fieldInput(page, r.textField)).toHaveValue(r.stubValue);
});

test('Cancel on the comparison changes nothing', async ({ page, request }) => {
  const r = await correctedReport(request);
  await open(page, r.reportId);
  await page.getByTestId('reread-start').click();
  const compare = page.getByTestId('reread-compare');
  await expect(compare).toBeVisible({ timeout: TIMEOUT.flow });
  await compare.locator(`[data-field="${r.textField}"]`).getByLabel('Use new reading').check();
  await compare.getByRole('button', { name: 'Cancel' }).click();
  await expect(page.getByTestId('field-list')).toBeVisible();
  const after = await getReport(request, r.reportId);
  expect(after.extracted_fields[r.textField]).toBe('Corrected by hand');
  expect(after.report_date).toBe('2020-01-01');
});

test('unsaved edits switch Re-read off until they are saved', async ({ page, request }) => {
  const r = await correctedReport(request);
  await open(page, r.reportId);
  await fieldInput(page, r.textField).fill('Typed just now');
  await expect(page.getByTestId('reread-start')).toBeDisabled();
  await expect(page.getByText('Save your changes first.')).toBeVisible();
  await page.getByTestId('reread-start').scrollIntoViewIfNeeded();
  await shot(page, 'review-button-blocked');
  await page.getByRole('button', { name: 'Save corrections' }).click();
  await expect(page.getByTestId('reread-start')).toBeEnabled();
});

test('on a finalized report the Edit question comes first, then the re-read; finalizing again records a new date', async ({ page, request }) => {
  const r = await correctedReport(request, { finalize: true });
  const first = (await getReport(request, r.reportId)).finalized_at;
  await open(page, r.reportId);
  await page.getByTestId('reread-start').click();
  const confirm = page.locator('#edit-confirm');
  await expect(confirm).toContainText('re-read');
  await shot(page, 'finalized-confirm');
  // Asking changes nothing yet.
  expect((await getReport(request, r.reportId)).status).toBe('finalized');
  await confirm.getByRole('button', { name: 'Reopen and re-read' }).click();

  const compare = page.getByTestId('reread-compare');
  await expect(compare).toBeVisible({ timeout: TIMEOUT.flow });
  expect((await getReport(request, r.reportId)).status).toBe('in_review');
  await compare.locator('[data-field="report_date"]').getByLabel('Use new reading').check();
  await compare.getByRole('button', { name: 'Apply 1 new reading' }).click();
  await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.ui });
  const applied = await getReport(request, r.reportId);
  expect(applied.status).toBe('in_review');
  expect(applied.report_date).not.toBe('2020-01-01');
  expect(applied.extracted_fields[r.textField]).toBe('Corrected by hand');

  await okJson(await request.post(`${API_BASE}/reports/${r.reportId}/finalize`), 'finalize again');
  expect((await getReport(request, r.reportId)).finalized_at).not.toBe(first);
});

test('Cancel after the reopen leaves the report in review with its values', async ({ page, request }) => {
  const r = await correctedReport(request, { finalize: true });
  await open(page, r.reportId);
  await page.getByTestId('reread-start').click();
  await page.locator('#edit-confirm').getByRole('button', { name: 'Reopen and re-read' }).click();
  await expect(page.getByTestId('reread-compare')).toBeVisible({ timeout: TIMEOUT.flow });
  await page.getByTestId('reread-compare').getByRole('button', { name: 'Cancel' }).click();
  await expect(page.getByTestId('field-list')).toBeVisible();
  const after = await getReport(request, r.reportId);
  expect(after.status).toBe('in_review');
  expect(after.extracted_fields[r.textField]).toBe('Corrected by hand');
});

test('with a translation in force: review the new translation, then compare; Cancel drops one not yet accepted', async ({ page, request }) => {
  const r = await correctedReport(request, { file: 'hebrew-reread-visit.pdf', hebrew: true });
  const translationStatus = async () =>
    (await okJson<{ status: string }>(await request.get(`${API_BASE}/attachments/${r.attachmentId}/translation`), 'translation')).status;
  expect(await translationStatus()).toBe('accepted');

  // Cancel at the translation review: the translation in force stays.
  await open(page, r.reportId);
  await page.getByTestId('reread-start').click();
  await expect(page.locator('#translation-review')).toBeVisible({ timeout: TIMEOUT.flow });
  await expect(page.locator('#translation-review')).toContainText('earlier translation stays in use');
  await expect(page.getByRole('button', { name: 'Translate again' })).toHaveCount(0);
  await shot(page, 'translation-review');
  await page.getByTestId('reread-cancel').click();
  await expect(page.getByTestId('field-list')).toBeVisible();
  await expect.poll(translationStatus).toBe('accepted');
  expect((await getReport(request, r.reportId)).extracted_fields[r.textField]).toBe('Corrected by hand');

  // Again: accept the new translation, then the comparison appears.
  await page.getByTestId('reread-start').click();
  await expect(page.locator('#translation-review')).toBeVisible({ timeout: TIMEOUT.flow });
  await page.getByRole('button', { name: /Accept & continue/ }).click();
  await expect(page.getByTestId('reread-compare')).toBeVisible({ timeout: TIMEOUT.flow });
  // Owner decision D-6: an accepted new translation stays after Cancel.
  await page.getByTestId('reread-compare').getByRole('button', { name: 'Cancel' }).click();
  await expect(page.getByTestId('field-list')).toBeVisible();
  expect(await translationStatus()).toBe('accepted');
  expect((await getReport(request, r.reportId)).extracted_fields[r.textField]).toBe('Corrected by hand');
});

test('a reading that agrees with every field says so', async ({ page, request }) => {
  const r = await seedReport(request, {
    model: MODEL,
    reportType: TYPE,
    technician: `E2E-RereadSame-${Date.now()}`,
    file: { name: 'reread-same.pdf', contents: '%PDF-1.4 same' },
  });
  // The stub reads the same thing every time: the report already holds that reading.
  await open(page, r.reportId);
  await page.getByTestId('reread-start').click();
  await expect(page.getByTestId('reread-agrees')).toBeVisible({ timeout: TIMEOUT.flow });
  await shot(page, 'compare-agrees');
  await page.getByRole('button', { name: 'Back to the report' }).click();
  await expect(page.getByTestId('field-list')).toBeVisible();
});

test('a refused re-read shows why and a way back', async ({ page, request }) => {
  const r = await correctedReport(request);
  await open(page, r.reportId);
  await page.route('**/attachments/*/extract', (route) =>
    route.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ detail: 'This document is already being read. Wait for it to finish.' }) }),
  );
  await page.getByTestId('reread-start').click();
  await expect(page.getByTestId('reread-error')).toContainText('already being read');
  await shot(page, 'error');
  await page.getByRole('button', { name: 'Back to the report' }).click();
  await expect(page.getByTestId('field-list')).toBeVisible();
});
