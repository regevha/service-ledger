import { expect, type Page } from '@playwright/test';
import { finalizeFromReview } from './finalize-helper';

/**
 * Opens a finalized report for changes (issue #504): Edit, then Reopen in the confirmation. The report goes back
 * to in review on the server, and the form becomes editable with the normal actions.
 */
export async function startEditing(page: Page) {
  await page.click('.review-actions button:has-text("Edit")');
  await page.locator('#edit-confirm').getByRole('button', { name: 'Reopen' }).click();
  await expect(page.locator('.review-actions button:has-text("Save corrections")')).toBeVisible();
}

/** Saves and finalizes a reopened report again, answering "Finalize anyway?" if fields are flagged. */
export async function saveAndFinalize(page: Page) {
  await finalizeFromReview(page);
  await expect(page.locator('.report-heading-meta')).toContainText('Finalized');
  await expect(page.locator('.review-actions button:has-text("Edit")')).toBeVisible();
}
