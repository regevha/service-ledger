import { test, expect } from '@playwright/test';

test('upload screen has a heading and help below the drop box without a name field', async ({ page }) => {
  await page.goto('/#/new');
  await expect(page.getByRole('heading', { name: 'Add service reports' })).toBeVisible();
  const drop = await page.locator('.dropzone').first().boundingBox();
  await expect(page.getByLabel(/Your name/)).toHaveCount(0);
  const help = await page.getByTestId('intake-next-card').boundingBox();
  expect(help!.y).toBeGreaterThan(drop!.y);
});
