import path from 'node:path';
import { fileURLToPath } from 'node:url';
import type { APIRequestContext } from '@playwright/test';
import { test, expect } from './coverage';
import { uniqueFixture } from './unique-upload';
import { TIMEOUT } from './timeouts';
import { API_BASE, listReportIds, okJson } from './helpers/api';

// SL-193 (UX review must-fix 1, B1 and C1): the reading of a new report goes on while another tab is shown
// and is there when the person comes back; a report uploaded in the app and left before it was read can be
// continued from its own page and from Home; "Start over" after an error removes the draft it made.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURE = path.join(__dirname, 'fixtures', 'synthetic-confident-scan.pdf');

/** A report uploaded the way the app does it (a draft, then its scan), then left before anything read it. */
async function uploadedNotRead(request: APIRequestContext): Promise<string> {
  const report = await okJson<{ id: string }>(await request.post(`${API_BASE}/reports`, { data: {} }), 'create report');
  await okJson(await request.post(`${API_BASE}/reports/${report.id}/attachments`, { multipart: { file: uniqueFixture(FIXTURE) } }), 'upload scan');
  return report.id;
}

test('the reading goes on while another tab is shown, and the flow is there when you come back', async ({ page }) => {
  // Hold every answer about a job, so the report is still being read while the person is on Home.
  let release!: () => void;
  const gate = new Promise<void>((resolve) => (release = resolve));
  await page.route('**/extraction-jobs/*', async (route) => {
    if (route.request().method() !== 'GET') return route.continue();
    await gate;
    await route.continue();
  });

  await page.goto('/#/new');
  await page.getByTestId('intake-file-input').setInputFiles(uniqueFixture(FIXTURE));
  await page.click('button:has-text("Upload & classify")');
  await expect(page.getByTestId('intake-working')).toBeVisible({ timeout: TIMEOUT.ui });
  await expect(page.getByTestId('intake-working-leave')).toContainText('come back to New report');

  await page.getByTestId('tab-home').click();
  await expect(page.getByTestId('home-screen')).toBeVisible();
  await expect(page.getByTestId('intake-working')).toBeHidden();

  release();
  await page.getByTestId('tab-new').click();
  await expect(page).toHaveURL(/#\/new$/);
  await expect(page.getByTestId('intake-dropzone')).toBeHidden();
  await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.flow });
});

test('a report uploaded in the app and not read: Continue on its page reads it', async ({ page, request }) => {
  const reportId = await uploadedNotRead(request);
  await page.goto(`/#/reports/${reportId}`);
  await expect(page.getByTestId('unread-panel')).toContainText('uploaded in the app');
  await expect(page.getByText('No template could be resolved')).toHaveCount(0);

  await page.getByTestId('report-continue').click();
  await expect(page).toHaveURL(new RegExp(`#/new/${reportId}$`));
  await expect(page.getByText('Continuing a report uploaded in the app')).toBeVisible();
  await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.flow });
});

test('a report uploaded in the app and not read: Home lists it with Continue', async ({ page, request }) => {
  const reportId = await uploadedNotRead(request);
  await page.goto('/#/home');
  const row = page.locator(`[data-testid="home-unfinished-row"][data-report-id="${reportId}"]`);
  await expect(row).toContainText('Not read yet', { timeout: TIMEOUT.ui });

  await row.getByTestId('home-unfinished-continue').click();
  await expect(page).toHaveURL(new RegExp(`#/new/${reportId}$`));
  await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.flow });
});

test('"Start over" after an error removes the draft it made', async ({ page, request }) => {
  const before = new Set(await listReportIds(request));
  await page.route('**/attachments/*/translate', (route) =>
    route.request().method() === 'POST'
      ? route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ detail: 'Simulated failure' }) })
      : route.continue()
  );

  await page.goto('/#/new');
  await page.getByTestId('intake-file-input').setInputFiles(uniqueFixture(FIXTURE));
  await page.click('button:has-text("Upload & classify")');
  await expect(page.getByTestId('intake-error')).toBeVisible({ timeout: TIMEOUT.flow });

  await page.getByTestId('intake-start-over').click();
  await expect(page.getByTestId('intake-dropzone')).toBeVisible({ timeout: TIMEOUT.ui });
  await expect
    .poll(async () => (await listReportIds(request)).filter((id) => !before.has(id)), { timeout: TIMEOUT.ui })
    .toEqual([]);
});
