import { useMemo, useState } from 'react';
import type { ExtractionJob, ReportTemplate } from '../../api';
import { ConfidenceBadge } from '../ConfidenceBadge';
import { compareRows, showValue } from './useReRead';

type Choice = 'keep' | 'new';

function Value({ value, isDate }: { value: unknown; isDate: boolean }) {
  const text = showValue(value, isDate);
  return text === '' ? <span className="reread-empty">(empty)</span> : <span className="reread-text">{text}</span>;
}

/**
 * The comparison after a re-read: each field the new reading differs on, with the value on the report, the new
 * reading and how sure the model was. The default for every field is to keep the person's value; fields where both
 * agree are folded away. Nothing is written until Apply.
 */
export function ReReadCompare({
  template,
  fields,
  reportDate,
  job,
  threshold,
  applying,
  error,
  onApply,
  onCancel,
}: {
  template: ReportTemplate;
  fields: Record<string, unknown>;
  reportDate: string | null;
  job: ExtractionJob;
  threshold: number;
  applying: boolean;
  error: string | null;
  onApply: (names: string[]) => void;
  onCancel: () => void;
}) {
  const { differ, same } = useMemo(() => compareRows(template, fields, reportDate, job), [template, fields, reportDate, job]);
  const [choices, setChoices] = useState<Record<string, Choice>>({});
  const chosen = differ.filter((r) => choices[r.name] === 'new').map((r) => r.name);

  return (
    <div className="section reread-compare" data-testid="reread-compare">
      <h2 className="section-title">Re-read this document</h2>
      {error && (
        <div className="banner banner-crit" role="alert">
          {error}
        </div>
      )}
      {differ.length === 0 ? (
        <div className="banner banner-info" data-testid="reread-agrees">
          The new reading agrees with every field. Nothing to apply.
        </div>
      ) : (
        <p className="hint-text">
          {differ.length === 1 ? '1 field reads differently.' : `${differ.length} fields read differently.`} Your values are kept unless you
          choose the new reading. Nothing changes until you press Apply.
        </p>
      )}

      {differ.map((row, i) => {
        const group = `reread-${i}`;
        const choice = choices[row.name] ?? 'keep';
        return (
          <fieldset key={row.name} className="reread-field" data-field={row.name} disabled={applying}>
            <legend className="reread-label">{row.label}</legend>
            <div className="reread-values">
              <div>
                <div className="clabel">On the report</div>
                <Value value={row.current} isDate={row.isDate} />
              </div>
              <div>
                <div className="clabel">New reading</div>
                <Value value={row.reading} isDate={row.isDate} />
                {row.confidence !== undefined && (
                  <div className="reread-confidence">
                    <ConfidenceBadge confidence={row.confidence} threshold={threshold} />
                  </div>
                )}
              </div>
            </div>
            <div className="reread-choice" role="radiogroup" aria-label={`${row.label}: which value to keep`}>
              {(['keep', 'new'] as const).map((value) => (
                <label key={value} className={`reread-option${choice === value ? ' selected' : ''}`}>
                  <input
                    type="radio"
                    name={group}
                    value={value}
                    checked={choice === value}
                    onChange={() => setChoices((prev) => ({ ...prev, [row.name]: value }))}
                  />
                  <span>{value === 'keep' ? 'Keep mine' : 'Use new reading'}</span>
                </label>
              ))}
            </div>
          </fieldset>
        );
      })}

      {same.length > 0 && (
        <details className="reread-same" data-testid="reread-same">
          <summary>{same.length === 1 ? '1 field agrees' : `${same.length} fields agree`}</summary>
          <ul>
            {same.map((row) => (
              <li key={row.name}>
                <strong>{row.label}</strong>: <Value value={row.current} isDate={row.isDate} />
              </li>
            ))}
          </ul>
        </details>
      )}

      <div className="cta-row reread-actions">
        {differ.length > 0 && (
          <button type="button" className="btn primary" disabled={chosen.length === 0 || applying} onClick={() => onApply(chosen)}>
            {applying ? 'Applying…' : chosen.length === 0 ? 'Apply' : `Apply ${chosen.length} new reading${chosen.length === 1 ? '' : 's'}`}
          </button>
        )}
        <button type="button" className="btn" disabled={applying} onClick={onCancel}>
          {differ.length === 0 ? 'Back to the report' : 'Cancel'}
        </button>
        {differ.length > 0 && chosen.length === 0 && <span className="hint-text">Choose “Use new reading” on a field to apply it.</span>}
      </div>
    </div>
  );
}

/** The waiting and failed states of a re-read, each with a way back. */
export function ReReadStatus({
  phase,
  onCancel,
}: {
  phase: { step: 'working'; what: 'translating' | 'reading' } | { step: 'error'; message: string };
  onCancel: () => void;
}) {
  if (phase.step === 'error') {
    return (
      <div className="section reread-compare" data-testid="reread-error">
        <h2 className="section-title">Re-read this document</h2>
        <div className="banner banner-crit" role="alert">
          {phase.message}
        </div>
        <div className="cta-row">
          <button type="button" className="btn" onClick={onCancel}>
            Back to the report
          </button>
        </div>
      </div>
    );
  }
  return (
    <div className="section reread-compare" data-testid="reread-working" role="status">
      <h2 className="section-title">Re-read this document</h2>
      <div className="working-panel">
        <div className="spinner" />
        <div>{phase.what === 'translating' ? 'Translating the document again…' : 'Reading the document again…'}</div>
      </div>
      <p className="hint-text">The report is not changed while this runs.</p>
      <div className="cta-row">
        <button type="button" className="btn" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </div>
  );
}
