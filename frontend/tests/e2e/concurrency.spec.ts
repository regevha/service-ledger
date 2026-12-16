import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test, expect } from './coverage';
import { uniqueFixture } from './unique-upload';
import { TIMEOUT } from './timeouts';
import { finalizeFromReview } from './finalize-helper';
import { API_BASE, listReportIds, seedReport } from './helpers/api';
import { nextReportId, openReviewFromList } from './helpers/ui';

// Things that go wrong when two requests, two pages or a slow worker are involved: a finalize sent
// twice, a report finalized from two tabs, and a reading no reader has picked up.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURE = path.join(__dirname, 'fixtures', 'synthetic-confident-scan.pdf');
const SAVE_AND_FINALIZE = 'button:has-text("Save & finalize report")';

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

test('a double click on Save & finalize in the intake flow makes one finalized report', async ({ page, request }) => {
  const before = new Set(await listReportIds(request));
  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  const made = nextReportId(page);
  await page.getByTestId('intake-file-input').setInputFiles(uniqueFixture(FIXTURE));
  await page.click('button:has-text("Upload & classify")');
  const reportId = await made;
  await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.flow });

  await page.locator(SAVE_AND_FINALIZE).dblclick();
  // Fields the scan left flagged make the screen ask "Finalize anyway?" first; answer it with a double click too.
  const anyway = page.getByRole('button', { name: 'Finalize anyway' });
  if (await anyway.isVisible().catch(() => false)) await anyway.dblclick();
  await expect(page.getByTestId('intake-success')).toBeVisible({ timeout: TIMEOUT.ui });
  await expect(page.getByTestId('intake-error')).toHaveCount(0);

  // The test made exactly one report, and it is finalized.
  expect((await listReportIds(request)).filter((id) => !before.has(id))).toEqual([reportId]);
  expect((await (await request.get(`${API_BASE}/reports/${reportId}`)).json()).status).toBe('finalized');
});

test('finalizing a report that another page already finalized succeeds quietly and keeps the first finalize time', async ({ browser, request }) => {
  const marker = `E2E-TwoPages-${Date.now()}`;
  const { reportId } = await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker });

  const first = await (await browser.newContext()).newPage();
  const second = await (await browser.newContext()).newPage();
  try {
    await openReviewFromList(first, marker);
    await openReviewFromList(second, marker);
    await expect(first.locator(SAVE_AND_FINALIZE)).toBeVisible();
    await expect(second.locator(SAVE_AND_FINALIZE)).toBeVisible();

    await finalizeFromReview(first);
    await expect(first.locator('.review-actions')).toContainText('Finalized', { timeout: TIMEOUT.ui });

    // The second page still shows the old state. Finalizing again is not an error: the report is
    // returned as it is, and the screen shows it finalized.
    const finalizedAt = (await (await request.get(`${API_BASE}/reports/${reportId}`)).json()).finalized_at;
    await second.locator(SAVE_AND_FINALIZE).click();
    const anyway = second.getByRole('button', { name: 'Finalize anyway' });
    if (await anyway.isVisible().catch(() => false)) await anyway.click();
    await expect(second.locator('.review-actions')).toContainText('Finalized', { timeout: TIMEOUT.ui });
    await expect(second.locator('#save-error')).toHaveCount(0);
    expect((await (await request.get(`${API_BASE}/reports/${reportId}`)).json()).finalized_at).toBe(finalizedAt);
  } finally {
    await first.context().close();
    await second.context().close();
  }
  const report = await (await request.get(`${API_BASE}/reports/${reportId}`)).json();
  expect(report.status).toBe('finalized');
});

test('a reading no reader has picked up says so, keeps Cancel, and moves on by itself once the reader answers', async ({ page }) => {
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
  await page.click('button:has-text("Upload & classify")');

  // Still waiting, with a way out, while the poll runs.
  await expect(page.getByTestId('intake-working')).toBeVisible({ timeout: TIMEOUT.ui });
  await expect(page.getByTestId('intake-cancel')).toBeVisible();

  // Past 30 seconds with the job still pending, the screen says the reader has not started. There is no
  // time limit any more: no error card, and Cancel stays.
  await page.clock.runFor(30_000);
  await expect
    .poll(async () => {
      await page.clock.runFor(1_000);
      return page.getByTestId('intake-reader-not-started').count();
    }, { timeout: TIMEOUT.flow })
    .toBe(1);
  await expect(page.getByTestId('intake-reader-not-started')).toContainText('The reader has not started on this report yet');
  await expect(page.getByTestId('intake-working')).toBeVisible();
  await expect(page.getByTestId('intake-cancel')).toBeVisible();
  await expect(page.getByTestId('intake-error')).toHaveCount(0);

  // The worker answers now: the flow goes on to the next step by itself, with no click.
  await page.unroute('**/extraction-jobs/*');
  await expect(page.locator('[data-testid="field-list"], [data-testid="class-row"]').first()).toBeVisible({ timeout: TIMEOUT.flow });
  await expect(page.getByTestId('intake-reader-not-started')).toHaveCount(0);
  await expect(page.getByTestId('intake-error')).toHaveCount(0);
});
