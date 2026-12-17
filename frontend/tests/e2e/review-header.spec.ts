import { test, expect } from './coverage';
import { seedReport } from './helpers/api';
import { openReviewFromList } from './helpers/ui';

test('a draft shows one attention summary and no separate scan tabs', async ({ page, request }) => {
  const marker = `E2E-ReviewHead-${Date.now()}`;
  await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: marker });
  await openReviewFromList(page, marker);
  await expect(page.getByRole('heading', { name: 'What the report says' })).toHaveCount(0);
  await expect(page.getByTestId('checked-count')).toHaveCount(0);
  await expect(page.locator('.field').first()).toBeVisible();
  const flagged = await page.locator('.field.pending').count();
  const strip = page.getByTestId('attention-strip');
  if (flagged) await expect(strip).toContainText(String(flagged) + ' field');
  else await expect(strip).toHaveCount(0);
  await expect(page.getByRole('button', { name: /^(Hide|Show) scan$/ })).toHaveCount(0);
  await page.getByRole('button', { name: 'Report actions' }).click();
  await expect(page.getByRole('menuitem', { name: 'Delete report' })).toBeVisible();
});
