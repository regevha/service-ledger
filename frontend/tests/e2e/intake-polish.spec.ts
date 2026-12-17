import { test, expect } from './coverage';

test('the desktop upload target opens one picker for supported report files', async ({ page }) => {
  await page.goto('/#/new');
  const picker = page.getByRole('button', { name: /Choose files/ });
  await expect(picker).toHaveCount(1);
  await expect(picker).toContainText('PDF, HTML or images');
  await expect(picker).toContainText('Drop anywhere');
  await expect(page.getByRole('button', { name: 'Take photo' })).toHaveCount(0);
  await expect(page.locator('.intake-upload').getByRole('textbox')).toHaveCount(0);
  await expect(page.getByTestId('intake-upload')).toHaveCount(0);

  const chooser = page.waitForEvent('filechooser');
  await picker.press('Enter');
  expect((await chooser).isMultiple()).toBe(true);
  await (await chooser).setFiles({
    name: 'selected.pdf',
    mimeType: 'application/pdf',
    buffer: Buffer.from('%PDF-1.4'),
  });
  await expect(page.getByTestId('intake-dropzone')).toContainText('selected.pdf');
  await expect(page.getByTestId('intake-upload')).toBeEnabled();
});

test.describe('on a phone', { tag: '@phone' }, () => {
  test('the camera and file picker open separate inputs', async ({ page }) => {
    await page.goto('/#/new');
    const picker = page.getByRole('button', { name: /Choose files/ });
    await expect(picker).toHaveCount(1);
    await expect(picker).toBeVisible();
    const chooser = page.waitForEvent('filechooser');
    await page.getByRole('button', { name: 'Take photo' }).tap();
    const camera = await chooser;
    expect(camera.isMultiple()).toBe(false);
    expect(await camera.element().getAttribute('capture')).toBe('environment');
    expect(await camera.element().getAttribute('accept')).toBe('image/*');
  });
});
