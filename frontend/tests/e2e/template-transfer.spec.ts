import { test, expect } from './coverage';

test('exports selected templates and explicitly opts in to updating an existing template', async ({ page }) => {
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
  const update = page.getByRole('checkbox', { name: /Update:/ });
  await expect(update).not.toBeChecked();
  await expect(page.getByRole('button', { name: 'Import selected (1)' })).toBeEnabled();
  await update.check();
  await page.getByRole('button', { name: 'Import selected (2)' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Added' })).toHaveText('Added 1 and updated 1 template(s).');
  await expect(page.getByTestId('template-row').filter({ hasText: model })).toHaveCount(2);
  await page.getByTestId('template-row').filter({ hasText: model }).first().getByRole('button', { name: 'Edit' }).click();
  await expect(page.getByLabel('Field name')).toHaveValue('new_field');
});
