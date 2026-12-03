import { expect, test } from '@playwright/test';

type Provider = 'codex' | 'claude';
type Choice = { model: string; effort: string | null };
type Rules = { document: Choice | null; search: Choice | null };

test('separate provider model choices persist and removed models are flagged', async ({ page }) => {
  let selected: Provider | null = null;
  let codexListed = true;
  const rules: Record<Provider, Rules> = {
    codex: { document: null, search: null },
    claude: { document: null, search: null },
  };
  await page.route(/\/admin\/model-provider(?:\/(?:codex|claude)\/models)?$/, async (route) => {
    const req = route.request();
    const headers = {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Headers': 'content-type',
      'Access-Control-Allow-Methods': 'GET,PUT,OPTIONS',
    };
    if (req.method() === 'OPTIONS') {
      await route.fulfill({ status: 204, headers });
      return;
    }
    const provider = /\/(codex|claude)\/models$/.exec(new URL(req.url()).pathname)?.[1] as Provider | undefined;
    if (!provider) {
      if (req.method() === 'PUT') selected = req.postDataJSON().provider as Provider;
      await route.fulfill({ headers, json: {
        enabled: true, selected, codex: 'ready', claude: 'verified', claude_cli: false,
      } });
      return;
    }
    if (req.method() === 'PUT') rules[provider] = req.postDataJSON() as Rules;
    const models = provider === 'codex'
      ? [
        ...(codexListed ? [{ id: 'vision', name: 'Vision', image: true, efforts: ['low'] }] : []),
        { id: 'text', name: 'Text', image: false, efforts: ['low'] },
      ]
      : [{ id: 'haiku', name: 'Haiku', image: true, efforts: ['medium'] }];
    await route.fulfill({ headers, json: { models, rules: rules[provider], defaults: {
      document: 'server-doc', search: 'server-search',
    } } });
  });

  await page.goto('/#/admin/model-provider');
  await page.getByRole('radio', { name: 'Codex CLI' }).check();
  await page.getByRole('button', { name: 'Save provider' }).click();
  const document = page.getByRole('combobox', { name: 'Read reports model' });
  const search = page.getByRole('combobox', { name: 'AI search model' });
  await expect(document.locator('option[value="text"]')).toHaveCount(0);
  await document.selectOption('vision');
  await page.getByRole('combobox', { name: 'Read reports reasoning' }).selectOption('low');
  await search.selectOption('text');
  await page.getByRole('button', { name: 'Save model settings' }).click();
  await expect(page.getByText('Model settings saved.')).toBeVisible();

  await page.getByRole('radio', { name: 'Claude API' }).check();
  await page.getByRole('button', { name: 'Save provider' }).click();
  await expect(document.locator('option[value="haiku"]')).toHaveCount(1);
  await expect(document).toHaveValue('');

  await page.getByRole('radio', { name: 'Codex CLI' }).check();
  await page.getByRole('button', { name: 'Save provider' }).click();
  await expect(document).toHaveValue('vision');
  await expect(search).toHaveValue('text');
  await page.reload();
  await expect(document).toHaveValue('vision');

  codexListed = false;
  await page.getByRole('button', { name: 'Refresh status' }).click();
  await expect(page.getByText('This saved choice is not in the current catalog.', { exact: false })).toBeVisible();
  await expect(document).toHaveValue('vision');
});
