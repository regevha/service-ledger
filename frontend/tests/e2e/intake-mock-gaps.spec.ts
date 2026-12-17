import { test, expect } from '@playwright/test';

test('the new report screen shows its heading and supported formats before selection', async ({ page }) => {
  await page.goto('/#/new');
  await expect(page.getByRole('heading', { name: 'New report', exact: true })).toBeVisible();
  const picker = page.getByRole('button', { name: /Choose files/ });
  await expect(picker).toBeVisible();
  await expect(picker).toContainText('PDF, HTML or images');
  await expect(page.getByTestId('intake-upload')).toHaveCount(0);
});
