import { expect, test } from '@playwright/test';

type Provider = 'codex' | 'claude' | 'claude_cli';
type Choice = { model: string; effort: string | null };
type Rules = Partial<Record<'document' | 'classify' | 'extract' | 'translate' | 'language_check' | 'search', Choice | null>>;

const recommended = (doc: string, search: string, effort: string | null = null) => ({
  classify: { model: doc, effort }, extract: { model: doc, effort }, translate: { model: doc, effort },
  language_check: { model: doc, effort }, search: { model: search, effort },
});

test('separate provider model choices persist and removed models are flagged', async ({ page }) => {
  let selected: Provider | null = null;
  let codexListed = true;
  const rules: Record<Provider, Rules> = { codex: {}, claude: {}, claude_cli: {} };
  await page.route(/\/admin\/model-provider(?:\/(?:codex|claude|claude_cli)\/models)?$/, async (route) => {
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
    const provider = /\/(codex|claude_cli|claude)\/models$/.exec(new URL(req.url()).pathname)?.[1] as Provider | undefined;
    if (!provider) {
      if (req.method() === 'PUT') selected = req.postDataJSON().provider as Provider;
      await route.fulfill({ headers, json: {
        enabled: true, dispatch_enabled: true, selected, codex: 'ready', claude: 'verified', claude_cli: 'ready',
      } });
      return;
    }
    if (req.method() === 'PUT') rules[provider] = req.postDataJSON() as Rules;
    const models = provider === 'codex'
      ? [
        ...(codexListed ? [{ id: 'vision', name: 'Vision', image: true, efforts: ['low'] }] : []),
        { id: 'text', name: 'Text', image: false, efforts: ['low'] },
      ]
      : [{ id: 'haiku', name: 'Haiku', image: true, efforts: ['low', 'medium'] }];
    await route.fulfill({ headers, json: {
      models, rules: rules[provider],
      recommended: provider === 'codex' ? recommended('server-doc', 'server-search', 'low') : recommended('haiku', 'haiku'),
    } });
  });

  await page.goto('/#/admin/model-provider');
  await page.getByRole('radio', { name: 'Codex CLI' }).check();
  await page.getByRole('button', { name: 'Save provider' }).click();
  const document = page.getByRole('combobox', { name: 'Read reports model' });
  const search = page.getByRole('combobox', { name: 'AI search model' });
  await expect(document.locator('option[value=""]')).toHaveText('Recommended (server-doc, low)');
  await expect(document.locator('option[value="text"]')).toHaveCount(0);
  await document.selectOption('vision');
  await page.getByRole('combobox', { name: 'Read reports reasoning' }).selectOption('low');
  await search.selectOption('text');
  await page.getByRole('button', { name: 'Save model settings' }).click();
  await expect(page.getByText('Model settings saved.')).toBeVisible();

  await page.getByRole('radio', { name: 'Claude API' }).check();
  await page.getByRole('button', { name: 'Save provider' }).click();
  await expect(document.locator('option[value="haiku"]')).toHaveText('Haiku');
  await expect(document).toHaveValue('');

  await page.getByRole('radio', { name: 'Codex CLI' }).check();
  await page.getByRole('button', { name: 'Save provider' }).click();
  await expect(document).toHaveValue('vision');
  await expect(search).toHaveValue('text');
  await page.reload();
  await expect(document).toHaveValue('vision');

  codexListed = false;
  await page.getByRole('button', { name: 'Refresh status' }).click();
  await expect(page.getByText('This model is no longer available.', { exact: false })).toBeVisible();
  await expect(document).toHaveValue('vision');
});

test('Claude CLI per-task choices: advanced rows, inheritance and reset', async ({ page }) => {
  let selected: Provider | null = null;
  let saved: Rules = {};
  await page.route(/\/admin\/model-provider(?:\/claude_cli\/models)?$/, async (route) => {
    const req = route.request();
    if (!new URL(req.url()).pathname.endsWith('/models')) {
      if (req.method() === 'PUT') selected = req.postDataJSON().provider as Provider;
      await route.fulfill({ json: { enabled: true, dispatch_enabled: true, selected, codex: 'missing', claude: 'needs_key', claude_cli: 'ready' } });
      return;
    }
    if (req.method() === 'PUT') saved = req.postDataJSON() as Rules;
    await route.fulfill({ json: {
      models: [
        { id: 'claude-sonnet-5-5', name: 'Claude Sonnet 5.5', image: true, efforts: ['low', 'high'] },
        { id: 'claude-haiku-5-5', name: 'Claude Haiku 5.5', image: true, efforts: ['low', 'high'] },
      ],
      rules: saved, recommended: recommended('claude-sonnet-5-5', 'claude-haiku-5-5'),
    } });
  });

  await page.goto('/#/admin/model-provider');
  await expect(page.getByRole('radio', { name: 'Codex CLI' })).toBeDisabled();
  await page.getByRole('radio', { name: 'Claude CLI' }).check();
  await page.getByRole('button', { name: 'Save provider' }).click();
  await expect(page.getByRole('combobox', { name: 'Classify report model' })).toHaveCount(0);

  await expect(page.getByRole('combobox', { name: 'Read reports model' }).locator('option'))
    .toHaveText(['Recommended (claude-sonnet-5-5)', 'Claude Sonnet 5.5', 'Claude Haiku 5.5']);
  await page.getByRole('checkbox', { name: 'Advanced: per task' }).check();
  const extract = page.getByRole('combobox', { name: 'Read fields model' });
  await expect(extract.locator('option[value=""]')).toHaveText('Same as Read reports (claude-sonnet-5-5)');
  await expect(extract.locator('option')).toHaveText(
    ['Same as Read reports (claude-sonnet-5-5)', 'Claude Sonnet 5.5 (recommended)', 'Claude Haiku 5.5']);
  await extract.selectOption('claude-haiku-5-5');
  await page.getByRole('combobox', { name: 'Read fields reasoning' }).selectOption('high');
  await page.getByRole('button', { name: 'Save model settings' }).click();
  await expect(page.getByText('Model settings saved.')).toBeVisible();
  expect(saved.extract).toEqual({ model: 'claude-haiku-5-5', effort: 'high' });
  expect(saved.classify).toBeNull();

  await page.reload();
  await expect(page.getByRole('checkbox', { name: 'Advanced: per task' })).toBeChecked();
  await expect(page.getByRole('combobox', { name: 'Read fields model' })).toHaveValue('claude-haiku-5-5');

  await page.getByRole('button', { name: 'Reset to recommended' }).click();
  await expect(page.getByRole('checkbox', { name: 'Advanced: per task' })).not.toBeChecked();
  await page.getByRole('button', { name: 'Save model settings' }).click();
  await expect(page.getByText('Model settings saved.')).toBeVisible();
  expect(Object.values(saved).every((rule) => rule === null)).toBe(true);
});

test('Recent model calls say when the chosen level was not the one sent', async ({ page }) => {
  await page.route(/\/admin\/model-provider$/, (route) => route.fulfill({ json: {
    enabled: true, selected: null, codex: 'missing', claude: 'needs_key', claude_cli: 'missing' } }));
  const call = (model: string, effort: string | null, wanted: string | null) => ({
    provider: 'claude', task: 'extract', requested_model: model, effort, source: 'task', actual_model: model,
    outcome: 'succeeded', wanted_effort: wanted });
  await page.route(/\/admin\/model-provider\/recent-calls$/, (route) => route.fulfill({ json: [{
    job_id: '00000000-0000-0000-0000-000000000001', attachment_id: null, kind: 'extract', status: 'succeeded',
    completed_at: '2026-01-01T10:00:00Z', calls: [
      call('sent-as-chosen', 'high', null), call('lower-sent', 'high', 'xhigh'),
      call('takes-no-level', null, 'high'), call('old-call', null, null)] }] }));
  await page.goto('/#/admin/model-provider');
  const calls = page.getByRole('region', { name: 'Recent model calls' });
  const level = (model: string) => calls.getByRole('row').filter({ hasText: model }).getByRole('cell').nth(4);
  await expect(level('sent-as-chosen')).toHaveText('high');
  await expect(level('lower-sent')).toHaveText('high (xhigh not available)');
  await expect(level('takes-no-level')).toHaveText('not sent');
  await expect(level('old-call')).toHaveText('default');
  await expect(calls.getByText('the model does not offer it')).toBeVisible();
});
