import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { readFileSync } from 'node:fs';
import { test, expect } from './coverage';
import { uniqueFixture, uniquePdf } from './unique-upload';
import { TIMEOUT } from './timeouts';

// Issue #476, option (a): when the connection drops during intake, the screens say what happens.
// Each test holds the next status check, takes the browser offline, then lets that request go, so the
// request is really sent while offline (not answered by a route handler).

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURE = path.join(__dirname, 'fixtures', 'synthetic-confident-scan.pdf');

async function holdNextJobCheck(page: import('@playwright/test').Page) {
  let release!: () => void;
  const held = new Promise<void>((r) => (release = r));
  let seen!: () => void;
  const arrived = new Promise<void>((r) => (seen = r));
  await page.route('**/extraction-jobs/*', async (route) => {
    if (route.request().method() !== 'GET') return route.continue();
    seen();
    await held;
    await route.continue().catch(() => undefined);
  });
  return { arrived, release };
}

test('New report: going offline while a report is read says so, and Try again works once back online', async ({ page }) => {
  const hold = await holdNextJobCheck(page);
  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  await page.getByTestId('intake-file-input').setInputFiles(uniqueFixture(FIXTURE));
  await page.click('button:has-text("Upload & classify")');
  await hold.arrived;
  await page.context().setOffline(true);
  hold.release();

  const error = page.getByTestId('intake-error');
  await expect(error).toBeVisible({ timeout: TIMEOUT.flow });
  await expect(error).toContainText("You're offline. The report may keep reading on the server.");
  await expect(error).toContainText('Reports');
  await expect(error).not.toContainText('uvicorn');

  await page.unrouteAll({ behavior: 'ignoreErrors' });
  await page.context().setOffline(false);
  await page.getByRole('button', { name: 'Try again' }).click();
  await expect(page.locator('[data-testid="field-list"], [data-testid="class-row"]').first()).toBeVisible({ timeout: TIMEOUT.flow });
});

test('Several PDFs: a file cut off by going offline says so and can be tried again', async ({ page }) => {
  const CONFIDENT = readFileSync(FIXTURE);
  const hold = await holdNextJobCheck(page);
  await page.goto('/#/new');
  await page.getByTestId('tab-new').click();
  await page.getByTestId('open-batch').click();
  await page.getByTestId('batch-input').setInputFiles([{ name: 'offline-a.pdf', mimeType: 'application/pdf', buffer: uniquePdf(CONFIDENT) }]);
  await page.getByTestId('batch-start').click();
  await expect(page.getByTestId('batch-keep-open')).toContainText('Keep this tab open until every file is read.');
  await hold.arrived;
  await page.context().setOffline(true);
  hold.release();

  const row = page.getByTestId('batch-row').first();
  await expect(row).toHaveAttribute('data-state', 'failed', { timeout: TIMEOUT.flow });
  await expect(row).toContainText("You're offline. This file stopped. Press Try again when you're back online.");
  await expect(page.getByTestId('batch-keep-open')).toHaveCount(0);

  await page.unrouteAll({ behavior: 'ignoreErrors' });
  await page.context().setOffline(false);
  await row.getByRole('button', { name: 'Try again' }).click();
  await expect(row).toHaveAttribute('data-state', /ready|attention/, { timeout: 90_000 });
});
