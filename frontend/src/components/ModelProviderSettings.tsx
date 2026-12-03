import { useEffect, useState } from 'react';
import { apiFetch } from '../api/http';

type Provider = 'codex' | 'claude';
type Status = {
  enabled: boolean;
  selected: Provider | null;
  codex: 'missing' | 'sign_in_needed' | 'ready' | 'unavailable';
  claude: 'needs_key' | 'verified' | 'unavailable';
  claude_cli: boolean;
};

const PATH = '/admin/model-provider';
const CHANGED = 'serviceledger:model-provider-changed';
const codexStatus = {
  missing: 'Not detected by this server',
  sign_in_needed: 'Installed; sign in using Codex CLI',
  unavailable: 'Installed; could not check sign-in',
  ready: 'Signed in',
};

function needsChoice(status: Status) {
  return status.enabled && (
    status.selected === null ||
    (status.selected === 'codex' && status.codex !== 'ready') ||
    (status.selected === 'claude' && status.claude !== 'verified')
  );
}

export function ModelProviderPrompt({ onOpen }: { onOpen: () => void }) {
  const [status, setStatus] = useState<Status | null>(null);
  useEffect(() => {
    let active = true;
    const refresh = () => { void apiFetch<Status>(PATH).then((next) => {
      if (active) setStatus(next);
    }).catch(() => undefined); };
    refresh();
    window.addEventListener('focus', refresh);
    window.addEventListener(CHANGED, refresh);
    return () => {
      active = false;
      window.removeEventListener('focus', refresh);
      window.removeEventListener(CHANGED, refresh);
    };
  }, []);
  if (!status || !needsChoice(status)) return null;
  return (
    <aside className="banner banner-warn provider-prompt" aria-label="Model setup">
      {status.selected ? 'The selected model provider is unavailable.' : 'Choose a model provider before reading reports.'}{' '}
      <button className="btn" type="button" onClick={onOpen}>Set up model provider</button>
    </aside>
  );
}

export function ModelProviderSettings() {
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function refresh() {
    setBusy(true);
    setError('');
    try { setStatus(await apiFetch<Status>(PATH)); }
    catch { setError('Could not check provider status. Try again.'); }
    finally { setBusy(false); }
  }
  useEffect(() => { void refresh(); }, []);

  const [refreshVersion, setRefreshVersion] = useState(0);
  const [choice, setChoice] = useState<Provider | null>(null);

  async function choose(provider: Provider) {
    setBusy(true);
    setError('');
    try {
      setStatus(await apiFetch<Status>(PATH, { method: 'PUT', body: JSON.stringify({ provider }) }));
      window.dispatchEvent(new Event(CHANGED));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save this provider.');
    } finally { setBusy(false); }
  }

  const options = status?.enabled ? [
    { id: 'codex' as const, name: 'Codex CLI', available: status.codex === 'ready',
      label: codexStatus[status.codex], detail: 'Sends rendered document pages to OpenAI.' },
    { id: 'claude' as const, name: 'Claude API', available: status.claude === 'verified',
      label: status.claude === 'verified' ? 'Connection verified' : status.claude === 'unavailable' ? 'Connection failed' : 'No API key configured',
      detail: 'Sends documents to Anthropic. The key stays in the server settings.' },
    { id: null, name: 'Claude CLI', available: false,
      label: status.claude_cli ? 'Installed, not connected' : 'Not detected',
      detail: 'Detected only; not connected for report reading.' },
  ] : [];

  return (
    <section className="admin-card provider-settings">
      <div className="provider-heading">
        <div>
          <h1 className="admin-title">Model provider</h1>
          <p className="admin-lead">Choose where ServiceLedger sends reports for reading. It never switches providers automatically.</p>
        </div>
        {status?.enabled !== false && <button type="button" className="btn" disabled={busy} onClick={() => { void refresh(); setRefreshVersion((n) => n + 1); }}>{busy ? 'Checking…' : 'Refresh status'}</button>}
      </div>
      {error && <p className="banner banner-warn" role="alert">{error}</p>}
      {!status && !error && <p role="status">Checking provider status…</p>}
      {status?.enabled === false && <p>Provider selection is only available in the local demo.</p>}
      {status?.enabled && <div className="provider-list" role="radiogroup" aria-label="Report-reading provider" aria-busy={busy}>
        {options.map(({ id, name, available, label, detail }) => {
          const selected = id !== null && status.selected === id;
          return <article className="provider-row" key={name}>
            <div>
              <div className="provider-row-heading">
                <h2>{name}</h2>
                <span className={available ? 'status-pill status-finalized' : 'status-pill status-draft'}>{label}</span>
                {selected && <span className="status-pill status-finalized">Selected</span>}
              </div>
              <p>{detail}</p>
            </div>
            {id && <input type="radio" name="report-reading-provider" aria-label={name}
              checked={(choice ?? status.selected) === id} disabled={busy || !available}
              onChange={() => setChoice(id)} />}
          </article>;
        })}
      </div>}
      {status?.enabled && <div className="provider-save">
        <button type="button" className="btn primary"
          disabled={busy || !choice || choice === status.selected || !options.some((option) => option.id === choice && option.available)}
          onClick={() => { if (choice) void choose(choice); }}>Save provider</button>
      </div>}
      {status?.enabled && status.selected && <TaskModelSettings key={status.selected} provider={status.selected} refreshVersion={refreshVersion} />}
    </section>
  );
}

type Task = 'document' | 'search';
type Rule = { model: string; effort: string | null };
type Rules = Record<Task, Rule | null>;
type ModelOption = { id: string; name: string; image: boolean; efforts: string[] };
type Catalog = { models: ModelOption[] | null; rules: Rules; defaults: Record<Task, string> };

function TaskModelSettings({ provider, refreshVersion }: { provider: Provider; refreshVersion: number }) {
  const path = PATH + '/' + provider + '/models';
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [rules, setRules] = useState<Rules | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    let active = true;
    setBusy(true);
    setError('');
    setSaved(false);
    void apiFetch<Catalog>(path).then((result) => {
      if (active) {
        setCatalog(result);
        setRules(result.rules);
      }
    }).catch(() => { if (active) setError('Could not load the model list. Refresh to try again.'); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [path, refreshVersion]);

  async function save() {
    if (!rules) return;
    setBusy(true);
    setError('');
    setSaved(false);
    try {
      const result = await apiFetch<Catalog>(path, { method: 'PUT', body: JSON.stringify(rules) });
      setCatalog(result);
      setRules(result.rules);
      setSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save models.');
    } finally {
      setBusy(false);
    }
  }

  return <section className="provider-task-settings" aria-label="Models by task" aria-busy={busy}>
    <h2>Models by task</h2>
    <p>Choose separate models for reading reports and AI search. Speed stays Standard.</p>
    {error && <p role="alert">{error}</p>}
    {busy && !catalog && <p role="status">Loading models…</p>}
    {catalog?.models === null && <p role="status">The provider’s model list is unavailable. Saved choices are unchanged.</p>}
    {catalog && rules && (['document', 'search'] as const).map((task) => {
      const models = (catalog.models ?? []).filter((model) => task === 'search' || model.image);
      const rule = rules[task];
      const selected = models.find((model) => model.id === rule?.model);
      const unavailable = !!rule && catalog.models !== null && (!selected || (rule.effort !== null && !selected.efforts.includes(rule.effort)));
      const label = task === 'document' ? 'Read reports' : 'AI search';
      return <fieldset key={task} disabled={busy || catalog.models === null}>
        <legend>{label}</legend>
        <label>
          Model
          <select aria-label={label + ' model'} value={rule?.model ?? ''} onChange={(event) => {
            const model = event.target.value;
            setSaved(false);
            setRules({ ...rules, [task]: model ? { model, effort: null } : null });
          }}>
            <option value="">Use server default ({catalog.defaults[task]})</option>
            {rule && !selected && <option value={rule.model} disabled>{rule.model} (not listed)</option>}
            {models.map((model) => <option key={model.id} value={model.id}>{model.name}</option>)}
          </select>
        </label>
        {selected && selected.efforts.length > 0 && <label>
          Reasoning
          <select aria-label={label + ' reasoning'} value={rule?.effort ?? ''} onChange={(event) => {
            setSaved(false);
            setRules({ ...rules, [task]: { model: selected.id, effort: event.target.value || null } });
          }}>
            <option value="">Model default</option>
            {rule?.effort && !selected.efforts.includes(rule.effort) && <option disabled value={rule.effort}>{rule.effort} (not supported)</option>}
            {selected.efforts.map((effort) => <option key={effort} value={effort}>{effort}</option>)}
          </select>
        </label>}
        {unavailable && <p role="alert">This saved choice is not in the current catalog. Choose a replacement or use the server default.</p>}
      </fieldset>;
    })}
    {catalog && rules && <button className="btn primary" type="button"
      disabled={busy || catalog.models === null || JSON.stringify(rules) === JSON.stringify(catalog.rules)}
      onClick={() => void save()}>Save model settings</button>}
    {saved && <p role="status">Model settings saved.</p>}
  </section>;
}
