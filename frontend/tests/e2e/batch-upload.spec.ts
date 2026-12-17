import { readFileSync } from 'node:fs';
import path from 'node:path';
import { test, expect } from './coverage';
import { uniquePdf } from './unique-upload';
import { API_BASE } from './helpers/api';
import { finalizeFromReview } from './finalize-helper';
import { summarize, runPool, stateForReportStatus, needsPerson, type BatchItem } from '../../src/batchState';

const CONFIDENT = readFileSync(path.join(process.cwd(), 'tests/e2e/fixtures/synthetic-confident-scan.pdf'));
const UNSURE = readFileSync(path.join(process.cwd(), 'tests/e2e/fixtures/synthetic-sample-work-order.pdf'));

// Several files at once: each is read on its own and ends ready to check, or stopped with a reason.

test('pure helpers: counts, states and the pool limit', async () => {
  const item = (state: BatchItem['state']): BatchItem => ({ id: 1, file: new File([], 'a.pdf'), state });
  expect(summarize([item('ready'), item('approved'), item('queued'), item('uploading'), item('failed'), item('duplicate')])).toEqual({
    total: 6,
    ready: 1,
    approved: 1,
    working: 2,
    stopped: 2,
  });
  expect(stateForReportStatus('finalized')).toBe('approved');
  expect(stateForReportStatus('extracted')).toBe('ready');
  expect(needsPerson(item('ready'))).toBe(true);
  expect(needsPerson(item('approved'))).toBe(false);

  let running = 0;
  let peak = 0;
  const seen: number[] = [];
  await runPool([1, 2, 3, 4, 5], 2, async (n) => {
    running += 1;
    peak = Math.max(peak, running);
    await new Promise((r) => setTimeout(r, 10));
    seen.push(n);
    running -= 1;
  });
  expect(peak).toBe(2);
  expect(seen.sort()).toEqual([1, 2, 3, 4, 5]);
});

test('several PDFs are read one by one and each is checked on its report screen', async ({ page, request }) => {
  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  await expect(page.getByTestId('open-batch')).toHaveCount(0);
  await page.getByTestId('intake-file-input').setInputFiles([
    { name: 'confident-a.pdf', mimeType: 'application/pdf', buffer: uniquePdf(CONFIDENT) },
    { name: 'confident-b.pdf', mimeType: 'application/pdf', buffer: uniquePdf(CONFIDENT) },
    { name: 'sample-work-order.pdf', mimeType: 'application/pdf', buffer: uniquePdf(UNSURE) },
  ]);
  await expect(page).toHaveURL(/#\/new\/queue/);
  await expect(page.getByTestId('tab-new')).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('batch-row')).toHaveCount(3);
  await expect(page.getByTestId('batch-row').first()).toHaveAttribute('data-state', 'queued');

  await page.getByTestId('batch-start').click();

  // The two confident files end ready to check; the one the stub cannot place stops with a reason.
  await expect(page.locator('[data-testid=batch-row][data-state=ready]')).toHaveCount(2, { timeout: 90_000 });
  await expect(page.getByTestId('batch-counts')).toContainText('2 ready for review');
  const stopped = page.locator('[data-testid=batch-row][data-state=attention], [data-testid=batch-row][data-state=ready]');
  await expect(stopped).toHaveCount(3, { timeout: 90_000 });
  await page.getByRole('button', { name: 'Confirm details' }).click();
  await expect(page.locator('select').first()).toBeVisible();
  await page.getByRole('button', { name: /Back to queue/ }).click();

  // Check one on the normal report screen, finalize it, and come back: it shows as approved.
  await page.getByTestId('batch-row').first().getByRole('button', { name: 'Review' }).click();
  await expect(page).toHaveURL(/#\/reports\//);
  await finalizeFromReview(page);
  const reportId = page.url().split('/reports/')[1];
  await expect.poll(async () => {
    const response = await request.get(`${API_BASE}/reports/${reportId}`);
    return (await response.json()).status;
  }, { timeout: 20_000 }).toBe('finalized');
  await page.goto('/#/batch');
  await expect(page.getByTestId('batch-row').first()).toHaveAttribute('data-state', 'approved', { timeout: 15_000 });
  await expect(page.getByTestId('batch-counts')).toContainText('1 finalized');
});

test('Home queue resumes translation after a refresh without uploading twice @phone', async ({ page }) => {
  let uploads = 0;
  page.on('request', request => {
    if (request.method() === 'POST' && /\/reports\/[^/]+\/attachments$/.test(request.url())) uploads++;
  });
  await page.goto('/#/home');
  await page.getByTestId('home-file-input').setInputFiles([`hebrew-othermaker-E2E${Date.now()}-scan.pdf`, 'confident-visit.pdf'].map(name =>
    ({ name, mimeType: 'application/pdf', buffer: uniquePdf(CONFIDENT) })));
  await page.getByTestId('batch-start').click();
  const translation = page.getByRole('button', { name: 'Review translation' });
  await expect(translation).toBeVisible({ timeout: 30000 });
  await expect(page.getByTestId('batch-next')).toBeVisible({ timeout: 30000 });
  await page.getByTestId('masthead-home').click();
  await page.reload();
  await page.getByTestId('home-queue').click();
  await translation.click();
  await expect(page.locator('#translation-review')).toBeVisible();
  await page.getByRole('button', { name: /Accept & continue/ }).click();
  await expect(page.locator('#add-instrument-panel')).toBeVisible({ timeout: 30000 });
  expect(uploads).toBe(2);
  await page.getByRole('button', { name: /Back to queue/ }).click();
  await expect(page.getByTestId('batch-row')).toHaveCount(2);
  await expect(translation).toHaveCount(0);
  await page.reload();
  await page.getByRole('button', { name: 'Confirm details' }).click();
  await expect(page.locator('#add-instrument-panel')).toBeVisible();
  expect(uploads).toBe(2);
});

test('an exact file read before is shown as already on file', async ({ page }) => {
  const same = uniquePdf(CONFIDENT);
  await page.goto('/#/batch');
  await expect(page).toHaveURL(/#\/new$/);
  await page.getByTestId('intake-file-input').setInputFiles([
    { name: 'first.pdf', mimeType: 'application/pdf', buffer: same },
    { name: 'other.pdf', mimeType: 'application/pdf', buffer: uniquePdf(CONFIDENT) },
  ]);
  await page.getByTestId('batch-start').click();
  await expect(page.locator('[data-testid=batch-row][data-state=ready]')).toHaveCount(2, { timeout: 90_000 });
  await page.getByTestId('batch-input').setInputFiles({ name: 'again.pdf', mimeType: 'application/pdf', buffer: same });
  await page.getByTestId('batch-start').click();
  await expect(page.locator('[data-testid=batch-row][data-state=duplicate]')).toHaveCount(1, { timeout: 30_000 });
});

test('refresh preserves uploaded work and identifies files still on the device', async ({ page }) => {
  const uploads: string[] = [];
  page.on('request', request => {
    if (request.method() === 'POST' && request.url().endsWith('/attachments')) uploads.push(request.url());
  });
  let release!: () => void;
  const blocked = new Promise<void>(resolve => { release = resolve; });
  await page.route('**/extraction-jobs/*', async route => {
    await blocked;
    await route.continue().catch(() => undefined);
  });
  await page.goto('/#/new');
  await page.getByTestId('intake-file-input').setInputFiles(['a', 'b', 'c'].map(name => ({
    name: name + '.pdf', mimeType: 'application/pdf', buffer: uniquePdf(CONFIDENT),
  })));
  await page.getByTestId('batch-start').click();
  try {
    await expect(page.locator('[data-testid=batch-row][data-state=language]')).toHaveCount(2);
    await expect(page.locator('[data-testid=batch-row][data-state=queued]')).toHaveCount(1);
    page.once('dialog', dialog => dialog.accept());
    await page.reload();
  } finally {
    release();
  }
  await expect(page.getByText(/File unavailable after refresh/)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Resume' })).toHaveCount(2);
  await page.getByRole('button', { name: 'Resume' }).first().click();
  await expect(page.getByTestId('field-list')).toBeVisible({ timeout: 30000 });
  expect(uploads).toHaveLength(2);
});
