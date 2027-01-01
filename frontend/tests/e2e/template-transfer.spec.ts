import type { Page } from '@playwright/test';
import { test, expect } from './coverage';
import { API_BASE, okJson } from './helpers/api';

async function transferActionOn(page: Page, name: string) {
  const more = page.getByRole('button', { name: 'More template actions' });
  if (await more.isVisible()) {
    await more.click();
    await page.getByRole('menuitem', { name, exact: true }).click();
  } else {
    await page.getByRole('button', { name, exact: true }).click();
  }
}

async function loadFile(page: Page, data: unknown) {
  await page.getByLabel('Template JSON file').setInputFiles({
    name: 'templates.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(data)),
  });
}

test('exports selected templates and explicitly opts in to updating an existing template', async ({ page, request }) => {
  const model = `Template transfer ${Date.now()}`;
  const second = `${model} second`;
  const definition = (name: string, field: string) => ({
    instrument_type: 'flow_cytometer', report_type: 'repair', model: name,
    fields: [{ name: field, type: 'text' }],
  });
  const bundle = (templates: unknown[]) => ({
    format: 'service-ledger-report-templates', version: 1, templates,
  });
  const load = (data: unknown) => loadFile(page, data);
  const transferAction = (name: string) => transferActionOn(page, name);

  await page.goto('/#/admin/templates');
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

const v2 = (parts: Record<string, unknown[]>) => ({
  format: 'service-ledger-report-templates', version: 2,
  instrument_types: [], manufacturers: [], models: [], templates: [], ...parts,
});
const template = (instrument_type: string, model: string | null, field: string) => ({
  instrument_type, report_type: 'repair', model, fields: [{ name: field, type: 'text' }],
});

test('imports a v2 file that adds a new type, maker and model, then the template', async ({ page, request }) => {
  const stamp = Date.now();
  const key = `syn_type_${stamp}`;
  const maker = `Synthetic Maker ${stamp}`;
  const model = `Synthetic Model ${stamp}`;
  await page.goto('/#/admin/templates');
  await transferActionOn(page, 'Import templates');
  await loadFile(page, v2({
    instrument_types: [{ key, display_name: `Synthetic type ${stamp}` }],
    manufacturers: [{ name: maker, aliases: [`SM${stamp}`] }],
    models: [{ name: model, instrument_type: key, manufacturer: maker, service_interval_months: 12 }],
    templates: [template(key, model, 'dep_field')],
  }));
  const dialog = page.getByRole('dialog', { name: 'Import templates' });
  await expect(dialog.getByTestId('dependency-item')).toHaveCount(3);
  await expect(dialog.getByText('New: will be added')).toHaveCount(3);
  await expect(dialog.getByRole('checkbox', { name: /Add:/ })).toBeChecked();
  await dialog.getByRole('button', { name: 'Import selected (1)' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Added' })).toHaveText('Added 1 and updated 0 template(s). Also added 1 instrument type, 1 manufacturer and 1 model.');
  const types = await okJson<{ key: string; display_name: string }[]>(await request.get(API_BASE + '/instrument-types'), 'List types');
  expect(types.find((t) => t.key === key)?.display_name).toBe(`Synthetic type ${stamp}`);
  const makers = await okJson<{ name: string; aliases: string[] }[]>(await request.get(API_BASE + '/manufacturers'), 'List makers');
  expect(makers.find((m) => m.name === maker)?.aliases).toEqual([`SM${stamp}`]);
  const models = await okJson<{ name: string; manufacturer: string; instrument_type: string; service_interval_months: number }[]>(
    await request.get(API_BASE + '/instrument-models'), 'List models');
  expect(models.find((m) => m.name === model)).toMatchObject({ manufacturer: maker, instrument_type: key, service_interval_months: 12 });
});

test('different maker shows reuse/replace, default reuse; blocked item disables its template', async ({ page, request }) => {
  const stamp = Date.now();
  const maker = `Existing Maker ${stamp}`;
  const clash = `Clash Model ${stamp}`;
  const newKey = `syn_other_${stamp}`;
  await okJson(await request.post(API_BASE + '/manufacturers', { data: { name: maker, aliases: [] } }), 'Create maker');
  await okJson(await request.post(API_BASE + '/instrument-models', {
    data: { name: clash, instrument_type: 'flow_cytometer' },
  }), 'Create model');
  const file = v2({
    instrument_types: [{ key: newKey, display_name: `Other type ${stamp}` }],
    manufacturers: [{ name: maker, aliases: [`EM${stamp}`] }],
    models: [
      { name: clash, instrument_type: newKey, manufacturer: null, service_interval_months: null },
      { name: `Fine Model ${stamp}`, instrument_type: 'flow_cytometer', manufacturer: maker, service_interval_months: null },
    ],
    templates: [template(newKey, clash, 'blocked_field'), template('flow_cytometer', `Fine Model ${stamp}`, 'fine_field')],
  });
  await page.goto('/#/admin/templates');
  await transferActionOn(page, 'Import templates');
  await loadFile(page, file);
  const dialog = page.getByRole('dialog', { name: 'Import templates' });
  const makerItem = dialog.getByTestId('dependency-item').filter({ hasText: `Manufacturer ${maker}` });
  await expect(makerItem.getByText('Differs from the existing one')).toBeVisible();
  await expect(makerItem.getByRole('radio', { name: 'Keep the existing one' })).toBeChecked();
  const blockedRow = dialog.getByRole('checkbox', { name: new RegExp(`Add: .*${clash}`) });
  await expect(blockedRow).toBeDisabled();
  await expect(dialog.getByText('Cannot be imported: needs', { exact: false })).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'Import selected (1)' })).toBeEnabled();

  await makerItem.getByRole('radio', { name: /Replace with the file/ }).check();
  await dialog.getByRole('button', { name: 'Import selected (1)' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Added' })).toHaveText('Added 1 and updated 0 template(s). Also added 1 model; replaced 1 item.');
  const makers = await okJson<{ name: string; aliases: string[] }[]>(await request.get(API_BASE + '/manufacturers'), 'List makers');
  expect(makers.find((m) => m.name === maker)?.aliases).toEqual([`EM${stamp}`]);
  const types = await okJson<{ key: string }[]>(await request.get(API_BASE + '/instrument-types'), 'List types');
  expect(types.some((t) => t.key === newKey)).toBe(false);
});

test('replacing a model with another maker says what happens to its instruments', async ({ page, request }) => {
  const stamp = Date.now();
  const name = `Moved Model ${stamp}`;
  const before = `Old Maker ${stamp}`;
  const after = `New Maker ${stamp}`;
  await okJson(await request.post(API_BASE + '/manufacturers', { data: { name: before, aliases: [] } }), 'Create maker');
  await okJson(await request.post(API_BASE + '/instrument-models', {
    data: { name, instrument_type: 'flow_cytometer', manufacturer: before },
  }), 'Create model');
  await page.goto('/#/admin/templates');
  await transferActionOn(page, 'Import templates');
  await loadFile(page, v2({
    manufacturers: [{ name: after, aliases: [] }],
    models: [{ name, instrument_type: 'flow_cytometer', manufacturer: after, service_interval_months: null }],
    templates: [template('flow_cytometer', name, 'moved_field')],
  }));
  const dialog = page.getByRole('dialog', { name: 'Import templates' });
  await expect(dialog.getByRole('radio', { name: /instruments of this model take the new manufacturer/ })).not.toBeChecked();
});
