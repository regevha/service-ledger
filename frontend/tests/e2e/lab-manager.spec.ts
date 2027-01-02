import { type APIRequestContext, type Page } from '@playwright/test';
import { test, expect } from './coverage';
import { TIMEOUT } from './timeouts';
import { API_BASE, clearSavedFilters, okJson, seedReport, setLabManager } from './helpers/api';
import { openAdminSection, openAnalytics, openReports } from './helpers/ui';
import { downloadCsv } from './helpers/csv';

// The lab manager is set on the instrument (issue #450): the editor has a "Lab manager" box, the instrument page
// names it in its header line, and every report of the instrument shows it, read-only, wherever a report shows its
// lab manager. The Lab manager filter, the CSV export and saved filters match the instrument's value. Each test
// makes its own units (a model of its own, an invented name with a stamp) and deletes them, with their reports, at
// the end; the seeded fleet units are never given a lab manager, because every spec shares them.

type Unit = { id: string; name: string; serial_number: string; model: string; templateId: string };

const createdUnits: string[] = [];

test.afterEach(async ({ request }) => {
  while (createdUnits.length) await request.delete(`${API_BASE}/instruments/${createdUnits.pop()}`);
});

/** A unit of a model of its own, with a repair template for that model, and the lab manager given (or none). */
async function ownUnit(request: APIRequestContext, tag: string, labManager: string | null): Promise<Unit> {
  const stamp = `${Date.now()}-${Math.floor(Math.random() * 1e6)}`;
  const model = `E2E-LM-${tag}-${stamp}`;
  const unit = await okJson<Omit<Unit, 'templateId'>>(
    await request.post(`${API_BASE}/instruments`, {
      data: { name: `E2E LM ${tag} ${stamp}`, model, manufacturer: 'E2E Maker', serial_number: `SN-LM-${tag}-${stamp}`, lab_manager: labManager },
    }),
    'make a unit'
  );
  createdUnits.push(unit.id);
  const template = await okJson<{ id: string }>(
    await request.post(`${API_BASE}/report-templates`, {
      data: { instrument_type: 'flow_cytometer', report_type: 'repair', model, fields: [{ name: 'summary', type: 'text' }] },
    }),
    'make a template'
  );
  return { ...unit, model, templateId: template.id };
}

/** A repair report on the unit: read by the stub worker, and finalized when asked. */
async function reportOn(request: APIRequestContext, unit: Unit, finalize = false): Promise<string> {
  const { reportId } = await seedReport(request, {
    instrumentId: unit.id,
    templateId: unit.templateId,
    model: unit.model,
    reportType: 'repair',
    finalize,
  });
  return reportId;
}

async function labManagerOf(request: APIRequestContext, instrumentId: string): Promise<string | null> {
  return (await okJson<{ lab_manager: string | null }>(await request.get(`${API_BASE}/instruments/${instrumentId}`), 'read the unit')).lab_manager;
}

/** A box of the instrument editor, by the start of its label. */
const editorBox = (page: Page, label: string) =>
  page.getByTestId('form-label').filter({ hasText: new RegExp(`^\\s*${label}`) }).locator('input').first();

/** The report rows of the Reports list (flat) that name this unit, by its serial number. */
const rowsOf = (page: Page, unit: { serial_number: string }) => page.getByTestId('report-row').filter({ hasText: unit.serial_number });

test('AC-01 AC-02: the editor sets, changes and clears the lab manager, and the instrument page names it', async ({ page, request }) => {
  const stamp = Date.now();
  const name = `E2E-LM-Editor-${stamp}`;
  const serial = `SN-LM-Editor-${stamp}`;
  await page.goto('/#/new');
  await openAdminSection(page, 'instruments');

  // New: the box sits after Distributor, is optional, and is stored without its outer spaces.
  await page.click('button:has-text("+ New instrument")');
  const labels = await page.getByTestId('form-label').allTextContents();
  const distributorAt = labels.findIndex((t) => t.trim().startsWith('Distributor'));
  expect(distributorAt, 'the editor has a Distributor box').toBeGreaterThanOrEqual(0);
  expect(labels[distributorAt + 1].trim()).toMatch(/^Lab manager/);
  await expect(editorBox(page, 'Lab manager')).toHaveAttribute('placeholder', 'Name (optional)');
  await expect(page.getByTestId('form-label').filter({ hasText: /^\s*Lab manager/ }).locator('.required-mark')).toHaveCount(0);
  await editorBox(page, 'Name').fill(name);
  await editorBox(page, 'Model').fill(`E2E-LM-Editor-Model-${stamp}`);
  await editorBox(page, 'Manufacturer').fill('E2E Maker');
  await editorBox(page, 'Serial number').fill(serial);
  await editorBox(page, 'Lab manager').fill('  Dana Example ');
  await page.click('button:has-text("Create instrument")');
  const row = page.getByTestId('instrument-row').filter({ hasText: name });
  await expect(row).toBeVisible({ timeout: TIMEOUT.ui });

  const instruments = await okJson<{ id: string; serial_number: string }[]>(await request.get(`${API_BASE}/instruments`), 'list instruments');
  const id = instruments.find((i) => i.serial_number === serial)!.id;
  createdUnits.push(id);
  expect(await labManagerOf(request, id)).toBe('Dana Example');

  // The instrument page ends its header line with the lab manager.
  await page.goto(`/#/reports/instrument/${id}`);
  await expect(page.locator('.instrument-meta')).toContainText(' · Lab manager: Dana Example');

  // Edit: the box holds the value; a new one replaces it.
  await page.goto('/#/admin/instruments');
  await row.locator('button:has-text("Edit")').click();
  await expect(editorBox(page, 'Lab manager')).toHaveValue('Dana Example');
  await editorBox(page, 'Lab manager').fill('Robin Example');
  await page.click('button:has-text("Save changes")');
  await expect.poll(() => labManagerOf(request, id)).toBe('Robin Example');
  await page.goto(`/#/reports/instrument/${id}`);
  await expect(page.locator('.instrument-meta')).toContainText('Lab manager: Robin Example');

  // Spaces only clear it, and the page then says nothing about a lab manager.
  await page.goto('/#/admin/instruments');
  await row.locator('button:has-text("Edit")').click();
  await editorBox(page, 'Lab manager').fill('   ');
  await page.click('button:has-text("Save changes")');
  await expect.poll(() => labManagerOf(request, id)).toBeNull();
  await page.goto(`/#/reports/instrument/${id}`);
  await expect(page.locator('.instrument-meta')).toContainText(serial);
  await expect(page.locator('.instrument-meta')).not.toContainText('Lab manager');
});

test('AC-03 AC-04 AC-06: every report shows its instrument\'s current lab manager, read-only, and a change shows at once', async ({ page, request }) => {
  const stamp = Date.now();
  const first = `Dana Example ${stamp}`;
  const second = `Robin Example ${stamp}`;
  const unit = await ownUnit(request, 'Reports', first);
  const draftId = await reportOn(request, unit);
  const finalId = await reportOn(request, unit, true);

  // The list: both rows show the unit's lab manager.
  await openReports(page);
  await expect(rowsOf(page, unit)).toHaveCount(2);
  await expect(rowsOf(page, unit).locator('[data-label="Lab manager"]')).toHaveText([first, first]);

  // The review screen of the draft and the page of the finalized report: one plain line, no box, link or button.
  for (const reportId of [draftId, finalId]) {
    await page.goto(`/#/reports/${reportId}`);
    await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.ui });
    const line = page.getByTestId('review-lab-manager');
    await expect(line).toHaveText(`Lab manager: ${first}`);
    await expect(line.locator('input, textarea, select, button, a')).toHaveCount(0);
    await expect(page.getByRole('textbox', { name: /lab manager/i })).toHaveCount(0);
  }

  // The instrument page's work timeline rows show it too.
  await page.goto(`/#/reports/instrument/${unit.id}`);
  const history = page.getByTestId('work-dates-row');
  await expect(history).toHaveCount(2, { timeout: TIMEOUT.ui });
  await expect(history.locator('[data-label="Lab manager"]')).toHaveText([first, first]);

  // The API takes no lab manager for one report: sent to a new report or to a draft's fields, it is ignored.
  const bare = await okJson<{ id: string; technician_name: string | null }>(
    await request.post(`${API_BASE}/reports`, { data: { technician_name: 'Someone Else' } }),
    'create a report with a name'
  );
  expect(bare.technician_name).toBeNull();
  await request.delete(`${API_BASE}/reports/${bare.id}`, { params: { force: 'true' } });
  const patched = await okJson<{ technician_name: string | null }>(
    await request.patch(`${API_BASE}/reports/${draftId}/fields`, { data: { technician_name: 'Someone Else' } }),
    'send a name with the fields'
  );
  expect(patched.technician_name).toBe(first);

  // Changing the unit's lab manager changes every report, with no other step.
  await setLabManager(request, unit.id, second);
  await page.goto(`/#/reports/${finalId}`);
  await expect(page.getByTestId('review-lab-manager')).toHaveText(`Lab manager: ${second}`, { timeout: TIMEOUT.ui });
  await openReports(page);
  await expect(rowsOf(page, unit).locator('[data-label="Lab manager"]')).toHaveText([second, second]);
  for (const reportId of [draftId, finalId]) {
    expect((await okJson<{ technician_name: string | null }>(await request.get(`${API_BASE}/reports/${reportId}`), 'read the report')).technician_name).toBe(second);
  }
  const byOld = await okJson<{ id: string }[]>(await request.get(`${API_BASE}/reports`, { params: { technician: first } }), 'filter by the old name');
  expect(byOld.map((r) => r.id)).not.toContain(draftId);
  expect(byOld.map((r) => r.id)).not.toContain(finalId);
});

test('AC-05: a report whose instrument has no lab manager, or that has no instrument, shows none', async ({ page, request }) => {
  const unit = await ownUnit(request, 'None', null);
  const reportId = await reportOn(request, unit, true);

  await openReports(page);
  await expect(rowsOf(page, unit)).toHaveCount(1);
  await expect(rowsOf(page, unit).locator('[data-label="Lab manager"]')).toHaveText('—');

  await page.goto(`/#/reports/${reportId}`);
  await expect(page.getByTestId('field-list')).toBeVisible({ timeout: TIMEOUT.ui });
  await expect(page.getByTestId('review-lab-manager')).toHaveCount(0);

  await page.goto(`/#/reports/instrument/${unit.id}`);
  await expect(page.locator('.instrument-meta')).toContainText(unit.serial_number, { timeout: TIMEOUT.ui });
  await expect(page.locator('.instrument-meta')).not.toContainText('Lab manager');
  await expect(page.getByTestId('work-dates-row').locator('[data-label="Lab manager"]')).toHaveText('—');

  // A report on no instrument at all has none either.
  const bare = await okJson<{ id: string; technician_name: string | null }>(await request.post(`${API_BASE}/reports`, { data: {} }), 'create a report');
  expect(bare.technician_name).toBeNull();
});

test.describe('the Lab manager filter', () => {
  test.beforeEach(async ({ request }) => clearSavedFilters(request));
  test.afterEach(async ({ request }) => clearSavedFilters(request));

  test('AC-07 AC-08: the filter, the CSV export and a saved filter match the instrument\'s lab manager, ignoring case', async ({ page, request }) => {
    const stamp = Date.now();
    const dana = await ownUnit(request, 'FilterA', `Dana Example ${stamp}`);
    const robin = await ownUnit(request, 'FilterB', `Robin Example ${stamp}`);
    const danaReport = await reportOn(request, dana, true);
    const robinReport = await reportOn(request, robin, true);
    // Part of the name, in other letter case: only Dana's unit matches.
    const typed = `ANA EXAMPLE ${stamp}`;

    // Reports: the box keeps its place and narrows the list.
    await openReports(page);
    await expect(rowsOf(page, dana)).toHaveCount(1);
    await expect(rowsOf(page, robin)).toHaveCount(1);
    await page.fill('input[aria-label="Lab manager"]', typed);
    await expect(rowsOf(page, robin)).toHaveCount(0);
    await expect(rowsOf(page, dana)).toHaveCount(1);
    const listed = await okJson<{ id: string }[]>(await request.get(`${API_BASE}/reports`, { params: { technician: typed } }), 'filter the list');
    expect(listed.map((r) => r.id)).toEqual([danaReport]);

    // The CSV export with the same filter holds the same report, with the lab manager in its column.
    await page.getByTestId('tab-admin').click();
    await expect(page.getByTestId('admin-screen')).toBeVisible();
    // Admin opens on its home page of cards (SL-248); Data export is one click away.
    await page.getByTestId('admin-nav-export').click();
    await page.getByLabel('Lab manager', { exact: true }).fill(typed);
    await expect(page.getByTestId('admin-match-count')).toContainText('1 report ');
    const file = await downloadCsv(page, page.getByTestId('admin-export-link'));
    expect(file.rows.map((r) => r.id)).toEqual([danaReport]);
    expect(file.rows[0].technician_name).toBe(`Dana Example ${stamp}`);

    // Analytics: the same box sends the same condition, and counts only the matching report.
    // (Reports and Analytics share their filters, so the condition may already be there when the tab opens.)
    const fleet = page.waitForRequest((r) => r.url().includes('/analytics/fleet') && /technician=/.test(r.url()));
    await openAnalytics(page);
    await page.getByTestId('analytics-filters').getByLabel('Lab manager').fill(typed);
    await fleet;
    const counted = await okJson<{ finalized_report_count: number }>(
      await request.get(`${API_BASE}/analytics/fleet`, { params: { technician: typed } }),
      'analytics with the filter'
    );
    expect(counted.finalized_report_count).toBe(1);

    // A saved filter holding the lab manager key opens and runs as before, now on the instrument's value.
    const saved = await request.post(`${API_BASE}/saved-report-filters`, {
      data: { name: `Lab ${stamp}`, filters: { technician: `robin example ${stamp}` } },
    });
    expect(saved.status()).toBe(201);
    await openReports(page);
    await page.selectOption('select[aria-label="Saved filters"]', { label: `Lab ${stamp}` });
    await expect(page.locator('input[aria-label="Lab manager"]')).toHaveValue(`robin example ${stamp}`);
    await expect(rowsOf(page, robin)).toHaveCount(1);
    await expect(rowsOf(page, dana)).toHaveCount(0);
    const bySaved = await okJson<{ id: string }[]>(
      await request.get(`${API_BASE}/reports`, { params: { technician: `robin example ${stamp}` } }),
      'filter like the saved filter'
    );
    expect(bySaved.map((r) => r.id)).toEqual([robinReport]);
  });
});

test.describe('on a phone', { tag: '@phone' }, () => {
  test('AC-01 AC-02 AC-03: the editor box, the instrument page line and the review line fit a phone', async ({ page, request }) => {
    const stamp = Date.now();
    const manager = `Dana Example ${stamp}`;
    const unit = await ownUnit(request, 'Phone', manager);
    const reportId = await reportOn(request, unit);
    const width = page.viewportSize()!.width;

    // The editor's box is there, and inside the screen.
    await page.goto('/#/admin/instruments');
    await page.click('button:has-text("New instrument")');
    const box = await editorBox(page, 'Lab manager').boundingBox();
    expect(box, 'the Lab manager box is shown').not.toBeNull();
    expect(box!.x + box!.width).toBeLessThanOrEqual(width);

    // The instrument page's header line.
    await page.goto(`/#/reports/instrument/${unit.id}`);
    await expect(page.locator('.instrument-meta')).toContainText(`Lab manager: ${manager}`, { timeout: TIMEOUT.ui });

    // The review line, as plain text inside the screen.
    await page.goto(`/#/reports/${reportId}`);
    const line = page.getByTestId('review-lab-manager');
    await expect(line).toHaveText(`Lab manager: ${manager}`, { timeout: TIMEOUT.ui });
    const lineBox = await line.boundingBox();
    expect(lineBox!.x + lineBox!.width).toBeLessThanOrEqual(width);
    await expect(line.locator('input, textarea, select, button, a')).toHaveCount(0);

    // The list card names it.
    await openReports(page);
    await expect(rowsOf(page, unit).locator('[data-label="Lab manager"]')).toContainText(manager);
  });
});
