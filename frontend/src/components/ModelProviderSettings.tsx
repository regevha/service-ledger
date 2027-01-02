import { useEffect, useState } from 'react';
import { apiFetch } from '../api/http';
import { formatDateTime } from '../dates';
import {
  type CallStats, formatCount, formatDuration, newestCallsFirst, nextOrder, type SortOrder, sortByTokens, type TokenColumn,
} from '../modelCallStats';

type Provider = 'codex' | 'claude' | 'claude_cli';
type CliStatus = 'missing' | 'sign_in_needed' | 'not_subscription' | 'ready' | 'unavailable';
type Status = {
  enabled: boolean;
  dispatch_enabled: boolean;
  selected: Provider | null;
  codex: CliStatus;
  claude: 'needs_key' | 'configured' | 'verified' | 'unavailable';
  claude_cli: CliStatus;
};

const PATH = '/admin/model-provider';
const CHANGED = 'serviceledger:model-provider-changed';

function cliLabel(status: CliStatus) {
  return {
    missing: 'Not installed',
    sign_in_needed: 'Not signed in',
    not_subscription: 'Needs a claude.ai sign-in',
    unavailable: 'Sign-in unknown',
    ready: 'Signed in',
  }[status];
}

function available(status: Status, provider: Provider) {
  if (provider === 'claude') return status.claude === 'verified' || status.claude === 'configured';
  return status[provider] === 'ready';
}

/** Admin's home page (SL-248) flags the Model provider card when this is true, like the banner does. */
export function modelProviderNeedsChoice(status: Status) {
  return needsChoice(status);
}

function needsChoice(status: Status) {
  return status.enabled && status.dispatch_enabled && (status.selected === null || !available(status, status.selected));
}

export function useModelProviderStatus() {
  const [status, setStatus] = useState<Status | null>(null);
  useEffect(() => {
    let active = true;
    const refresh = () => { void apiFetch<Status>(PATH).then((next) => {
      if (active) setStatus(next);
    }).catch(() => { if (active) setStatus(null); }); };
    refresh();
    window.addEventListener('focus', refresh);
    window.addEventListener(CHANGED, refresh);
    return () => {
      active = false;
      window.removeEventListener('focus', refresh);
      window.removeEventListener(CHANGED, refresh);
    };
  }, []);
  return status;
}

export function ModelProviderPrompt({ status, onOpen }: { status: Status | null; onOpen: () => void }) {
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
    { id: 'codex' as const, name: 'Codex CLI', label: cliLabel(status.codex),
      detail: 'OpenAI, with your Codex sign-in.' },
    { id: 'claude' as const, name: 'Claude API',
      label: status.claude === 'verified' ? 'Connected' : status.claude === 'configured' ? 'Configured, not verified' : status.claude === 'unavailable' ? 'Connection failed' : 'No API key',
      detail: 'Anthropic, with the server’s API key.' },
    { id: 'claude_cli' as const, name: 'Claude CLI', label: cliLabel(status.claude_cli),
      detail: 'Anthropic, with your Claude sign-in.' },
  ].map((option) => ({ ...option, available: available(status, option.id) })) : [];

  return (
    <section className="admin-card provider-settings">
      <div className="provider-heading">
        <div>
          <h1 className="admin-title">Model provider</h1>
          <p className="admin-lead">Where reports are sent for reading.</p>
        </div>
        {status?.enabled !== false && <button type="button" className="btn" disabled={busy} onClick={() => { void refresh(); setRefreshVersion((n) => n + 1); }}>{busy ? 'Checking…' : 'Refresh status'}</button>}
      </div>
      {error && <p className="banner banner-warn" role="alert">{error}</p>}
      {!status && !error && <p role="status">Checking provider status…</p>}
      {status?.enabled === false && <p>Provider selection is only available in the local demo.</p>}
      {status?.enabled && !status.dispatch_enabled && <p role="status">Preview mode: live model calls are off.</p>}
      {status?.enabled && <div className="provider-list" role="radiogroup" aria-label="Report-reading provider" aria-busy={busy}>
        {options.map(({ id, name, available: ready, label, detail }) => {
          const selected = status.selected === id;
          return <article className="provider-row" key={name}>
            <div>
              <div className="provider-row-heading">
                <h2>{name}</h2>
                <span className={ready ? 'status-pill status-finalized' : 'status-pill status-draft'}>{label}</span>
                {selected && <span className="status-pill status-finalized">Selected</span>}
              </div>
              <p>{detail}</p>
            </div>
            <input type="radio" name="report-reading-provider" aria-label={name}
              checked={(choice ?? status.selected) === id} disabled={busy || !ready}
              onChange={() => setChoice(id)} />
          </article>;
        })}
      </div>}
      {status?.enabled && <div className="provider-save">
        <button type="button" className="btn primary"
          disabled={busy || !choice || choice === status.selected || !options.some((option) => option.id === choice && option.available)}
          onClick={() => { if (choice) void choose(choice); }}>Save provider</button>
      </div>}
      {status?.enabled && status.selected && <TaskModelSettings key={status.selected} provider={status.selected} refreshVersion={refreshVersion} />}
      {status?.enabled && <DailyJobLimit refreshVersion={refreshVersion} />}
      {status?.enabled && <RecentModelCalls refreshVersion={refreshVersion} />}
    </section>
  );
}

type ModelCall = {
  provider: Provider; task: string; requested_model: string; effort: string | null;
  source: string; actual_model: string | null;
  outcome?: string; retries?: number | null; request_id?: string | null; completed_at?: string | null;
  wanted_effort?: string | null;
} & CallStats;
type RecentJob = {
  job_id: string; attachment_id: string | null; kind: string; status: string; completed_at: string | null; calls: ModelCall[];
};
type JobLimit = { daily_job_cap: number; server_default: number; saved: boolean; used_last_24h: number };

// The local daily job limit may only lower the server's cap.
function DailyJobLimit({ refreshVersion }: { refreshVersion: number }) {
  const [limit, setLimit] = useState<JobLimit | null>(null);
  const [draft, setDraft] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  function show(next: JobLimit) {
    setLimit(next);
    setDraft(String(next.daily_job_cap));
  }
  useEffect(() => {
    let active = true;
    void apiFetch<JobLimit>(PATH + '/job-limit')
      .then((next) => { if (active) { show(next); setError(''); } })
      .catch(() => { if (active) setError('Could not load the daily limit.'); });
    return () => { active = false; };
  }, [refreshVersion]);
  async function save(cap: number | null) {
    setBusy(true);
    setError('');
    try { show(await apiFetch<JobLimit>(PATH + '/job-limit', { method: 'PUT', body: JSON.stringify({ daily_job_cap: cap }) })); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not save the daily limit.'); }
    finally { setBusy(false); }
  }
  const value = Number(draft);
  const valid = draft.trim() !== '' && Number.isInteger(value) && value >= 1 && value <= (limit?.server_default ?? 60);
  return <section className="provider-task-settings" aria-label="Daily job limit">
    <h2>Daily job limit</h2>
    {error && <p role="alert">{error}</p>}
    {limit && <>
      <p>{limit.used_last_24h} of {limit.daily_job_cap} jobs used in the last 24 hours.</p>
      <div className="provider-limit">
        <label>
          Jobs per 24 hours (cannot exceed server limit)
          <input type="number" min={1} max={limit.server_default} step={1} value={draft} disabled={busy}
            onChange={(event) => setDraft(event.target.value)} />
        </label>
        <button type="button" className="btn primary" disabled={busy || !valid || value === limit.daily_job_cap}
          onClick={() => void save(value)}>Save limit</button>
        {limit.saved && <button type="button" className="btn" disabled={busy}
          onClick={() => void save(null)}>Reset to {limit.server_default}</button>}
      </div>
    </>}
  </section>;
}

const TOKEN_COLUMNS: [TokenColumn, string][] = [
  ['input_tokens', 'Input'], ['cached_input_tokens', 'Cached'], ['output_tokens', 'Output'],
];

export const PROVIDER_NAME: Record<Provider, string> = { codex: 'Codex CLI', claude: 'Claude API', claude_cli: 'Claude CLI' };
const TASK_NAME: Record<string, string> = {
  classify: 'Classify report', extract: 'Read fields', translate: 'Translate',
  language_check: 'Check language', search: 'AI search',
};

// Each recent report-reading and AI search call as recorded when it ran: the model the provider's reply
// named, else the requested one marked * so it never looks confirmed, its structured token usage
// (Input includes Cached), the time the app measured around it, and how it ended.
function RecentModelCalls({ refreshVersion }: { refreshVersion: number }) {
  const [jobs, setJobs] = useState<RecentJob[] | null>(null);
  const [error, setError] = useState('');
  const [order, setOrder] = useState<SortOrder>(null);
  useEffect(() => {
    let active = true;
    void apiFetch<RecentJob[]>(PATH + '/recent-calls')
      .then((result) => { if (active) { setJobs(result); setError(''); } })
      .catch(() => { if (active) setError('Could not load recent model calls.'); });
    return () => { active = false; };
  }, [refreshVersion]);
  const rows = sortByTokens(newestCallsFirst((jobs ?? []).flatMap((job) =>
    job.calls.map((call, index) => ({ job, call, index })))), order);
  return <section className="provider-task-settings" aria-label="Recent model calls">
    <h2>Recent model calls</h2>
    {error && <p role="alert">{error}</p>}
    {jobs && rows.length === 0 && <p>No model calls yet.</p>}
    {rows.length > 0 && <table className="provider-calls">
      <thead><tr>
        <th>When</th><th>Task</th><th>Provider</th><th>Model</th><th>Level</th>
        {TOKEN_COLUMNS.map(([column, label]) => {
          const sorted = order?.column === column ? (order.descending ? 'descending' : 'ascending') : 'none';
          return <th key={column} className="num" aria-sort={sorted}>
            <button type="button" onClick={() => setOrder(nextOrder(order, column))}>
              {label}{sorted === 'descending' ? ' ↓' : sorted === 'ascending' ? ' ↑' : ''}
            </button>
          </th>;
        })}
        <th className="num">Time</th><th>Outcome</th>
      </tr></thead>
      <tbody>{rows.map(({ job, call, index }) => {
        // The old AI search log is one timestamp per call; legacy report jobs are not.
        const when = call.completed_at ?? (job.kind === 'search' ? job.completed_at : null);
        const failed = call.outcome === 'failed';
        const fallback = call.outcome === 'fallback';
        const debug = [(failed || fallback) && call.task === 'search' && 'The rules answered this search',
          call.request_id && `Request ${call.request_id}`,
          call.retries != null && `${call.retries} ${call.retries === 1 ? 'retry' : 'retries'}`].filter(Boolean).join(' · ');
        return <tr key={`${job.job_id}-${index}`}>
          <td>{when ? <time dateTime={when}>{formatDateTime(when, { seconds: true })}</time> : '—'}</td>
          <td>{TASK_NAME[call.task] ?? call.task}</td>
          <td>{PROVIDER_NAME[call.provider] ?? call.provider}</td>
          <td>{call.actual_model ?? <>{call.requested_model}<span className="muted">*</span></>}</td>
          <td>{call.effort ?? <span className="muted">{call.wanted_effort ? 'not sent' : 'default'}</span>}
            {call.effort && call.wanted_effort && <span className="muted"> ({call.wanted_effort} not available)</span>}</td>
          {TOKEN_COLUMNS.map(([column]) => <td key={column} className="num">{formatCount(call[column])}</td>)}
          <td className="num">{formatDuration(call.duration_ms)}</td>
          <td className={failed ? 'failed' : undefined} title={debug || undefined}>{failed ? 'Failed' : fallback ? 'Fallback' : 'Succeeded'}</td>
        </tr>;
      })}</tbody>
    </table>}
    {rows.some(({ call }) => call.actual_model === null) && <p className="muted">* The model we asked for. The provider did not report which one ran.</p>}
    {rows.some(({ call }) => call.wanted_effort) && <p className="muted">Where a level was not sent as chosen, the model does not offer it; the level shown was sent instead.</p>}
  </section>;
}

type Task = 'classify' | 'extract' | 'translate' | 'language_check' | 'search';
type RuleKey = 'document' | Task;
type Rule = { model: string; effort: string | null };
type Rules = Record<RuleKey, Rule | null>;
type ModelOption = { id: string; name: string; image: boolean; efforts: string[] };
type Recommendation = { model: string; effort: string | null };
type Catalog = { models: ModelOption[] | null; rules: Partial<Rules>; recommended: Record<Task, Recommendation> };

const RULE_KEYS: RuleKey[] = ['document', 'classify', 'extract', 'translate', 'language_check', 'search'];
const DOCUMENT_TASKS: [Task, string][] = [
  ['classify', 'Classify report'],
  ['extract', 'Read fields'],
  ['translate', 'Translate'],
  ['language_check', 'Check language'],
];
const EMPTY: Rules = { document: null, classify: null, extract: null, translate: null, language_check: null, search: null };

function complete(rules: Partial<Rules>): Rules {
  return { ...EMPTY, ...rules };
}

function hasTaskRules(rules: Rules) {
  return DOCUMENT_TASKS.some(([task]) => rules[task] !== null);
}

// A bare tier name ("sonnet") means the provider's newest model of that tier.
function isTier(model: string) {
  return /^[a-z]+$/.test(model);
}

function describe(recommendation: Recommendation) {
  const model = isTier(recommendation.model) ? `latest ${recommendation.model}` : recommendation.model;
  return recommendation.effort ? `${model}, ${recommendation.effort}` : model;
}

function isRecommended(modelId: string, recommendation: Recommendation) {
  return modelId === recommendation.model
    || (isTier(recommendation.model) && modelId.split(/[^a-z0-9]+/).includes(recommendation.model));
}

function TaskModelSettings({ provider, refreshVersion }: { provider: Provider; refreshVersion: number }) {
  const path = PATH + '/' + provider + '/models';
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [rules, setRules] = useState<Rules | null>(null);
  const [advanced, setAdvanced] = useState(false);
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
        const loaded = complete(result.rules);
        setCatalog(result);
        setRules(loaded);
        setAdvanced(hasTaskRules(loaded));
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
      setRules(complete(result.rules));
      setSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save models.');
    } finally {
      setBusy(false);
    }
  }

  function update(next: Rules) {
    setSaved(false);
    setRules(next);
  }

  function toggleAdvanced(on: boolean) {
    setAdvanced(on);
    // Turning per-task choice off drops the per-task rows, so what is saved is what is shown.
    if (!on && rules && hasTaskRules(rules)) {
      update({ ...rules, ...Object.fromEntries(DOCUMENT_TASKS.map(([task]) => [task, null])) });
    }
  }

  const unchanged = !!catalog && !!rules && JSON.stringify(rules) === JSON.stringify(complete(catalog.rules));
  // Every chosen model needs a level, unless it offers none, so no call runs at an unnamed default.
  const levelMissing = !!catalog?.models && !!rules && RULE_KEYS.some((key) => {
    const rule = rules[key];
    return !!rule && rule.effort === null && !!catalog.models?.find((model) => model.id === rule.model)?.efforts.length;
  });
  const allRecommended = !!rules && RULE_KEYS.every((key) => rules[key] === null);

  // One "recommended" per list: the two main rows say it in their first choice, the per-task
  // rows (first choice "Same as Read reports") on the model.
  function row(key: RuleKey, label: string, fallback: string, recommendation: Recommendation, indent = false) {
    if (!catalog || !rules) return null;
    const models = (catalog.models ?? []).filter((model) => key === 'search' || model.image);
    const rule = rules[key];
    const selected = models.find((model) => model.id === rule?.model);
    const unavailable = !!rule && catalog.models !== null && (!selected || (rule.effort !== null && !selected.efforts.includes(rule.effort)));
    return <fieldset key={key} className={indent ? 'provider-task-row provider-task-row-indented' : 'provider-task-row'}
      disabled={busy || catalog.models === null}>
      <legend>{label}</legend>
      <label>
        Model
        <select aria-label={label + ' model'} value={rule?.model ?? ''} onChange={(event) => {
          const model = event.target.value;
          const level = recommendation.effort;
          const offered = models.find((option) => option.id === model)?.efforts ?? [];
          update({ ...rules, [key]: model ? { model, effort: level && offered.includes(level) ? level : null } : null });
        }}>
          <option value="">{fallback}</option>
          {rule && !selected && <option value={rule.model} disabled>{rule.model} (not listed)</option>}
          {models.map((model) => <option key={model.id} value={model.id}>
            {model.name}{indent && isRecommended(model.id, recommendation) ? ' (recommended)' : ''}
          </option>)}
        </select>
      </label>
      {selected && selected.efforts.length > 0 && <label>
        Reasoning
        <select aria-label={label + ' reasoning'} value={rule?.effort ?? ''} onChange={(event) => {
          update({ ...rules, [key]: { model: selected.id, effort: event.target.value || null } });
        }}>
          {!rule?.effort && <option value="" disabled>Choose a level</option>}
          {rule?.effort && !selected.efforts.includes(rule.effort) && <option disabled value={rule.effort}>{rule.effort} (not supported)</option>}
          {selected.efforts.map((effort) => <option key={effort} value={effort}>
            {effort}{effort === recommendation.effort ? ' (recommended)' : ''}
          </option>)}
        </select>
      </label>}
      {unavailable && <p role="alert">This model is no longer available. Choose another.</p>}
    </fieldset>;
  }

  const recommended = catalog?.recommended;
  return <section className="provider-task-settings" aria-label="Models by task" aria-busy={busy}>
    <h2>Models by task</h2>
    {error && <p role="alert">{error}</p>}
    {busy && !catalog && <p role="status">Loading models…</p>}
    {catalog?.models === null && <p role="status">Model list unavailable.</p>}
    {catalog && rules && recommended && <>
      {row('document', 'Read reports', `Recommended (${describe(recommended.extract)})`, recommended.extract)}
      <label className="provider-advanced-toggle">
        <input type="checkbox" checked={advanced} disabled={busy || catalog.models === null}
          onChange={(event) => toggleAdvanced(event.target.checked)} />
        Advanced: per task
      </label>
      {advanced && DOCUMENT_TASKS.map(([task, label]) => row(
        task, label, rules.document ? 'Same as Read reports' : `Same as Read reports (${describe(recommended[task])})`,
        recommended[task], true,
      ))}
      {row('search', 'AI search', `Recommended (${describe(recommended.search)})`, recommended.search)}
      <div className="provider-task-actions">
        <button className="btn primary" type="button"
          disabled={busy || catalog.models === null || unchanged || levelMissing}
          onClick={() => void save()}>Save model settings</button>
        <button className="btn" type="button" disabled={busy || catalog.models === null || allRecommended}
          onClick={() => { setAdvanced(false); update(EMPTY); }}>Reset to recommended</button>
      </div>
    </>}
    {saved && <p role="status">Model settings saved.</p>}
  </section>;
}
