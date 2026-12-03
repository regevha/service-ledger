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
        {status?.enabled !== false && <button type="button" className="btn" disabled={busy} onClick={() => void refresh()}>{busy ? 'Checking…' : 'Refresh status'}</button>}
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
    </section>
  );
}
