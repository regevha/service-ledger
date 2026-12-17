import { FieldStatus } from './FieldStatus';
import type { ReactNode } from 'react';
import { ConfidenceBadge } from '../ConfidenceBadge';
import { FieldControl, FieldLabelContext } from '../FieldEditor';
import { fieldLabel } from '../../fieldLabels';
import type { ReportTemplate } from '../../api';

/** One field of the report: label, confidence or "suggested" badge, mark-as-checked button and its editor. */
export function ReviewField({
  field,
  index: i,
  confidence,
  flagged,
  readOnly,
  checked,
  isPersonField,
  threshold: fieldConfidenceThreshold,
  placeholderValues,
  value,
  onChange,
  onMarkChecked,
  advanceOnCheck,
  source,
  compact,
  confirmInBar,
}: {
  field: ReportTemplate['field_schema']['fields'][number];
  index: number;
  confidence: number | undefined;
  flagged: boolean;
  readOnly: boolean;
  checked: boolean;
  isPersonField: boolean;
  threshold: number;
  placeholderValues: boolean;
  value: unknown;
  onChange: (value: unknown) => void;
  onMarkChecked: () => void;
  advanceOnCheck: boolean;
  source?: ReactNode;
  compact?: boolean;
  confirmInBar?: boolean;
}) {
  const emptyComponents = (field.name === 'components_replaced' || field.name === 'parts_replaced') &&
    field.type === 'object[]' && (!Array.isArray(value) || value.length === 0);
  return (
    <div
      className={`field ${flagged ? 'pending' : 'ok'}`}
      data-field={field.name}
      tabIndex={-1}
      role="group"
      aria-labelledby={`review-field-${i}-label`}
    >
      <div className="field-top">
        <span className="field-label" id={`review-field-${i}-label`}>
          {!compact && <span className="badge-mini" style={{ background: flagged ? 'var(--flag)' : 'var(--good)' }}>
            {i + 1}
          </span>}
          {fieldLabel(field.name, field.unit)}
          {field.unit && <span className="field-unit"> ({field.unit})</span>}
        </span>
        {flagged && !readOnly && <span className="sr-only">Needs checking.</span>}
        {compact ? (
          <FieldStatus name={fieldLabel(field.name, field.unit)} flagged={flagged} checked={checked}
            confidence={confidence} label={isPersonField && !readOnly ? 'Check manually' : placeholderValues ? 'Placeholder' : undefined}
            notes={field.notes} />
        ) : isPersonField && !readOnly ? (
          <span className={`badge ${flagged ? 'badge-warn' : 'badge-good'}`} data-testid="person-field-badge">
            {checked ? 'checked' : 'suggested, check it'}
          </span>
        ) : checked ? <span className="badge badge-good">Checked</span> : (
          confidence !== undefined && (
            <ConfidenceBadge
              confidence={confidence}
              threshold={fieldConfidenceThreshold}
              label={placeholderValues ? 'placeholder' : undefined}
            />
          )
        )}
      </div>
      {source}
      <fieldset className="review-fieldset" disabled={readOnly}>
        <FieldLabelContext.Provider value={fieldLabel(field.name, field.unit)}>
          <FieldControl field={field} value={value} onChange={onChange} />
        </FieldLabelContext.Provider>
      </fieldset>
      {flagged && !readOnly && emptyComponents && (
        <p className="field-note">Check the original before confirming that no components were replaced.</p>
      )}
      {!compact && field.notes && (
        <details className="review-field-note">
          <summary>Field details</summary>
          <div className="field-note">{field.notes}</div>
        </details>
      )}
      {flagged && !readOnly && !confirmInBar && (
        <button
          type="button"
          className={`btn small mark-checked${compact ? ' review-field-check' : ''}`}
          aria-label={`Mark as checked: ${fieldLabel(field.name, field.unit)}`}
          aria-description={compact && advanceOnCheck ? 'Moves to the next field.' : undefined}
          onClick={() => onMarkChecked()}
        >
          {emptyComponents ? 'Confirm no components replaced' : compact ? 'Check' : `Mark as checked${advanceOnCheck ? ' & next' : ''}`}
        </button>
      )}
    </div>
  );
}
