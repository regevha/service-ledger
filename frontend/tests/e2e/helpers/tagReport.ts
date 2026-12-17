import type { Page } from '@playwright/test';

// Identify drafts in tests that query the shared report list after navigating away.
export async function tagNextReport(page: Page, marker: string) {
  let tagged = false;
  await page.route('**/reports', route => {
    const req = route.request();
    if (tagged || req.method() !== 'POST') return route.fallback();
    tagged = true;
    return route.fallback({ postData: JSON.stringify({ ...req.postDataJSON(), technician_name: marker }) });
  });
}
