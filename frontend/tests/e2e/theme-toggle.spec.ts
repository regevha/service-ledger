import { test, expect } from './coverage';

// Light / dark: starts in the device's setting, the top-bar button changes it (the only theme control since
// SL-240 removed Admin > Appearance), and the choice is kept in this browser.

const bg = (page: import('@playwright/test').Page) => page.evaluate(() => getComputedStyle(document.body).backgroundColor);

test('the first visit follows the device; the toggle then keeps the choice', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'dark' });
  await page.goto('/#/new');
  const html = page.locator('html');
  await expect(html).not.toHaveAttribute('data-theme', /.+/);
  const darkBg = await bg(page);
  const toggle = page.getByTestId('theme-toggle');
  await expect(toggle).toHaveAccessibleName('Switch to light mode');

  await toggle.click();
  await expect(html).toHaveAttribute('data-theme', 'light');
  await expect(toggle).toHaveAccessibleName('Switch to dark mode');
  expect(await bg(page)).not.toBe(darkBg);

  await page.reload();
  await expect(html).toHaveAttribute('data-theme', 'light');
  await expect(page.getByTestId('theme-toggle')).toHaveAccessibleName('Switch to dark mode');
});

test('a light device can be switched to dark with the top-bar switch; Admin has no theme choice of its own', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'light' });
  // The old Appearance address opens Admin's first page, Email intake, with no colour-mode choice anywhere in Admin.
  await page.goto('/#/admin/appearance');
  await expect(page.getByTestId('admin-nav-email')).toHaveAttribute('aria-current', 'page');
  await expect(page.getByRole('radiogroup', { name: 'Colour mode' })).toHaveCount(0);
  await expect(page.getByTestId('appearance')).toHaveCount(0);
  const toggle = page.getByTestId('theme-toggle');
  await expect(toggle).toHaveAccessibleName('Switch to dark mode');
  await toggle.click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
  await expect(toggle).toHaveAccessibleName('Switch to light mode');
});
