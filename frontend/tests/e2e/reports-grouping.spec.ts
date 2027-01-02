import { test, expect } from './coverage';
import { API_BASE, seedReport } from './helpers/api';

// The Reports list opens grouped by instrument: one card per instrument with its reports inside, a count,
// a "need review" chip and a link to the instrument page. "Group: Model" puts every unit of a model in one card.
// "Group: None" is the flat sortable table.

test('reports are grouped by instrument, and Group: None shows the flat table', async ({ page, request }) => {
  const stamp = Date.now();
  const a = `E2E-GroupA-${stamp}`;
  const b = `E2E-GroupB-${stamp}`;
  await seedReport(request, { model: 'LSRFortessa', reportType: 'repair', technician: a, finalize: true });
  await seedReport(request, { model: 'FACSAria III', reportType: 'preventive_maintenance', technician: b, finalize: true });

  await page.setViewportSize({ width: 1300, height: 900 });
  await page.goto('/#/reports');
  await expect(page.getByTestId('report-groups')).toBeVisible();
  await expect(page.getByTestId('group-select')).toHaveValue('instrument');
  // The grouped view has no column headers; sorting is the Sort by menu (see the sort-in-groups spec).
  await expect(page.locator('.report-row-head')).toHaveCount(0);

  const groupA = page.getByTestId('report-group').filter({ has: page.getByTestId('report-row').filter({ hasText: a }) });
  await expect(groupA).toHaveCount(1);
  await expect(groupA.locator('.report-group-head strong')).toHaveText('LSRFortessa');
  await expect(groupA.getByTestId('report-row').filter({ hasText: b })).toHaveCount(0);
  await expect(groupA.getByRole('button', { name: /Instrument page/ })).toBeVisible();

  // A row still opens its report.
  await groupA.getByTestId('report-row').filter({ hasText: a }).click();
  await expect(page.locator('[data-testid="field-list"], .back-link').first()).toBeVisible();
  await page.goBack();

  // None: one flat table with sortable headers; the choice is remembered.
  await page.getByTestId('group-select').selectOption('none');
  await expect(page.getByTestId('report-groups')).toHaveCount(0);
  await expect(page.getByTestId('sort-date')).toBeVisible();
  await page.reload();
  await expect(page.getByTestId('group-select')).toHaveValue('none');
});

test('Group: Model puts the reports of every unit of one model in one card, and the choice is remembered', async ({ page, request }) => {
  const stamp = Date.now();
  const model = `E2E-GM-${stamp}`;
  const units: { id: string; serial: string }[] = [];
  // Each unit's lab manager is a marker its report shows.
  const tags = [`E2E-GM1-${stamp}`, `E2E-GM2-${stamp}`];
  for (const n of [1, 2]) {
    const made = await request.post(`${API_BASE}/instruments`, {
      data: { name: `E2E GM ${n}`, model, manufacturer: 'E2E Maker', serial_number: `SN-GM-${stamp}-${n}`, lab_manager: tags[n - 1] },
    });
    expect(made.ok()).toBeTruthy();
    const body = await made.json();
    units.push({ id: body.id, serial: body.serial_number });
  }
  const templates = await (await request.get(`${API_BASE}/report-templates`, { params: { report_type: 'repair', model } })).json();
  for (const unit of units) {
    await seedReport(request, { instrumentId: unit.id, templateId: templates[0].id, model, reportType: 'repair', finalize: true });
  }

  await page.setViewportSize({ width: 1300, height: 900 });
  await page.goto('/#/reports');
  await expect(page.getByTestId('group-select')).toHaveValue('instrument');

  // By instrument the two units are two cards.
  const byUnit = page.getByTestId('report-group').filter({ has: page.getByTestId('report-row').filter({ hasText: tags[0] }) });
  await expect(byUnit).toHaveCount(1);
  await expect(byUnit.getByTestId('report-row').filter({ hasText: tags[1] })).toHaveCount(0);

  // By model they are one card: the model as its title, how many units, the maker, both reports, and no instrument page link.
  await page.getByTestId('group-select').selectOption('model');
  const card = page.getByTestId('report-group').filter({ has: page.getByTestId('report-row').filter({ hasText: tags[0] }) });
  await expect(card).toHaveCount(1);
  await expect(card.getByTestId('report-row').filter({ hasText: tags[1] })).toHaveCount(1);
  await expect(card.locator('.report-group-head strong')).toHaveText(model);
  await expect(card.getByTestId('group-units')).toHaveText('2 instruments');
  await expect(card.locator('.report-group-count')).toHaveText('2 reports');
  await expect(card.locator('.report-group-head')).toContainText('E2E Maker');
  await expect(card.getByRole('button', { name: /Instrument page/ })).toHaveCount(0);
  // Each row still says which unit it is.
  await expect(card.getByTestId('report-row').filter({ hasText: tags[1] })).toContainText(units[1].serial);

  // A row still opens its report.
  await card.getByTestId('report-row').filter({ hasText: tags[0] }).click();
  await expect(page.locator('[data-testid="field-list"], .back-link').first()).toBeVisible();
  await page.goBack();

  // Remembered, like the other choices.
  await page.reload();
  await expect(page.getByTestId('group-select')).toHaveValue('model');
  await expect(page.getByTestId('report-groups')).toBeVisible();
});

test('Group: Model for a single unit says "1 instrument", and the card fits a phone screen', async ({ page, request }) => {
  const stamp = Date.now();
  const model = `E2E-GM1-${stamp}`;
  const tag = `E2E-GM1T-${stamp}`;
  const made = await request.post(`${API_BASE}/instruments`, {
    data: { name: 'E2E GM solo', model, manufacturer: 'E2E Maker', serial_number: `SN-GM1-${stamp}`, lab_manager: tag },
  });
  expect(made.ok()).toBeTruthy();
  const unit = await made.json();
  const templates = await (await request.get(`${API_BASE}/report-templates`, { params: { report_type: 'repair', model } })).json();
  await seedReport(request, { instrumentId: unit.id, templateId: templates[0].id, model, reportType: 'repair', finalize: true });

  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto('/#/reports');
  await page.getByTestId('group-select').selectOption('model');
  const card = page.getByTestId('report-group').filter({ has: page.getByTestId('report-row').filter({ hasText: tag }) });
  await expect(card).toHaveCount(1);
  await expect(card.getByTestId('group-units')).toHaveText('1 instrument');
  await expect(card.locator('.report-group-count')).toHaveText('1 report');
  // nothing makes the page scroll sideways
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

// Reported 2026-11-04: with the results grouped by model there was no way to sort. The Sort by menu is
// there in both groupings now; the order applies to the rows inside each card, and the cards stay.
for (const grouping of ['model', 'instrument'] as const) {
  test(`Group: ${grouping} can be sorted, and the sort orders the rows inside each card`, async ({ page, request }) => {
    const stamp = Date.now();
    const model = `E2E-GS-${stamp}`;
    // One unit, so that both groupings give a single card holding all three reports. Its reports all show its
    // lab manager, so they are told apart (and sorted) by their report dates.
    const marker = `E2E-GS-${stamp}`;
    const made = await request.post(`${API_BASE}/instruments`, {
      data: { name: 'E2E GS', model, manufacturer: 'E2E Maker', serial_number: `SN-GS-${stamp}`, lab_manager: marker },
    });
    expect(made.ok()).toBeTruthy();
    const unit = await made.json();
    const templates = await (await request.get(`${API_BASE}/report-templates`, { params: { report_type: 'repair', model } })).json();
    const isoDates = ['2026-02-03', '2026-03-04', '2026-01-02'];
    // How the list shows each of those dates (one date format everywhere, SL-205; day first, #360).
    const dates = ['03/02/2026', '04/03/2026', '02/01/2026'];
    for (const reportDate of isoDates) {
      await seedReport(request, { instrumentId: unit.id, templateId: templates[0].id, model, reportType: 'repair', reportDate, finalize: true });
    }

    await page.setViewportSize({ width: 1300, height: 900 });
    await page.goto('/#/reports');
    await page.getByTestId('group-select').selectOption(grouping);
    const card = page.getByTestId('report-group').filter({ has: page.getByTestId('report-row').filter({ hasText: marker }) });
    await expect(card).toHaveCount(1);
    const shown = () => card.locator('[data-testid="report-row"] [data-label="Report date"]').allTextContents();

    await page.getByTestId('sort-select').selectOption('date:asc');
    await expect(page.getByTestId('report-groups'), 'still grouped after sorting').toBeVisible();
    await expect.poll(shown).toEqual([dates[2], dates[0], dates[1]]);
    await expect(page.getByTestId('result-count')).toContainText('sorted by report date');

    await page.getByTestId('sort-select').selectOption('date:desc');
    await expect.poll(shown).toEqual([dates[1], dates[0], dates[2]]);

    await page.getByTestId('sort-select').selectOption('');
    await expect(page.getByTestId('result-count')).not.toContainText('sorted by');
    expect(await shown()).toHaveLength(3);
  });
}
