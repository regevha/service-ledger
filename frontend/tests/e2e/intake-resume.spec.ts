import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { test, expect } from './coverage';
import { uniqueFixture } from './unique-upload';
import { TIMEOUT } from './timeouts';

// "Try again" after the wait for a job broke off goes back to waiting for the same job (review of
// 2026-10-29, finding 2). It used to submit the document a second time, so the scan was read twice. The
// wait has no time limit any more (SL-204), so the break here is one look at the job that the server
// answers with an error.

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURE = path.join(__dirname, 'fixtures', 'synthetic-confident-scan.pdf');

test('Try again after a failed look at the job waits for the same job instead of submitting another', async ({ page }) => {
  const submits: string[] = [];
  const looks: string[] = [];
  page.on('request', (r) => {
    const path = new URL(r.url()).pathname;
    if (r.method() === 'POST' && /\/attachments\/[^/]+\/(translate|classify|extract)$/.test(path)) submits.push(path.split('/').pop()!);
    if (r.method() === 'GET' && /\/extraction-jobs\/[^/]+$/.test(path)) looks.push(path.split('/').pop()!);
  });

  // The first look at a job gets a server error; every look after that goes through.
  let failedJob: string | null = null;
  await page.route('**/extraction-jobs/*', async (route) => {
    if (route.request().method() !== 'GET' || failedJob) return route.continue();
    failedJob = new URL(route.request().url()).pathname.split('/').pop()!;
    // The real answer's headers (the API is on another origin, so its CORS headers must stay), with a 500.
    const real = await route.fetch();
    await route.fulfill({ response: real, status: 500, json: { detail: 'Internal Server Error' } });
  });

  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  await page.getByTestId('intake-file-input').setInputFiles(uniqueFixture(FIXTURE));
  await page.click('button:has-text("Upload & classify")');
  await expect(page.getByTestId('intake-error')).toBeVisible({ timeout: TIMEOUT.flow });
  await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible();
  expect(submits).toEqual(['translate']);
  expect(failedJob).not.toBeNull();
  const looksBefore = looks.length;

  // Try again looks at the same job again, and the flow goes on, one step at a time.
  await page.getByRole('button', { name: 'Try again' }).click();
  await expect(page.locator('[data-testid="field-list"], [data-testid="class-row"]').first()).toBeVisible({ timeout: TIMEOUT.flow });
  expect(looks[looksBefore]).toBe(failedJob);
  expect(submits.filter((s) => s === 'translate')).toHaveLength(1);
  expect(submits.filter((s) => s === 'classify')).toHaveLength(1);
});
