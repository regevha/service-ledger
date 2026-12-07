import { test, expect } from './coverage';
import { API_BASE, okJson } from './helpers/api';

test('exports selected templates and explicitly opts in to updating an existing template', async ({ page, request }) => {
  async function transferAction(name: string) {
    const more = page.getByRole('button', { name: 'More template actions' });
    if (await more.isVisible()) {
      await more.click();
      await page.getByRole('menuitem', { name, exact: true }).click();
    } else {
      await page.getByRole('button', { name, exact: true }).click();
    }
  }
  const model = `Template transfer ${Date.now()}`;
  const second = `${model} second`;
  const definition = (name: string, field: string) => ({
    instrument_type: 'flow_cytometer', report_type: 'repair', model: name,
    fields: [{ name: field, type: 'text' }],
  });
  const bundle = (templates: unknown[]) => ({
    format: 'service-ledger-report-templates', version: 1, templates,
  });
  const load = async (data: unknown) => {
    await page.getByLabel('Template JSON file').setInputFiles({
      name: 'templates.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(data)),
    });
  };

  await page.goto('/#/templates');
  await expect(page.getByText('Report templates', { exact: true })).toBeVisible();
  await transferAction('Import templates');
  await load(bundle([definition(model, 'old_field')]));
  await expect(page.getByRole('checkbox', { name: /Add:/ })).toBeChecked();
  await page.getByRole('button', { name: 'Import selected (1)' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Added' })).toHaveText('Added 1 and updated 0 template(s).');
  const instruments = await okJson<{ id: string; instrument_type: string }[]>(
    await request.get(API_BASE + '/instruments'), 'List instruments',
  );
  const instrument = instruments.find((r) => r.instrument_type === 'flow_cytometer');
  if (!instrument) throw new Error('Missing synthetic flow cytometer');
  const templates = await okJson<{ id: string; model: string | null }[]>(
    await request.get(API_BASE + '/report-templates/all'), 'List imported templates',
  );
  const imported = templates.find((r) => r.model === model);
  if (!imported) throw new Error('Missing imported template');

  const createReport = async () => {
    const { id } = await okJson<{ id: string }>(
      await request.post(API_BASE + '/reports', { data: {} }), 'Create report',
    );
    const applied = await request.patch(API_BASE + '/reports/' + id + '/template', {
      data: { instrument_id: instrument.id, template_id: imported.id },
    });
    expect(applied.ok()).toBeTruthy();
    return id;
  };
  const oldId = await createReport();
  const saved = await request.patch(API_BASE + '/reports/' + oldId + '/fields', {
    data: { extracted_fields: { old_field: 'Original value' } },
  });
  expect(saved.ok()).toBeTruthy();

  await transferAction('Export templates');
  const existingRow = page.getByTestId('template-row').filter({ hasText: model });
  await expect(existingRow).toBeVisible();
  await existingRow.getByRole('checkbox', { name: new RegExp(model) }).check();
  const downloading = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export selected (1)' }).click();
  const file = await downloading;
  const stream = await file.createReadStream();
  expect(stream).not.toBeNull();
  if (!stream) throw new Error('Export did not produce a download stream');
  const chunks: Buffer[] = [];
  for await (const chunk of stream) chunks.push(chunk);
  const decoded = JSON.parse(Buffer.concat(chunks).toString('utf8'));
  expect(decoded.templates).toHaveLength(1);
  expect(decoded.templates[0]).not.toHaveProperty('id');
  expect(decoded.templates[0].fields[0].name).toBe('old_field');

  await transferAction('Import templates');
  await load(bundle([definition(model, 'new_field'), definition(second, 'fresh_field')]));
  await expect(page.getByRole('dialog', { name: 'Import templates' })).toBeVisible();
  await expect(page.getByRole('dialog').getByText('Existing reports keep their original fields.', { exact: false })).toBeVisible();
  const update = page.getByRole('checkbox', { name: /Update:/ });
  await expect(update).not.toBeChecked();
  await expect(page.getByRole('button', { name: 'Import selected (1)' })).toBeEnabled();
  await update.check();
  await page.getByRole('button', { name: 'Import selected (2)' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Added' })).toHaveText('Added 1 and updated 1 template(s).');
  await expect(page.getByTestId('template-row').filter({ hasText: model })).toHaveCount(2);
  await page.getByTestId('template-row').filter({ hasText: model }).first().getByRole('button', { name: 'Edit' }).click();
  await expect(page.getByLabel('Field name')).toHaveValue('new_field');

  const newId = await createReport();
  await page.goto('/#/reports/' + oldId);
  await expect(page.getByRole('textbox', { name: 'Old field', exact: true })).toHaveValue('Original value');
  await expect(page.getByRole('textbox', { name: 'New field', exact: true })).toHaveCount(0);

  await page.goto('/#/reports/' + newId);
  await expect(page.getByRole('textbox', { name: 'New field', exact: true })).toBeVisible();
  await expect(page.getByRole('textbox', { name: 'Old field', exact: true })).toHaveCount(0);
});
