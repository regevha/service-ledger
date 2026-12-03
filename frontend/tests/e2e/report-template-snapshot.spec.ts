import { test, expect } from './coverage';

test('an existing report keeps its pinned fields after an ordinary template edit', async ({ page, request }) => {
  const instruments = await request.get('/instruments');
  expect(instruments.ok()).toBeTruthy();
  const instrument = (await instruments.json())[0];
  const create = await request.post('/report-templates', {
    data: {
      instrument_type: instrument.instrument_type,
      report_type: 'repair',
      model: `Revision demo ${Date.now()}`,
      fields: [{ name: 'historic_snapshot_value', type: 'text' }],
    },
  });
  expect(create.ok()).toBeTruthy();
  const { id: templateId } = await create.json();
  const makeReport = async () => {
    const draft = await request.post('/reports', { data: {} });
    expect(draft.ok()).toBeTruthy();
    const { id } = await draft.json();
    const selection = await request.patch(`/reports/${id}/template`, {
      data: { instrument_id: instrument.id, template_id: templateId },
    });
    expect(selection.ok()).toBeTruthy();
    return id;
  };

  const oldId = await makeReport();
  const saved = await request.patch(`/reports/${oldId}/fields`, {
    data: { extracted_fields: { historic_snapshot_value: 'Original confirmed value' } },
  });
  expect(saved.ok()).toBeTruthy();
  const edited = await request.patch(`/report-templates/${templateId}`, {
    data: { fields: [{ name: 'future_snapshot_value', type: 'text' }] },
  });
  expect(edited.ok()).toBeTruthy();
  const newId = await makeReport();

  await page.goto(`/#/reports/${oldId}`);
  await expect(page.getByRole('textbox', { name: 'Historic snapshot value', exact: true })).toHaveValue('Original confirmed value');
  await expect(page.getByRole('textbox', { name: 'Future snapshot value', exact: true })).toHaveCount(0);
  await page.goto(`/#/reports/${newId}`);
  await expect(page.getByRole('textbox', { name: 'Future snapshot value', exact: true })).toBeVisible();
  await expect(page.getByRole('textbox', { name: 'Historic snapshot value', exact: true })).toHaveCount(0);
});
