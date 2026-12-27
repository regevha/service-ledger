import { test, expect } from '@playwright/test';

test('upload screen has a heading and the drop box, and no box for a name', async ({ page }) => {
  await page.goto('/#/new');
  await expect(page.getByRole('heading', { name: 'Add a service report' })).toBeVisible();
  await expect(page.locator('.dropzone').first()).toBeVisible();
  // A report's lab manager comes from its instrument, so the screen asks for no name.
  await expect(page.getByLabel(/Your name/)).toHaveCount(0);
});
