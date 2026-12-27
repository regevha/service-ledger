import { useEffect, useRef, useState } from 'react';
import type { ReportTemplate } from '../api';
import { apiFetch } from '../api/http';
import { REPORT_TYPE_LABEL } from '../labels';

type Field = { name: string };
type Definition = Pick<ReportTemplate, 'instrument_type' | 'report_type' | 'model'> & { fields: Field[] };
type Bundle = { format: 'service-ledger-report-templates'; version: 1 | 2; templates: Definition[] };
type Kind = 'type' | 'manufacturer' | 'model';
type Ref = { kind: Kind; key: string };
type ItemState = 'new' | 'same' | 'different' | 'blocked';
type Item = {
  key: string; state: ItemState; used_by: number[];
  before: Record<string, unknown> | null; incoming: Record<string, unknown>;
};
type Row = {
  index: number; action: 'create' | 'update' | 'unchanged'; before_fields: Field[] | null;
  needs: Ref[]; blocked_by: Ref[];
};
type Preview = {
  revision: string; rows: Row[];
  items: { types: Item[]; manufacturers: Item[]; models: Item[] };
};
type Choices = { types: Record<string, 'replace'>; manufacturers: Record<string, 'replace'>; models: Record<string, 'replace'> };
export type ImportResult = {
  created: number; updated: number; types_created?: number; manufacturers_created?: number;
  models_created?: number; replaced?: number;
};
const limit = 5 * 1024 * 1024;
const KIND_LABEL: Record<Kind, string> = { type: 'Instrument type', manufacturer: 'Manufacturer', model: 'Model' };
const CHOICE_GROUP: Record<Kind, keyof Choices> = { type: 'types', manufacturer: 'manufacturers', model: 'models' };
const LIST_KEY = { type: 'types', manufacturer: 'manufacturers', model: 'models' } as const;

const text = (value: unknown) => (value === null || value === undefined || value === '' ? 'none' : Array.isArray(value) ? value.join(', ') || 'none' : String(value));

function describe(kind: Kind, values: Record<string, unknown> | null) {
  if (!values) return '';
  if (kind === 'type') return text(values.display_name);
  if (kind === 'manufacturer') return `${text(values.name)} (aliases: ${text(values.aliases)})`;
  return `type ${text(values.instrument_type)}, manufacturer ${text(values.manufacturer)}, service interval ${text(values.service_interval_months)} months`;
}

function replaceNote(kind: Kind, item: Item) {
  if (kind === 'manufacturer') return ' (adds the missing aliases)';
  if (kind !== 'model') return '';
  const name = (value: unknown) => String(value ?? '').trim().toLowerCase();
  if (name(item.before?.manufacturer) === name(item.incoming.manufacturer)) return '';
  return item.incoming.manufacturer
    ? ' (instruments of this model take the new manufacturer)'
    : ' (instruments of this model are left with no manufacturer)';
}

function blockedReason(kind: Kind) {
  return kind === 'model'
    ? 'A model with this name already exists with another instrument type, which cannot change'
    : 'Another manufacturer already answers to one of its names';
}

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
  const [choices, setChoices] = useState<Choices>({ types: {}, manufacturers: {}, models: {} });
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
    setChoices({ types: {}, manufacturers: {}, models: {} });
    setName(file.name);
    await run(async () => {
      if (file.size > limit) throw new Error('Choose a template file smaller than 5 MB.');
      let bundle: Bundle;
      try { bundle = JSON.parse(await file.text()) as Bundle; }
      catch { throw new Error('This is not a valid JSON file. Choose a ServiceLedger template export.'); }
      const preview = await transfer<Preview>('preview', bundle);
      setPlan({ bundle, preview });
      setSelected(preview.rows.filter((row) => row.action === 'create' && !row.blocked_by.length).map((row) => row.index));
    });
  }

  const itemOf = (preview: Preview, ref: Ref) => preview.items[LIST_KEY[ref.kind]].find((item) => item.key === ref.key);
  const refName = (preview: Preview, ref: Ref) => {
    const item = itemOf(preview, ref);
    return `${KIND_LABEL[ref.kind].toLowerCase()} "${ref.kind === 'type' ? text(item?.incoming.display_name ?? ref.key) : ref.key}"`;
  };

  async function apply() {
    if (!plan) return;
    // A replace choice only counts for an item a selected template needs; the server refuses any other.
    const used = new Set(selected.flatMap((i) => plan.preview.rows[i].needs.map((ref) => `${ref.kind}:${ref.key}`)));
    const sent: Choices = { types: {}, manufacturers: {}, models: {} };
    (Object.keys(LIST_KEY) as Kind[]).forEach((kind) => {
      const group = CHOICE_GROUP[kind];
      Object.keys(choices[group]).forEach((key) => { if (used.has(`${kind}:${key}`)) sent[group][key] = 'replace'; });
    });
    await run(async () => onImported(await transfer<ImportResult>('import', {
      bundle: plan.bundle, revision: plan.preview.revision, selected, choices: sent,
    })));
  }

  function dependencySection(preview: Preview) {
    const shown = (Object.keys(LIST_KEY) as Kind[]).flatMap((kind) =>
      preview.items[LIST_KEY[kind]].filter((item) => item.used_by.length).map((item) => ({ kind, item })));
    if (!shown.length) return null;
    return (
      <fieldset disabled={busy} className="template-dependencies">
        <legend>Instrument types, manufacturers and models</legend>
        <p>These come with the templates. Items that already exist are kept as they are unless you choose to replace them.</p>
        <ul>
          {shown.map(({ kind, item }) => {
            const group = CHOICE_GROUP[kind];
            const replacing = choices[group][item.key] === 'replace';
            const title = `${KIND_LABEL[kind]} ${kind === 'type' ? text(item.incoming.display_name) : item.key}`;
            return (
              <li key={`${kind}:${item.key}`} data-testid="dependency-item">
                <strong>{title}</strong>{' '}
                <span className={`template-dependency-state ${item.state}`}>
                  {item.state === 'new' ? 'New: will be added' : item.state === 'same' ? 'Already the same' : item.state === 'different' ? 'Differs from the existing one' : 'Cannot be imported'}
                </span>
                {item.state === 'different' && (
                  <>
                    <p>Existing: {describe(kind, item.before)}<br />In the file: {describe(kind, item.incoming)}</p>
                    <div role="radiogroup" aria-label={`${title}: existing or file`}>
                      <label><input type="radio" name={`choice-${kind}-${item.key}`} checked={!replacing}
                        onChange={() => setChoices({ ...choices, [group]: Object.fromEntries(Object.entries(choices[group]).filter(([k]) => k !== item.key)) })} />
                        {' '}Keep the existing one</label>{' '}
                      <label><input type="radio" name={`choice-${kind}-${item.key}`} checked={replacing}
                        onChange={() => setChoices({ ...choices, [group]: { ...choices[group], [item.key]: 'replace' } })} />
                        {' '}Replace with the file's{replaceNote(kind, item)}</label>
                    </div>
                  </>
                )}
                {item.state === 'blocked' && <p role="note">{blockedReason(kind)}. Templates that need it cannot be imported.</p>}
              </li>
            );
          })}
        </ul>
      </fieldset>
    );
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
          <p>Existing templates match by instrument type, report type and model. Existing reports keep their original fields. New reports use the updated template.</p>
          {dependencySection(plan.preview)}
          <fieldset disabled={busy}>
            <legend>Review changes</legend>
            {!plan.preview.rows.length && <p>The file contains no templates.</p>}
            <ul>
              {plan.preview.rows.map((row) => {
                const template = plan.bundle.templates[row.index];
                const kind = row.action === 'create' ? 'Add' : row.action === 'update' ? 'Update' : 'Unchanged';
                const adds = row.needs.filter((ref) => itemOf(plan.preview, ref)?.state === 'new');
                const blocked = row.blocked_by.length > 0;
                const disabled = blocked || (row.action === 'unchanged' && !adds.length);
                return (
                  <li key={row.index}>
                    <label>
                      <input type="checkbox" disabled={disabled}
                        checked={selected.includes(row.index)}
                        onChange={(event) => setSelected(event.target.checked
                          ? [...selected, row.index] : selected.filter((i) => i !== row.index))} />
                      {' '}{kind}: {label(template)}
                    </label>
                    {!blocked && adds.length > 0 && <p>Also adds: {adds.map((ref) => refName(plan.preview, ref)).join(', ')}.</p>}
                    {blocked && (
                      <p role="note">Cannot be imported: needs {row.blocked_by.map((ref) => refName(plan.preview, ref)).join(', ')}, which cannot be imported.</p>
                    )}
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
