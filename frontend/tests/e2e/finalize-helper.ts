import { expect, type Locator, type Page } from '@playwright/test';
import { TIMEOUT } from './timeouts';

export const draftActions = (page: Page) => page.locator('.draft-actions');
export const draftSaved = (page: Page) => draftActions(page).getByRole('status');
export const finishReview = (page: Page) => draftActions(page).getByRole('button', { name: 'Confirm & finish', exact: true });
const advanceReview = (page: Page) => draftActions(page).getByRole('button', { name: /^(Confirm & next|Next) →$/ });

/** Check the visible flags, then use the primary action to advance through each phone section. */
export async function readyToFinishReview(page: Page): Promise<void> {
  await expect(draftActions(page)).toBeVisible({ timeout: TIMEOUT.ui });
  const check = page.getByTestId('field-list').getByRole('button', { name: /^Mark as checked:/ });
  const finish = finishReview(page);
  const next = advanceReview(page);

  for (let section = 0; section < 30; section++) {
    while (await check.count()) await check.first().click();
    await expect(finish.or(next)).toBeVisible();
    if (await finish.isVisible()) return;
    await next.click();
  }

  throw new Error('Review did not reach its last section');
}

export async function finalizeFromReview(page: Page): Promise<void> {
  await readyToFinishReview(page);
  await finishReview(page).click();
}

export async function flagReviewFields(page: Page, fieldConfidences: Record<string, number>) {
  await page.route(/\/reports\/[a-f0-9-]{36}(?:\/fields)?$/, async (route) => {
    const method = route.request().method();
    if (method !== 'GET' && method !== 'PATCH') return route.fallback();
    const response = await route.fetch();
    if (!response.ok()) return route.fulfill({ response });
    const report = await response.json();
    if (report.review_state) report.review_state.field_confidences = fieldConfidences;
    await route.fulfill({ response, json: report });
  });
}

/** Walk the phone flow until the specified field's section is open. */
export async function advanceToReviewField(page: Page, field: Locator): Promise<void> {
  const check = page.getByTestId('field-list').getByRole('button', { name: /^Mark as checked:/ });
  const next = advanceReview(page);
  for (let section = 0; section < 30; section++) {
    if (await field.isVisible()) return;
    while (await check.count()) await check.first().click();
    await next.click();
  }
  throw new Error('Review did not reach the requested field');
}
