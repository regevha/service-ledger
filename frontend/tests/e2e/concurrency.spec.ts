import { tagNextReport } from './helpers/tagReport';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test, expect } from './coverage';
import { uniqueFixture } from './unique-upload';
import { TIMEOUT } from './timeouts';
import { finishReview, readyToFinishReview, flagReviewFields } from './finalize-helper';
import { API_BASE, seedReport } from './helpers/api';
import { openReviewFromList } from './helpers/ui';

// Things that go wrong when two requests, two pages or a slow worker are involved: a finalize sent
// twice, a report finalized from two tabs, and an extraction that never finishes.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURE = path.join(__dirname, 'fixtures', 'synthetic-confident-scan.pdf');

test('finalize sent twice at once: one wins, the other is refused, nothing breaks', async ({ request }) => {
  const { reportId } = await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: `E2E-Double-${Date.now()}` });
  const [a, b] = await Promise.all([
    request.post(`${API_BASE}/reports/${reportId}/finalize`),
    request.post(`${API_BASE}/reports/${reportId}/finalize`),
  ]);
  const statuses = [a.status(), b.status()].sort();
  // Never a server error, and at least one of them finalized the report. The second one is a 409
  // ("cannot finalize a report in status finalized") when it arrives after the first has committed.
  expect(statuses.every((s) => s === 200 || s === 409), `got ${statuses}`).toBe(true);
  expect(statuses).toContain(200);

  const report = await (await request.get(`${API_BASE}/reports/${reportId}`)).json();
  expect(report.status).toBe('finalized');
  expect(report.finalized_at).toBeTruthy();
});

test('a double click on Confirm & finish in the intake flow makes one finalized report', async ({ page, request }) => {
  const marker = `E2E-DoubleClick-${Date.now()}`;
  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  await tagNextReport(page, marker);
  await page.getByTestId('intake-file-input').setInputFiles(uniqueFixture(FIXTURE));
  await page.getByTestId('intake-upload').click();
  await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.flow });

  await readyToFinishReview(page);
  await finishReview(page).dblclick();
  await expect(page.getByTestId('intake-success')).toBeVisible({ timeout: TIMEOUT.ui });
  await expect(page.getByTestId('intake-error')).toHaveCount(0);

  const reports = await (await request.get(`${API_BASE}/reports`)).json();
  const mine = (reports.items ?? reports).filter((r: { technician_name?: string }) => r.technician_name === marker);
  expect(mine).toHaveLength(1);
  expect(mine[0].status).toBe('finalized');
});

test('finalizing a report that another page already finalized succeeds quietly and keeps the first finalize time', async ({ browser, request }) => {
  const marker = `E2E-TwoPages-${Date.now()}`;
  const { reportId } = await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker });

  const first = await (await browser.newContext()).newPage();
  const second = await (await browser.newContext()).newPage();
  try {
    await openReviewFromList(first, marker);
    await openReviewFromList(second, marker);
    await readyToFinishReview(first);
    await readyToFinishReview(second);
    await expect(finishReview(first)).toBeEnabled();
    await expect(finishReview(second)).toBeEnabled();
    await finishReview(first).click();
    await expect(first.getByTestId('report-completion')).toContainText('Report finalized', { timeout: TIMEOUT.ui });

    // The second page still shows the old state. Finalizing again is not an error: the report is
    // returned as it is, and the screen shows it finalized.
    const finalizedAt = (await (await request.get(`${API_BASE}/reports/${reportId}`)).json()).finalized_at;
    await finishReview(second).click();
    await expect(second.getByTestId('report-completion')).toContainText('Report finalized', { timeout: TIMEOUT.ui });
    await expect(second.locator('#save-error')).toHaveCount(0);
    expect((await (await request.get(`${API_BASE}/reports/${reportId}`)).json()).finalized_at).toBe(finalizedAt);
  } finally {
    await first.context().close();
    await second.context().close();
  }
  const report = await (await request.get(`${API_BASE}/reports/${reportId}`)).json();
  expect(report.status).toBe('finalized');
});

test('an extraction that never finishes stays pending, then offers Try again', async ({ page }) => {
  // The worker is stood in for by the browser: every poll of the job answers "pending".
  await page.clock.install();
  await page.route('**/extraction-jobs/*', async (route) => {
    if (route.request().method() !== 'GET') return route.continue();
    const real = await route.fetch();
    const job = await real.json();
    await route.fulfill({ response: real, json: { ...job, status: 'pending', error_message: null } });
  });

  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  await page.getByTestId('intake-file-input').setInputFiles(uniqueFixture(FIXTURE));
  await page.getByTestId('intake-upload').click();

  // Still waiting, with a way out, while the poll runs.
  await expect(page.getByTestId('intake-working')).toBeVisible({ timeout: TIMEOUT.ui });
  await page.clock.runFor(30_000);
  await expect(page.getByTestId('intake-working')).toBeVisible();
  await expect(page.getByTestId('intake-cancel')).toBeVisible();

  // Past the 90 second limit the poll gives up and says so.
  await expect
    .poll(async () => {
      await page.clock.runFor(20_000);
      return page.getByTestId('intake-error').count();
    }, { timeout: TIMEOUT.flow })
    .toBe(1);
  await expect(page.getByTestId('intake-error')).toContainText('taking longer than usual');
  await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Start over' })).toBeVisible();

  // Try again with a worker that answers: it goes through.
  await page.unroute('**/extraction-jobs/*');
  await page.getByRole('button', { name: 'Try again' }).click();
  await expect(page.locator('[data-testid="field-list"], [data-testid="class-row"]').first()).toBeVisible({ timeout: TIMEOUT.flow });
});

test('section navigation leaves another tab editable, conflicting edits remain protected @phone', async ({ page, request, context }) => {
  const { reportId } = await seedReport(request, {
    model: 'LSRFortessa', reportType: 'repair', reportDate: '2026-05-02',
    file: { name: 'concurrent-sections.pdf', contents: uniqueFixture(path.join(__dirname, 'fixtures', 'synthetic-pick-fields-form.pdf')).buffer },
  });
  const editor = await context.newPage();
  await editor.setViewportSize({ width: 1280, height: 850 });
  const route = '/#/reports/' + reportId;
  await editor.goto(route);
  const field = '[data-field="fault_description"] textarea';
  await expect(editor.locator(field)).toBeVisible();
  await flagReviewFields(page, { report_date: 0.99 });
  await page.goto(route);
  await page.getByRole('button', { name: 'Next →', exact: true }).click();
  await expect(page.locator(field)).toBeVisible();

  await editor.locator(field).fill('Saved in the first tab');
  await expect(editor.locator('.draft-actions [role=status]')).toContainText('Saved');
  await page.locator(field).fill('Unsubmitted second edit');
  await expect(page.locator('#save-error')).toContainText('changed elsewhere');
  await expect(page.locator(field)).toHaveValue('Unsubmitted second edit');
  const remote = await (await request.get(API_BASE + '/reports/' + reportId)).json();
  expect(remote.extracted_fields.fault_description).toBe('Saved in the first tab');
});
