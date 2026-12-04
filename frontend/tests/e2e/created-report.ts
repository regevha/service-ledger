import type { Page } from '@playwright/test';

/** Wait before clicking Upload so concurrent suites can identify their own draft. */
export function waitForCreatedReport(page: Page) {
  return page.waitForResponse((response) =>
    response.request().method() === 'POST' && new URL(response.url()).pathname === '/reports' && response.ok(),
  ).then(async (response) => ((await response.json()) as { id: string }).id);
}
