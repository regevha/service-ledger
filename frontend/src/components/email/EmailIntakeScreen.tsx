import { formatDateTime } from '../../dates';
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { getEmailIntakeStatus, listHeldFiles, pollEmailIntake, updateAutomaticPolling, type EmailCheck, type EmailIntakeStatus } from '../../api/emailIntake';
import { ApiError } from '../../api/http';
import { showToast } from '../../toast';
import { AllowedSenders } from './AllowedSenders';
import { HeldFiles } from './HeldFiles';
import { EmailLog } from './EmailLog';
import './emailIntake.css';

const AUTOMATIC_STATUS = {
  off: { label: 'Off', tone: 'neutral' },
  never_run: { label: 'No checks yet', tone: 'neutral' },
  healthy: { label: 'Working', tone: 'good' },
  failing: { label: 'Failed', tone: 'critical' },
  stale: { label: 'No recent check', tone: 'warning' },
} as const;

const CHECK_ERRORS: Record<string, string> = {
  configuration: 'The mailbox settings are incomplete.',
  mailbox_unavailable: 'The inbox could not be reached or read.',
  gmail_reconnect: 'The Gmail mailbox needs to be reconnected.',
  incomplete: 'Some messages could not be processed or acknowledged.',
  poll_failed: 'The mailbox check failed.',
  receipt_failed: 'One or more receipts could not be sent.',
};

function CheckTime({ label, value }: { label: string; value: string }) {
  return <p>{label} <time dateTime={value}>{formatDateTime(value)}</time></p>;
}

function CheckStatus({ title, label, tone, check, note, hint, action }: {
  title: string;
  label: string;
  tone: 'neutral' | 'good' | 'warning' | 'critical';
  check: EmailCheck | null;
  note?: string;
  hint?: string;
  action?: ReactNode;
}) {
  const error = check?.error_code;
  return <div className="ei-check">
    <div className="ei-check-result" role={tone === 'warning' || tone === 'critical' ? 'alert' : undefined}>
      <div className="ei-check-heading">
        <h3>{title}</h3>
        <span className="ei-chip" data-tone={tone}>{label}</span>
      </div>
      {note && <p>{note}</p>}
      {error && <p>{CHECK_ERRORS[error] ?? 'Check failed.'}</p>}
      {check && check.checked_at !== check.succeeded_at && <CheckTime label="Last attempt" value={check.checked_at} />}
      {check?.succeeded_at && <CheckTime label="Last success" value={check.succeeded_at} />}
      {hint && <p className="ei-check-hint">{hint}</p>}
    </div>
    {action}
  </div>;
}

// Issue #627: the schedule says every minute but nothing has run for days. The app cannot see the server's
// scheduled job, so it says what it knows and where the cause can be found.
function staleHint(status: EmailIntakeStatus) {
  const manual = status.manual_check;
  const last = status.automatic_check?.checked_at;
  const manualWorks = Boolean(manual?.succeeded_at && last && Date.parse(manual.succeeded_at) > Date.parse(last) && !manual.error_code);
  return 'The scheduled check on the server has not run since the time above.'
    + (manualWorks ? ' Checking by hand still works, so the mailbox itself is fine.' : '')
    + ' Whoever looks after the server can find the cause with the email intake setup script\'s status command.';
}

function pollingFrequency(seconds: number) {
  if (seconds === 60) return 'Every minute';
  return seconds % 60 === 0 ? `Every ${seconds / 60} min` : `Every ${seconds} sec`;
}

function PollingSettings({ status, onSave, onClose }: {
  status: EmailIntakeStatus;
  onSave: (value: EmailIntakeStatus) => void;
  onClose: () => void;
}) {
  const savedMinutes = Math.min(60, Math.max(1, Math.ceil(status.poll_interval_seconds / 60)));
  const [enabled, setEnabled] = useState(status.automatic_enabled);
  const [minutes, setMinutes] = useState(String(savedMinutes));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const interval = enabled ? Number(minutes) : savedMinutes;
  const dirty = enabled !== status.automatic_enabled || interval !== savedMinutes;
  async function save() {
    if (saving || !dirty) return;
    setSaving(true);
    setError('');
    try {
      onSave(await updateAutomaticPolling({ enabled, interval_minutes: interval }));
      showToast('Polling settings saved');
    } catch {
      setError('Could not save polling settings. Try again.');
    } finally {
      setSaving(false);
    }
  }
  return <form className="ei-polling-form" aria-label="Polling schedule"
    onSubmit={(event) => { event.preventDefault(); void save(); }}
    onKeyDown={(event) => { if (event.key === 'Escape' && !saving) { event.stopPropagation(); onClose(); } }}>
    <fieldset disabled={saving}>
      <div className="ei-polling-fields">
        <label className="ei-switch">
          <input type="checkbox" role="switch" aria-label="Automatic polling" autoFocus checked={enabled}
            onChange={(event) => setEnabled(event.target.checked)} />
          <span className="ei-switch-track" aria-hidden="true" />
          <span aria-hidden="true">{enabled ? 'On' : 'Off'}</span>
        </label>
        {enabled && <label className="ei-polling-interval">
          <span>Check every</span>
          <input type="number" aria-label="Interval (minutes)" inputMode="numeric" min={1} max={60} step={1} required
            value={minutes} onChange={(event) => setMinutes(event.target.value)} />
          <span aria-hidden="true">min</span>
        </label>}
      </div>
      <div className="ei-actions">
        <button type="button" className="btn small" onClick={onClose}>Cancel</button>
        <button type="submit" className="btn small primary" disabled={!dirty}>{saving ? 'Saving…' : 'Save'}</button>
      </div>
    </fieldset>
    {error && <p role="alert">{error}</p>}
  </form>;
}

export function EmailIntakeScreen({ section, onHeldCount }: { section: string; onHeldCount: (count: number | null) => void }) {
  const [status, setStatus] = useState<EmailIntakeStatus | null>(null);
  const [statusFailed, setStatusFailed] = useState(false);
  const [heldCount, setHeldCount] = useState<number | null>(null);
  const [polling, setPolling] = useState(false);
  const [pollMessage, setPollMessage] = useState('');
  const [pollError, setPollError] = useState(false);
  const [editingPolling, setEditingPolling] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const settingsButton = useRef<HTMLButtonElement>(null);
  const updateHeldCount = useCallback((count: number) => { setHeldCount(count); onHeldCount(count); }, [onHeldCount]);
  // Held PDFs is the first tab and the default; `email/held` still opens it.
  const part = section === 'email/allowed' ? 'allowed' : section === 'email/log' ? 'log' : 'held';
  const address = status?.intake_address;
  const automatic = status ? AUTOMATIC_STATUS[status.automatic_status] : null;
  const manual = status?.manual_check;
  const receipt = status?.receipt_check;
  const setupRequired = status?.mailbox_setup === 'required';
  function closePollingSettings() {
    setEditingPolling(false);
    requestAnimationFrame(() => settingsButton.current?.focus());
  }
  async function checkMailbox() {
    if (polling) return;
    setPolling(true);
    setPollMessage('');
    setPollError(false);
    try {
      const { handled } = await pollEmailIntake();
      setPollMessage(handled === 0 ? 'No new emails to process.' : `${handled} ${handled === 1 ? 'email' : 'emails'} processed.`);
    } catch (error) {
      setPollError(true);
      setPollMessage(error instanceof ApiError && [409, 502, 503].includes(error.status)
        ? error.message : 'Could not check the mailbox. Try again.');
    } finally {
      setPolling(false);
      setRefresh((value) => value + 1);
    }
  }
  async function copyAddress() {
    if (!address) return;
    try {
      await navigator.clipboard.writeText(address);
      showToast('Address copied');
    } catch {
      showToast('Could not copy the address. Select and copy it above.');
    }
  }
  useEffect(() => {
    let active = true;
    const refreshStatus = () => {
      getEmailIntakeStatus().then((value) => {
        if (active) { setStatus(value); setStatusFailed(false); }
      }).catch(() => { if (active) setStatusFailed(true); });
    };
    refreshStatus();
    const timer = window.setInterval(refreshStatus, 15_000);
    return () => { active = false; window.clearInterval(timer); };
  }, [refresh]);
  useEffect(() => {
    if (!status?.enabled || part === 'held') return;
    let active = true;
    listHeldFiles().then((rows) => { if (active) { setHeldCount(rows.length); onHeldCount(rows.length); } }).catch(() => { if (active) onHeldCount(null); });
    return () => { active = false; };
  }, [status?.enabled, onHeldCount, part, refresh]);
  return <section className="ei-section">
    <h1 className="admin-title">Email intake</h1>
    {status && <section className="ei-status" aria-labelledby="ei-mailbox-title">
      <div className="ei-mailbox-bar">
        <div className="ei-mailbox-info">
          <div className="ei-mailbox-heading">
            <h2 id="ei-mailbox-title">Mailbox</h2>
            {status.enabled && status.mailbox === 'folder' && <span className="ei-chip" data-tone="neutral">Test mailbox</span>}
          </div>
          {setupRequired ? <p role="alert">Mailbox setup required. Check the deployment settings.</p> : status.enabled ? <>
            {address && <strong className="ei-addr">{address}</strong>}
            <p>Up to {status.max_pdfs_per_message} PDFs per email · {status.max_pdf_megabytes} MB each</p>
            {status.sender === 'folder' && <p>Replies are saved to a folder.</p>}
          </> : <p>Email intake is off. A server administrator can enable it.</p>}
        </div>
        {status.enabled && !setupRequired && <div className="ei-actions">
          {address && <button type="button" className="btn small" onClick={() => void copyAddress()}>Copy address</button>}
          <button type="button" className="btn small primary" disabled={polling} onClick={() => void checkMailbox()}>
            {polling ? 'Checking for new mail…' : 'Check for new mail'}
          </button>
        </div>}
      </div>
      <p className={pollMessage ? 'ei-poll-feedback' : 'sr-only'} role={pollError ? 'alert' : 'status'}>{pollMessage}</p>
      {status.enabled && automatic && <div className="ei-checks">
        <CheckStatus title="Automatic polling" label={automatic.label} tone={automatic.tone}
          check={status.automatic_enabled ? status.automatic_check : null}
          note={status.automatic_enabled ? pollingFrequency(status.poll_interval_seconds) : undefined}
          hint={status.automatic_status === 'stale' ? staleHint(status) : undefined}
          action={editingPolling ? <PollingSettings status={status} onClose={closePollingSettings} onSave={(value) => {
            setStatus(value);
            setRefresh((revision) => revision + 1);
            closePollingSettings();
          }} /> : <button ref={settingsButton} type="button" className="btn small ei-check-action"
            onClick={() => setEditingPolling(true)}>Edit schedule</button>} />
        <CheckStatus title="Manual check" label={manual?.error_code ? 'Failed' : manual ? 'Succeeded' : 'No checks yet'}
          tone={manual?.error_code ? 'critical' : manual ? 'good' : 'neutral'} check={manual ?? null} />
        <CheckStatus title="Receipts" label={receipt?.error_code ? 'Failed' : receipt ? (status.sender === 'folder' ? 'Saved' : 'Sent') : 'None yet'}
          tone={receipt?.error_code ? 'critical' : receipt ? 'good' : 'neutral'} check={receipt ?? null}
          note={status.receipt_links_enabled ? 'Report links enabled' : 'Report links not configured'} />
      </div>}
    </section>}
    {statusFailed && <p className="banner banner-warn" role="alert">Could not refresh mailbox status.</p>}
    {(status?.enabled || statusFailed) && <div className="ei-management">
      <nav className="ei-subnav" aria-label="Email intake">
        {[['held', 'email', 'Held PDFs'], ['allowed', 'email/allowed', 'Allowed senders'], ['log', 'email/log', 'Email log']].map(([id, route, label]) =>
          <a key={id} href={`#/admin/${route}`} aria-current={part === id ? 'page' : undefined}>
            {label}{id === 'held' && !!heldCount && <span className="ei-tab-count">{heldCount}</span>}
          </a>)}
      </nav>
      <div className="ei-panel">
        {part === 'allowed' ? <AllowedSenders /> : part === 'held' ? <HeldFiles onCount={updateHeldCount} refresh={refresh} /> : <EmailLog refresh={refresh} />}
      </div>
    </div>}
    {!status && !statusFailed && <p role="status">Loading email intake…</p>}
  </section>;
}
