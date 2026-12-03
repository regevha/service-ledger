import { useEffect, useRef, useState } from 'react';
import type { ReportTemplate } from '../api';
import { apiFetch } from '../api/http';
import { REPORT_TYPE_LABEL } from '../labels';

type Field = { name: string };
type Definition = Pick<ReportTemplate, 'instrument_type' | 'report_type' | 'model'> & { fields: Field[] };
type Bundle = { format: 'service-ledger-report-templates'; version: 1; templates: Definition[] };
type Row = { index: number; action: 'create' | 'update' | 'unchanged'; before_fields: Field[] | null };
type Preview = { revision: string; rows: Row[] };
type ImportResult = { created: number; updated: number };
const limit = 5 * 1024 * 1024;

function transfer<T>(step: string, body: unknown) {
  return apiFetch<T>(`/report-templates/transfer/${step}`, { method: 'POST', body: JSON.stringify(body) });
}

function download(bundle: Bundle) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(bundle, null, 2)], { type: 'application/json' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = `serviceledger-templates-${new Date().toISOString().slice(0, 10)}.json`;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function exportTemplateFile(ids: string[] | null) {
  download(await transfer<Bundle>('export', { ids }));
}

export function TemplateImportDialog({
  typeNames, onClose, onImported,
}: {
  typeNames: Record<string, string>;
  onClose: () => void;
  onImported: (result: ImportResult) => void;
}) {
  const [selected, setSelected] = useState<number[]>([]);
  const [plan, setPlan] = useState<{ bundle: Bundle; preview: Preview } | null>(null);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { dialog.current?.showModal(); }, []);

  const label = (t: Definition | ReportTemplate) =>
    `${typeNames[t.instrument_type] ?? t.instrument_type} · ${REPORT_TYPE_LABEL[t.report_type]} · ${t.model ?? '(any model)'}`;

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError('');
    try { await action(); } catch (e) {
      setError(e instanceof Error ? e.message : 'Template transfer failed.');
    } finally { setBusy(false); }
  }

  async function readFile(file: File) {
    setPlan(null);
    setSelected([]);
    setName(file.name);
    await run(async () => {
      if (file.size > limit) throw new Error('Choose a template file smaller than 5 MB.');
      let bundle: Bundle;
      try { bundle = JSON.parse(await file.text()) as Bundle; }
      catch { throw new Error('This is not a valid JSON file. Choose a ServiceLedger template export.'); }
      const preview = await transfer<Preview>('preview', bundle);
      setPlan({ bundle, preview });
      setSelected(preview.rows.filter((row) => row.action === 'create').map((row) => row.index));
    });
  }

  async function apply() {
    if (!plan) return;
    await run(async () => onImported(await transfer<ImportResult>('import', {
      bundle: plan.bundle, revision: plan.preview.revision, selected,
    })));
  }

  return (
    <dialog
      className="template-import-dialog"
      aria-labelledby="template-import-title"
      ref={dialog}
      onCancel={(event) => { event.preventDefault(); if (!busy) onClose(); }}
    >
      <div className="section-title-row">
        <h2 className="section-title" id="template-import-title">Import templates</h2>
        <button type="button" className="btn small" disabled={busy} onClick={onClose}>Close</button>
      </div>
      {error && <p role="alert">{error}</p>}
      {busy && <p role="status">Working.</p>}
      <p>Choose a ServiceLedger JSON export to preview what will change. Nothing is saved until you confirm.</p>
      <label>Template JSON file{' '}
        <input type="file" accept=".json,application/json" disabled={busy} onChange={(event) => {
          const file = event.currentTarget.files?.[0];
          event.currentTarget.value = '';
          if (file) void readFile(file);
        }} />
      </label>
      {name && <p>{name}</p>}
      {plan && (
        <>
          <p>Existing templates match by instrument type, report type and model. Updates keep the existing template and its report links, but replace its field definitions.</p>
          <fieldset disabled={busy}>
            <legend>Review changes</legend>
            {!plan.preview.rows.length && <p>The file contains no templates.</p>}
            <ul>
              {plan.preview.rows.map((row) => {
                const template = plan.bundle.templates[row.index];
                const kind = row.action === 'create' ? 'Add' : row.action === 'update' ? 'Update' : 'Unchanged';
                return (
                  <li key={row.index}>
                    <label>
                      <input type="checkbox" disabled={row.action === 'unchanged'}
                        checked={selected.includes(row.index)}
                        onChange={(event) => setSelected(event.target.checked
                          ? [...selected, row.index] : selected.filter((i) => i !== row.index))} />
                      {' '}{kind}: {label(template)}
                    </label>
                    {row.action === 'update' && (
                      <details>
                        <summary>Review field definitions ({row.before_fields?.length ?? 0} → {template.fields.length})</summary>
                        <p>Current: {row.before_fields?.map((field) => field.name).join(', ')}</p>
                        <p>Incoming: {template.fields.map((field) => field.name).join(', ')}</p>
                      </details>
                    )}
                  </li>
                );
              })}
            </ul>
          </fieldset>
          <p><button type="button" className="btn primary" disabled={busy || !selected.length}
            onClick={() => void apply()}>Import selected ({selected.length})</button></p>
        </>
      )}
    </dialog>
  );
}
