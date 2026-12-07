import { test, expect } from './coverage';
import { API_BASE } from './helpers/api';

test('an existing report keeps its pinned fields after an ordinary template edit', async ({ page, request }) => {
  const instruments = await request.get(`${API_BASE}/instruments`);
  expect(instruments.ok()).toBeTruthy();
  const instrument = (await instruments.json())[0];
  const create = await request.post(`${API_BASE}/report-templates`, {
    data: {
      instrument_type: instrument.instrument_type,
      report_type: 'repair',
      model: `Revision demo ${Date.now()}`,
      fields: [{ name: 'historic_snapshot_value', type: 'text' }, { name: 'reading_value', type: 'text' }],
    },
  });
  expect(create.ok()).toBeTruthy();
  const { id: templateId } = await create.json();
  const makeReport = async () => {
    const draft = await request.post(`${API_BASE}/reports`, { data: {} });
    expect(draft.ok()).toBeTruthy();
    const { id } = await draft.json();
    const selection = await request.patch(`${API_BASE}/reports/${id}/template`, {
      data: { instrument_id: instrument.id, template_id: templateId },
    });
    expect(selection.ok()).toBeTruthy();
    return id;
  };

  const oldId = await makeReport();
  const saved = await request.patch(`${API_BASE}/reports/${oldId}/fields`, {
    data: { extracted_fields: { historic_snapshot_value: 'Original confirmed value', reading_value: 'Not measured' } },
  });
  expect(saved.ok()).toBeTruthy();
  const edited = await request.patch(`${API_BASE}/report-templates/${templateId}`, {
    data: { fields: [{ name: 'future_snapshot_value', type: 'text' }, { name: 'reading_value', type: 'number', unit: 'kPa' }] },
  });
  expect(edited.ok()).toBeTruthy();
  const newId = await makeReport();

  await page.goto(`/#/reports/${oldId}`);
  await expect(page.getByRole('textbox', { name: 'Historic snapshot value', exact: true })).toHaveValue('Original confirmed value');
  await expect(page.getByRole('textbox', { name: 'Future snapshot value', exact: true })).toHaveCount(0);
  await expect(page.getByRole('textbox', { name: 'Reading value', exact: true })).toHaveValue('Not measured');
  await page.goto(`/#/reports/${newId}`);
  await expect(page.getByRole('spinbutton', { name: 'Reading value', exact: true })).toBeVisible();
  await expect(page.getByRole('textbox', { name: 'Future snapshot value', exact: true })).toBeVisible();
  await expect(page.getByRole('textbox', { name: 'Historic snapshot value', exact: true })).toHaveCount(0);
});
