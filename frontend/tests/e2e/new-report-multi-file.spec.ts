import { readFileSync } from 'node:fs';
import { test, expect } from './coverage';

// Several PDFs chosen or dropped on the New report screen go to the batch screen, as on Home.
// Nothing is uploaded here: the batch screen only lists the files until the person starts it.
const PDF = () => Buffer.from('%PDF-1.4\n% synthetic test file\n');
const pdf = (name: string) => ({ name, mimeType: 'application/pdf', buffer: PDF() });

test('two PDFs chosen on the New report screen open the batch screen with both listed', async ({ page }) => {
  await page.goto('/#/new');
  await expect(page.getByTestId('open-batch')).toHaveCount(0);
  await expect(page.getByLabel(/Your name|Technician/)).toHaveCount(0);
  await page.getByTestId('intake-file-input').setInputFiles([pdf('multi-a.pdf'), pdf('multi-b.pdf')]);
  await expect(page.getByTestId('batch-screen')).toBeVisible();
  await expect(page).toHaveURL(/#\/new\/queue/);
  await expect(page.getByTestId('batch-row')).toHaveCount(2);
  await expect(page.getByTestId('batch-row').first()).toHaveAttribute('data-state', 'queued');
  await expect(page.getByTestId('batch-row').nth(1)).toHaveAttribute('data-state', 'queued');
  await page.getByRole('button', { name: 'Remove multi-a.pdf' }).click();
  await page.getByRole('button', { name: 'Remove multi-b.pdf' }).click();
  await expect(page).toHaveURL(/#\/new$/);
  await expect(page.getByTestId('intake-dropzone')).toBeVisible();
  await expect(page.getByTestId('open-batch')).toHaveCount(0);
});

test('three PDFs dropped on the dropzone open the batch screen', async ({ page }) => {
  await page.goto('/#/new');
  const dt = await page.evaluateHandle(() => {
    const d = new DataTransfer();
    for (const n of ['drop-a.pdf', 'drop-b.pdf', 'drop-c.pdf']) d.items.add(new File(['%PDF-1.4'], n, { type: 'application/pdf' }));
    return d;
  });
  await page.locator('body').dispatchEvent('drop', { dataTransfer: dt });
  await expect(page.getByTestId('batch-screen')).toBeVisible();
  await expect(page.getByTestId('batch-row')).toHaveCount(3);
});

test('one PDF keeps the single-report flow', async ({ page }) => {
  await page.goto('/#/new');
  await page.getByTestId('intake-file-input').setInputFiles(pdf('only-one.pdf'));
  await expect(page).toHaveURL(/#\/new/);
  await expect(page.getByTestId('batch-screen')).toHaveCount(0);
  await expect(page.locator('.report-target strong')).toHaveText('only-one.pdf');
  await expect(page.getByTestId('intake-upload')).toBeEnabled();
});

const PIXEL = 'iVBORw0KGgoAAAANSUhEUgAAAAoAAAAKCAIAAAACUFjqAAAAFklEQVR4nGP8//8/A27AhEeOYeRKAwCl4wMRx3ocVQAAAABJRU5ErkJggg==';
const sample = () => ({ name: 'synthetic-confident-scan.pdf', mimeType: 'application/pdf', buffer: readFileSync(new URL('./fixtures/synthetic-confident-scan.pdf', import.meta.url)) });

test('mixed intake can correct a suggested split, reorder, and queue the result', async ({ page }) => {
  await page.goto('/#/new');
  const photo = await page.evaluate(() => {
    const canvas = document.createElement('canvas');
    canvas.width = 800;
    canvas.height = 600;
    return canvas.toDataURL().split(',')[1];
  });
  await page.getByTestId('intake-file-input').setInputFiles([
    { name: 'page-photo.png', mimeType: 'image/png', buffer: Buffer.from(photo, 'base64') },
    sample(),
  ]);
  await expect(page.getByRole('heading', { name: 'Group pages into reports' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Upload 2 reports' })).toBeEnabled();
  await page.getByRole('combobox', { name: 'Move page 1 of report 2' }).selectOption({ label: 'Report 1' });
  const group = page.getByRole('group', { name: 'Report 1 · 2 pages' });
  await group.getByRole('button', { name: 'Move up' }).last().click();
  await expect(group.getByRole('listitem').first()).toContainText('synthetic-confident-scan.pdf');
  await page.getByRole('button', { name: 'Upload 1 report' }).click();
  await expect(page.getByTestId('batch-row')).toHaveCount(1);
  await expect(page.getByTestId('batch-row')).toContainText('synthetic-confident-scan-grouped.pdf');
});

test('Home opens the same grouping preview for mixed files', async ({ page }) => {
  await page.goto('/#/');
  await page.getByTestId('home-file-input').setInputFiles([
    sample(),
    { name: 'page-photo.png', mimeType: 'image/png', buffer: Buffer.from(PIXEL, 'base64') },
  ]);
  await expect(page.getByRole('heading', { name: 'Group pages into reports' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Upload 2 reports' })).toBeEnabled();
});

test('HTML must be selected separately and a rejected selection keeps the previous file', async ({ page }) => {
  await page.goto('/#/new');
  const input = page.getByTestId('intake-file-input');
  const html = { name: 'report.htm', mimeType: 'text/html', buffer: Buffer.from('<html>Service report</html>') };
  await input.setInputFiles(html);
  await expect(page.getByTestId('intake-upload')).toBeEnabled();
  await input.setInputFiles([html, pdf('page.pdf')]);
  await expect(page.getByRole('alert')).toContainText('one HTML report at a time');
  await expect(page.getByTestId('intake-dropzone')).toContainText('report.htm');
  await page.getByRole('button', { name: 'Clear selection' }).click();
  await expect(page.getByTestId('intake-upload')).toHaveCount(0);
  await expect(page.getByRole('alert')).toHaveCount(0);
});

test('camera pages stay together and cancel returns to an empty picker @phone', async ({ page }) => {
  await page.goto('/#/new');
  const photo = (n: number) => ({ name: 'page-' + n + '.png', mimeType: 'image/png', buffer: Buffer.from(PIXEL, 'base64') });
  const camera = page.locator('input[capture="environment"]');
  await camera.setInputFiles(photo(1));
  await expect(page.getByTestId('intake-take-photo')).toHaveText('Add photo');
  await camera.setInputFiles(photo(2));
  await expect(page.getByRole('group', { name: 'Report 1 · 2 pages' })).toBeVisible();
  await page.getByLabel('Add photo to report 1').setInputFiles(photo(3));
  await expect(page.getByRole('group', { name: 'Report 1 · 3 pages' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Upload 1 report' })).toBeEnabled();
  await page.getByRole('button', { name: 'Cancel' }).click();
  await expect(page.getByTestId('intake-dropzone')).toBeVisible();
  await expect(page.getByTestId('open-batch')).toHaveCount(0);
});
