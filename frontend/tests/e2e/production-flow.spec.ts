import { readFileSync } from 'node:fs';
import { test, expect } from './coverage';
import { uniquePdf } from './unique-upload';
import { API_BASE, seedReport } from './helpers/api';
import { finalizeFromReview, draftSaved } from './finalize-helper';

const pdf = readFileSync(new URL('./fixtures/synthetic-confident-scan.pdf', import.meta.url));

for (const mobile of [false, true]) {
  test('review two real queued reports ' + (mobile ? '@phone' : 'desktop'), async ({ page, request }, info) => {
    test.setTimeout(100_000);
    await page.goto('/#/new');
    await page.getByTestId('intake-file-input').setInputFiles(['a', 'b'].map(id => ({
      name: id + '.pdf', mimeType: 'application/pdf', buffer: uniquePdf(pdf),
    })));
    await page.getByTestId('batch-start').click();
    await expect(page.locator('[data-testid=batch-row][data-state=ready]')).toHaveCount(2, { timeout: 60_000 });
    await page.getByTestId('batch-next').click();
    await expect(page.locator('.draft-actions')).toBeVisible();
    const first = page.url();
    if (mobile) await page.reload();
    await expect(page.locator('.draft-actions')).toBeVisible();
    await page.screenshot({ path: info.outputPath('review.png') });
    await finalizeFromReview(page);
    const done = page.getByTestId('report-completion');
    await expect(done).toContainText('1 report left');
    await expect(page).toHaveURL(first);
    await page.screenshot({ path: info.outputPath('next.png') });
    await done.getByRole('button', { name: 'Review next report' }).click();
    await expect(page).not.toHaveURL(first);
    await finalizeFromReview(page);
    await expect(done).toContainText('Batch complete');
    await expect(done).toContainText('2 reports finalized');
    for (const url of [first, page.url()]) {
      const report = await request.get(API_BASE + '/reports/' + url.split('/reports/')[1]);
      expect((await report.json()).status).toBe('finalized');
    }
    await page.screenshot({ path: info.outputPath('done.png') });
    await done.getByRole('button', { name: mobile ? 'Upload more reports' : 'Back to home' }).click();
    await expect(page).toHaveURL(mobile ? /#\/new/ : /#\/home/);
    if (mobile) await expect(page.getByTestId('intake-dropzone')).toBeVisible();
  });
}

test('an older response cannot discard edits typed during an autosave', async ({ page, request }) => {
  const { reportId } = await seedReport(request, { model: 'LSRFortessa', reportType: 'repair' });
  await page.goto('/#/reports/' + reportId);
  let release!: () => void;
  const hold = new Promise<void>(resolve => { release = resolve; });
  let count = 0;
  await page.route('**/reports/' + reportId + '/fields', async route => {
    count++;
    const response = await route.fetch();
    if (count === 1) await hold;
    await route.fulfill({ response });
  });
  const text = page.locator('[data-field="fault_description"] textarea');
  await text.fill('First edit');
  await expect.poll(() => count).toBe(1);
  await text.fill('Latest edit');
  release();
  await expect(draftSaved(page)).toContainText('Saved');
  await expect.poll(() => count).toBe(2);
  await page.reload();
  await expect(text).toHaveValue('Latest edit');
});

test('discard in the leave dialog cancels a pending autosave', async ({page, request}) => {
  const { reportId, extractedFields } = await seedReport(request, {model: 'LSRFortessa', reportType: 'repair'});
  await page.goto('/#/reports/' + reportId);
  const input = page.locator('[data-field="fault_description"] textarea');
  await input.fill('Do not persist this change');
  await page.getByTestId('tab-analytics').click();
  const dialog = page.locator('#leave-dialog');
  await expect(dialog).toBeVisible();
  // Leave the dialog open longer than the entire autosave debounce interval.
  await page.waitForTimeout(850);
  await dialog.getByRole('button', {name:'Discard changes'}).click();
  await expect(page).toHaveURL(/#\/analytics/);
  const saved = await (await request.get(API_BASE + '/reports/' + reportId)).json();
  expect(saved.extracted_fields).toEqual(extractedFields);
});

test('a lost PATCH response reconciles only matching server data', async ({page, request}) => {
  const {reportId} = await seedReport(request, {model:'LSRFortessa', reportType:'repair'});
  const url = API_BASE + '/reports/' + reportId;
  await page.goto('/#/reports/' + reportId);
  await page.route('**/reports/' + reportId + '/fields', async route => {
    await route.fetch();
    await route.abort('connectionreset');
  }, {times:1});
  const input = page.locator('[data-field="fault_description"] textarea');
  await input.fill('Saved despite lost response');
  await expect(draftSaved(page)).toContainText('Saved');
  await request.patch(url + '/fields', {data:{extracted_fields:{fault_description:'Another reviewer'}}});
  await input.fill('Local conflicting edit');
  await expect(page.locator('.draft-actions [role=alert]')).toHaveText('Not saved');
  await expect(page.locator('#save-error')).toContainText('changed elsewhere');
  await expect(input).toHaveValue('Local conflicting edit');
  expect((await (await request.get(url)).json()).extracted_fields.fault_description).toBe('Another reviewer');
});
