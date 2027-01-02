import { type Page, expect } from '@playwright/test';
import { TIMEOUT } from '../timeouts';

// Getting to a screen, the way a person would: through the address and the tabs.

/** The Reports tab, once its table (or its empty-state hint) is showing. */
export async function openReports(page: Page): Promise<void> {
  await page.goto('/#/new');
  await page.getByTestId('tab-reports').click();
  await page.waitForSelector('.report-table, .empty-hint');
  await showFlatList(page);
}

/**
 * The Reports list opens grouped by instrument; most specs look at rows and sort headers, which belong to the
 * flat list, so they switch the Group choice to None first (specs of the grouped view do not call this).
 */
export async function showFlatList(page: Page): Promise<void> {
  await page.waitForSelector('[data-testid="group-select"], .empty-hint');
  const group = page.getByTestId('group-select');
  if (await group.count()) {
    await group.selectOption('none');
    await page.waitForSelector('.report-table:not(.report-groups), .empty-hint');
  }
}

/** On a phone the Trend section is folded and closed; this opens it (a no-op on a wide screen). */
export async function openTrendFold(page: Page): Promise<void> {
  const toggle = page.locator('.trend-section .trend-toggle');
  if ((await toggle.count()) && (await toggle.getAttribute('aria-expanded')) === 'false') await toggle.click();
}

/**
 * The instrument trend opens on the work dates (issue #449); this picks the first measured field, unless a field is
 * already picked, and waits for its chart.
 */
export async function showTrendChart(page: Page): Promise<void> {
  await openTrendFold(page);
  const picker = page.locator('.trend-section [aria-label="Field to chart"]');
  if ((await picker.inputValue()) === '__work_dates__') {
    const first = await picker.locator('option:not([value="__work_dates__"])').first().getAttribute('value');
    if (first) await picker.selectOption(first);
  }
  await page.waitForSelector('.trend-chart-wrap svg[role="img"]');
}

/** A report from the Reports list, found by text in its row (a lab manager used as a marker: seedReport's `technician`). */
export async function openReportFromList(page: Page, marker: string): Promise<void> {
  await openReports(page);
  await page.click(`[data-testid="report-row"]:has-text("${marker}")`);
}

/** The same, for a report that opens on the review screen: waits until its fields are showing. */
export async function openReviewFromList(page: Page, marker: string): Promise<void> {
  await openReportFromList(page, marker);
  await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.ui });
}

/** The Analytics tab, once its filter bar is showing. */
export async function openAnalytics(page: Page): Promise<void> {
  await page.goto('/#/new');
  await page.getByTestId('tab-analytics').click();
  await expect(page.getByTestId('analytics-filters')).toBeVisible({ timeout: TIMEOUT.ui });
}

/**
 * Presses "Confirm & continue" on the Classify screen. A report type read with low confidence is not
 * pre-selected, so when the type select is still empty the given type is chosen first.
 */
export async function confirmClassification(page: Page, reportType: string = 'repair'): Promise<void> {
  const typeSelect = page.locator('.class-row select').nth(1);
  if ((await typeSelect.inputValue()) === '') await typeSelect.selectOption(reportType);
  await page.click('button:has-text("Confirm & continue")');
}

/** The sections of Admin's menu, by the end of their test id (`admin-nav-<section>`) and their address (`#/admin/<section>`). */
export type AdminSection = 'email' | 'translation-review' | 'accuracy' | 'templates' | 'instruments' | 'aliases' | 'export' | 'help' | 'about';

/**
 * Admin, the way a person gets there from the screen that is showing: the Admin tab, or More > Admin on a phone
 * (where Admin has no tab of its own), or the top bar's More menu when the Admin tab has folded into it. Admin
 * opens on its home page of cards (SL-248).
 */
export async function openAdmin(page: Page): Promise<void> {
  // The top bar is there once New report shows (it has a tab at every width); isVisible below does not wait.
  await expect(page.getByTestId('tab-new')).toBeVisible({ timeout: TIMEOUT.ui });
  if (await page.getByTestId('tab-more').isVisible()) {
    await page.getByTestId('tab-more').click();
    await page.getByTestId('more-screen-admin').click();
  } else if (await page.getByTestId('tab-admin').isVisible()) {
    await page.getByTestId('tab-admin').click();
  } else {
    await page.getByTestId('topbar-more').click();
    await page.getByTestId('more-item-admin').click();
  }
  await expect(page.getByTestId('admin-screen')).toBeVisible({ timeout: TIMEOUT.ui });
}

/**
 * Admin > a section through Admin's menu. Templates and Instruments have had no tab of their own since SL-240: they
 * are reached only here, under Setup (or at their old addresses #/templates and #/instruments, which land here too).
 */
export async function openAdminSection(page: Page, section: AdminSection): Promise<void> {
  await openAdmin(page);
  await page.getByTestId(`admin-nav-${section}`).click();
  await expect(page.getByTestId(`admin-nav-${section}`)).toHaveAttribute('aria-current', 'page');
}

/** The test id of a main-navigation tab, from its label ("New report" -> tab-new). */
export function tabTestId(label: string): string {
  const ids: Record<string, string> = { 'New report': 'tab-new', Reports: 'tab-reports', Analytics: 'tab-analytics', Home: 'tab-home', Admin: 'tab-admin', More: 'tab-more' };
  return ids[label] ?? `tab-${label.toLowerCase()}`;
}

/**
 * The id of the next report the screen makes (the answer to its POST /reports). A report started on the screen
 * has no lab manager until it is on a unit that has one, so a spec finds its own report by this id. Start
 * waiting before the step that makes it: `const made = nextReportId(page); <upload>; const id = await made;`.
 */
export async function nextReportId(page: Page): Promise<string> {
  const response = await page.waitForResponse(
    (r) => r.request().method() === 'POST' && new URL(r.url()).pathname.endsWith('/reports') && r.status() === 201,
    { timeout: TIMEOUT.flow }
  );
  return ((await response.json()) as { id: string }).id;
}
