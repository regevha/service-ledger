// Issue #558, item 1 (SL-202): Back goes where the person came from, and its label says where that is.
import { type APIRequestContext } from '@playwright/test';
import { test, expect } from './coverage';
import { createNumericTemplate } from './numeric-fixture';
import { seedReport, API_BASE } from './helpers/api';

async function createInstrument(request: APIRequestContext, marker: string): Promise<{ id: string }> {
  const instrument = await (
    await request.post(`${API_BASE}/instruments`, {
      data: { name: marker, model: marker, manufacturer: 'E2E Maker', serial_number: `SN-${marker}` },
    })
  ).json();
  await createNumericTemplate(request, marker);
  return { id: instrument.id as string };
}

test('a report opened from Home: Back says Home and returns there', async ({ page, request }) => {
  await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: `E2E-Back-Home-${Date.now()}` });

  await page.goto('/#/home');
  await page.getByTestId('home-waiting-row').first().getByRole('button', { name: 'Review' }).click();
  await expect(page).toHaveURL(/#\/reports\/[0-9a-f-]{36}$/);

  await page.getByRole('button', { name: '← Back to Home' }).click();
  await expect(page.getByTestId('home-screen')).toBeVisible();
  await expect(page.getByTestId('tab-home')).toHaveAttribute('aria-current', 'page');
});

test('a Trend opened from Admin > Instruments: Back says Admin and returns to Instruments', async ({ page, request }) => {
  const marker = `E2E-Back-Instruments-${Date.now()}`;
  const instrument = await createInstrument(request, marker);
  await seedReport(request, { instrumentId: instrument.id, model: marker, reportType: 'repair', reportDate: '2026-02-01', fields: {}, finalize: true });

  await page.goto('/#/admin/instruments');
  await page.getByTestId('instrument-row').filter({ hasText: marker }).getByTestId('instrument-trend-link').click();
  await expect(page.getByTestId('trend-section')).toBeVisible();

  // Instruments lives in Admin since SL-240.
  await page.getByRole('button', { name: '← Back to Admin' }).click();
  await expect(page.getByTestId('tab-admin')).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('admin-nav-instruments')).toHaveAttribute('aria-current', 'page');
  await expect(page.getByTestId('instrument-row').filter({ hasText: marker })).toBeVisible();
});

test('a report opened from the instrument timeline: Back returns to the instrument page', async ({ page, request }) => {
  const marker = `E2E-Back-Timeline-${Date.now()}`;
  const instrument = await createInstrument(request, marker);
  await seedReport(request, { instrumentId: instrument.id, model: marker, reportType: 'repair', reportDate: '2026-02-01', fields: {}, finalize: true });

  await page.goto(`/#/reports/instrument/${instrument.id}`);
  await expect(page.locator('[aria-label="Field to chart"]')).toHaveValue('__work_dates__');
  await page.getByTestId('timeline-dot').first().click();
  await page.getByTestId('timeline-open').click();
  await expect(page).toHaveURL(/#\/reports\/[0-9a-f-]{36}$/);

  await page.getByRole('button', { name: '← Back to the instrument' }).click();
  await expect(page).toHaveURL(new RegExp(`#/reports/instrument/${instrument.id}$`));
  await expect(page.getByTestId('trend-section')).toBeVisible();
});
