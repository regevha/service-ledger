import { useEffect, useState } from 'react';
import { alwaysOnWarningHours, countReports, getWorkerStatus, reportsExportUrl, type Instrument, type ReportFilters, type ReportStatus, type ReportType } from '../api';
import { REPORT_TYPE_LABEL, STATUS_LABEL } from '../labels';
import { useTheme } from '../theme';
import { DateInput } from './DateInput';
import { AccuracyScreen } from './AccuracyScreen';
import { getEmailIntakeStatus, listHeldFiles } from '../api/emailIntake';
import { useAsyncEffect } from '../hooks/useAsyncEffect';
import { EmailIntakeScreen } from './email/EmailIntakeScreen';
import { FieldAliasManagerScreen } from './FieldAliasManager';
import { TranslationReviewSettings } from './TranslationReviewSettings';

type Section = 'export' | 'aliases' | 'appearance' | 'accuracy' | 'email' | 'translation-review';
const SECTIONS: Section[] = ['export', 'aliases', 'appearance', 'accuracy', 'translation-review', 'email'];

/**
 * Admin: housekeeping that is not part of the daily flow. Data export (the CSV that used to sit on the
 * Reports list) and the field aliases manager. Visible to everyone. `section` is the part of the address
 * after #/admin/, so a section can be bookmarked.
 */
export function AdminScreen({ section, onSection, instruments }: { section: string; onSection: (s: string) => void; instruments: Instrument[] }) {
  const [heldCount, setHeldCount] = useState<number | null>(null);
  useAsyncEffect(async (isCancelled) => {
    const status = await getEmailIntakeStatus();
    if (!status.enabled || isCancelled()) return;
    const files = await listHeldFiles();
    if (!isCancelled()) setHeldCount(files.length);
  }, [], '');
  const [alwaysOnHours, setAlwaysOnHours] = useState<number | null>(null);
  useAsyncEffect(async (isCancelled) => {
    // A failed status call just means no notice: the Azure Monitor alert is the safety net, not this screen.
    const hours = alwaysOnWarningHours(await getWorkerStatus().catch(() => null));
    if (!isCancelled()) setAlwaysOnHours(hours);
  }, [], '');
  // Admin opens on Email intake (owner, #566); Data export has its own address, #/admin/export.
  const current: Section = section === '' || section === 'email' || section.startsWith('email/') ? 'email' : SECTIONS.find((s) => s === section) ?? 'email';
  return (
    <div className="admin-screen" data-testid="admin-screen">
      <nav className="admin-nav" aria-label="Admin sections">
        {/* Email intake comes first and is where Admin opens (owner, #566). */}
        <button type="button" className={`admin-nav-item ${current === 'email' ? 'active' : ''}`} aria-current={current === 'email' ? 'page' : undefined} onClick={() => onSection('email')}>
          Email intake{heldCount ? <><span className="status-pill ei-count" aria-hidden="true">{heldCount}</span><span className="sr-only"> ({heldCount} files to check)</span></> : null}
        </button>
        <button type="button" className={`admin-nav-item ${current === 'export' ? 'active' : ''}`} aria-current={current === 'export' ? 'page' : undefined} onClick={() => onSection('export')}>
          Data export
        </button>
        <button type="button" className={`admin-nav-item ${current === 'accuracy' ? 'active' : ''}`} aria-current={current === 'accuracy' ? 'page' : undefined} onClick={() => onSection('accuracy')}>
          Reading accuracy
        </button>
        <button type="button" className={`admin-nav-item ${current === 'aliases' ? 'active' : ''}`} aria-current={current === 'aliases' ? 'page' : undefined} onClick={() => onSection('aliases')}>
          Field aliases
        </button>
        <button type="button" className={`admin-nav-item ${current === 'appearance' ? 'active' : ''}`} aria-current={current === 'appearance' ? 'page' : undefined} onClick={() => onSection('appearance')}>
          Appearance
        </button>
        <button type="button" className={`admin-nav-item ${current === 'translation-review' ? 'active' : ''}`} aria-current={current === 'translation-review' ? 'page' : undefined} onClick={() => onSection('translation-review')}>
          Translation review
        </button>
      </nav>
      <div className="admin-body">
        {alwaysOnHours !== null && (
          <div className="banner banner-crit" role="status" data-testid="always-on-worker-notice">
            The always-on worker has been running for {alwaysOnHours} {alwaysOnHours === 1 ? 'hour' : 'hours'}. It bills continuously. Switch to the on-demand worker (<code>WORKER_MODE=job</code>) unless this is intended.
          </div>
        )}
        {current === 'email' ? (
          <EmailIntakeScreen section={section} onHeldCount={setHeldCount} />
        ) : current === 'aliases' ? (
          <FieldAliasManagerScreen onBack={() => onSection('export')} />
        ) : current === 'appearance' ? (
          <Appearance />
        ) : current === 'translation-review' ? (
          <TranslationReviewSettings />
        ) : current === 'accuracy' ? (
          <AccuracyScreen />
        ) : (
          <DataExport instruments={instruments} />
        )}
      </div>
    </div>
  );
}

/** Light or dark. The first personal setting; kept in this browser only. */
function Appearance() {
  const [theme, setTheme] = useTheme();
  return (
    <div className="appearance" data-testid="appearance">
      <h2>Appearance</h2>
      <p className="hint-text">Choose light or dark. The choice is kept in this browser.</p>
      <div className="theme-choice" role="radiogroup" aria-label="Colour mode">
        {(['light', 'dark'] as const).map((t) => (
          <button key={t} type="button" role="radio" aria-checked={theme === t} className={`btn${theme === t ? ' primary' : ''}`} onClick={() => setTheme(t)}>
            {t === 'light' ? 'Light' : 'Dark'}
          </button>
        ))}
      </div>
    </div>
  );
}

function DataExport({ instruments }: { instruments: Instrument[] }) {
  const models = [...new Map(instruments.filter((i) => i.model_id).map((i) => [i.model_id as string, i.model])).entries()].sort((a, b) => a[1].localeCompare(b[1]));
  const [status, setStatus] = useState<ReportStatus | ''>('finalized');
  const [modelId, setModelId] = useState('');
  const [reportType, setReportType] = useState<ReportType | ''>('');
  const [technician, setTechnician] = useState('');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [count, setCount] = useState<number | null>(null);

  const filters: ReportFilters = {};
  if (status) filters.status = status;
  if (modelId) filters.model_id = modelId;
  if (reportType) filters.report_type = reportType;
  if (technician.trim()) filters.technician = technician.trim();
  if (from) filters.date_from = from;
  if (to) filters.date_to = to;
  const key = JSON.stringify(filters);

  useEffect(() => {
    let cancelled = false;
    const timer = window.setTimeout(() => {
      countReports(JSON.parse(key) as ReportFilters)
        .then((total) => {
          if (!cancelled) setCount(total);
        })
        .catch(() => {
          if (!cancelled) setCount(null);
        });
    }, 250);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [key]);

  return (
    <section className="admin-card">
      <h1 className="admin-title">Export reports to CSV</h1>
      <p className="admin-lead">Download service reports as a spreadsheet file. Choose what to include.</p>
      <div className="admin-form">
        <label>
          <span>Status</span>
          <select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value as ReportStatus | '')}>
            <option value="">All statuses</option>
            {(Object.keys(STATUS_LABEL) as ReportStatus[]).map((s) => (
              <option key={s} value={s}>{STATUS_LABEL[s]}</option>
            ))}
          </select>
        </label>
        <label>
          <span>Instrument model</span>
          <select aria-label="Instrument model" value={modelId} onChange={(e) => setModelId(e.target.value)}>
            <option value="">All models</option>
            {models.map(([id, name]) => (
              <option key={id} value={id}>{name}</option>
            ))}
          </select>
        </label>
        <label>
          <span>Report type</span>
          <select aria-label="Report type" value={reportType} onChange={(e) => setReportType(e.target.value as ReportType | '')}>
            <option value="">All types</option>
            {(Object.keys(REPORT_TYPE_LABEL) as ReportType[]).map((t) => (
              <option key={t} value={t}>{REPORT_TYPE_LABEL[t]}</option>
            ))}
          </select>
        </label>
        <label>
          <span>Lab manager</span>
          <input aria-label="Lab manager" type="text" value={technician} onChange={(e) => setTechnician(e.target.value)} placeholder="Any" />
        </label>
        <div className="admin-dates">
          <label>
            <span>From</span>
            <DateInput value={from} onChange={setFrom} ariaLabel="From date" />
          </label>
          <label>
            <span>To</span>
            <DateInput value={to} onChange={setTo} ariaLabel="To date" />
          </label>
        </div>
      </div>
      <div className="admin-summary" data-testid="admin-match-count">
        <strong>{count === null ? '…' : `${count} report${count === 1 ? '' : 's'}`}</strong> match these choices
      </div>
      <a className="btn primary" href={reportsExportUrl(filters)} data-testid="admin-export-link">
        ⬇ Download CSV
      </a>
    </section>
  );
}
