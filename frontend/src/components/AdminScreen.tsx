import { useEffect, useState, type ReactNode } from 'react';
import { alwaysOnWarningHours, countReports, getWorkerStatus, reportsExportUrl, type Instrument, type ReportFilters, type ReportStatus, type ReportType } from '../api';
import { REPORT_TYPE_LABEL, STATUS_LABEL } from '../labels';
import { DateInput } from './DateInput';
import { AccuracyScreen } from './AccuracyScreen';
import { getEmailIntakeStatus, listHeldFiles } from '../api/emailIntake';
import { useAsyncEffect } from '../hooks/useAsyncEffect';
import { EmailIntakeScreen } from './email/EmailIntakeScreen';
import { FieldAliasManagerScreen } from './FieldAliasManager';
import { TranslationReviewSettings } from './TranslationReviewSettings';
import { AdminHelp } from './AdminHelp';
import { ModelProviderSettings } from './ModelProviderSettings';
import { AdminAbout } from './AdminAbout';

type Section = 'email' | 'translation-review' | 'accuracy' | 'templates' | 'instruments' | 'aliases' | 'export' | 'help' | 'about' | 'model-provider';

/**
 * The Admin menu, in three groups in this order (owner, #675). Email intake comes first and is where Admin
 * opens (owner, #566). BookitLab import will sit second in Intake once its screen is built (#683).
 * Templates and Instruments live only here (no top-bar or bottom-bar tab of their own).
 */
const GROUPS: { id: string; label: string; items: { id: Section; label: string }[] }[] = [
  {
    id: 'intake',
    label: 'Intake',
    items: [
      { id: 'email', label: 'Email intake' },
      { id: 'translation-review', label: 'Translation review' },
      { id: 'accuracy', label: 'Reading accuracy' },
    ],
  },
  {
    id: 'setup',
    label: 'Setup',
    items: [
      { id: 'templates', label: 'Templates' },
      { id: 'instruments', label: 'Instruments' },
      { id: 'aliases', label: 'Field aliases' },
      { id: 'model-provider', label: 'Model provider' },
    ],
  },
  {
    id: 'general',
    label: 'General',
    items: [
      { id: 'export', label: 'Data export' },
      { id: 'help', label: 'Help' },
      { id: 'about', label: 'About' },
    ],
  },
];
const SECTIONS: Section[] = GROUPS.flatMap((g) => g.items.map((i) => i.id));

/** The Admin section an address names: the part after #/admin/ up to the next slash. Unknown or empty opens Email intake. */
function adminSectionOf(sub: string, providerEnabled: boolean): Section {
  const first = sub.split('/')[0];
  if (first === 'model-provider' && !providerEnabled) return 'email';
  return SECTIONS.find((s) => s === first) ?? 'email';
}

/**
 * Admin: housekeeping that is not part of the daily flow, in three groups (Intake, Setup, General). Visible to
 * everyone. `section` is the part of the address after #/admin/, so a section can be bookmarked. The Templates
 * and Instruments screens need the app's shared state, so App renders them and passes them in.
 */
export function AdminScreen({
  section,
  onSection,
  instruments,
  templatesScreen,
  instrumentsScreen,
  providerEnabled = false,
}: {
  section: string;
  onSection: (s: string) => void;
  instruments: Instrument[];
  templatesScreen?: ReactNode;
  instrumentsScreen?: ReactNode;
  providerEnabled?: boolean;
}) {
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
  // Admin opens on Email intake (owner, #566); every other section has its own address, e.g. #/admin/export.
  // An old address (the removed #/admin/appearance) opens Email intake too.
  const current = adminSectionOf(section, providerEnabled);
  return (
    <div className={`admin-screen${current === 'templates' || current === 'instruments' ? ' admin-screen-wide' : ''}`} data-testid="admin-screen">
      <nav className="admin-nav" aria-label="Admin sections">
        {GROUPS.map((group) => (
          <div key={group.id} className="admin-nav-group" role="group" aria-labelledby={`admin-group-${group.id}`} data-testid={`admin-group-${group.id}`}>
            <h2 className="admin-nav-heading" id={`admin-group-${group.id}`}>{group.label}</h2>
            {group.items.filter((item) => item.id !== 'model-provider' || providerEnabled).map((item) => (
              <button
                key={item.id}
                type="button"
                className={`admin-nav-item ${current === item.id ? 'active' : ''}`}
                data-testid={`admin-nav-${item.id}`}
                aria-current={current === item.id ? 'page' : undefined}
                onClick={() => onSection(item.id)}
              >
                {item.label}
                {item.id === 'email' && heldCount ? <><span className="status-pill ei-count" aria-hidden="true">{heldCount}</span><span className="sr-only"> ({heldCount} files to check)</span></> : null}
              </button>
            ))}
          </div>
        ))}
      </nav>
      <div className="admin-body">
        {alwaysOnHours !== null && (
          <div className="banner banner-crit" role="status" data-testid="always-on-worker-notice">
            The always-on worker has been running for {alwaysOnHours} {alwaysOnHours === 1 ? 'hour' : 'hours'}. It bills continuously. Switch to the on-demand worker (<code>WORKER_MODE=job</code>) unless this is intended.
          </div>
        )}
        {current === 'email' ? (
          <EmailIntakeScreen section={section} onHeldCount={setHeldCount} />
        ) : current === 'translation-review' ? (
          <TranslationReviewSettings />
        ) : current === 'accuracy' ? (
          <AccuracyScreen />
        ) : current === 'templates' ? (
          templatesScreen
        ) : current === 'instruments' ? (
          instrumentsScreen
        ) : current === 'aliases' ? (
          <FieldAliasManagerScreen />
        ) : current === 'model-provider' ? (
          <ModelProviderSettings />
        ) : current === 'help' ? (
          <AdminHelp onSection={onSection} providerEnabled={providerEnabled} />
        ) : current === 'about' ? (
          <AdminAbout />
        ) : (
          <DataExport instruments={instruments} />
        )}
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
