import { FieldStatus } from './FieldStatus';
import type { ReactNode } from 'react';
import { ConfidenceBadge } from '../ConfidenceBadge';
import { DateInput } from '../DateInput';

/** The "Service date" row at the top of the field list. */
export function ReportDateField({
  flagged: reportDateFlagged,
  readOnly,
  checked,
  confidence: reportDateConfidence,
  threshold: fieldConfidenceThreshold,
  placeholderValues,
  value: reportDate,
  onChange: onReportDateChange,
  onMarkChecked,
  advanceOnCheck,
  source,
  compact,
  confirmInBar,
}: {
  flagged: boolean;
  readOnly: boolean;
  checked: boolean;
  confidence: number | undefined;
  threshold: number;
  placeholderValues: boolean;
  value: string | null;
  onChange: (value: string | null) => void;
  onMarkChecked: () => void;
  advanceOnCheck: boolean;
  source?: ReactNode;
  compact?: boolean;
  confirmInBar?: boolean;
}) {
  return (
    <div
      className={`field ${reportDateFlagged ? 'pending' : 'ok'}`}
      data-field="report_date"
      tabIndex={-1}
      role="group"
      aria-labelledby="review-report-date-label"
    >
      <div className="field-top">
        <label className="field-label" id="review-report-date-label" htmlFor="review-report-date">
          Service date
        </label>
        {reportDateFlagged && !readOnly && <span className="sr-only">Needs checking.</span>}
        {compact ? (
          <FieldStatus name="Service date" flagged={reportDateFlagged} checked={checked}
            confidence={reportDateConfidence} label={placeholderValues ? 'Placeholder' : undefined} />
        ) : checked ? <span className="badge badge-good">Checked</span> : reportDateConfidence !== undefined && (
          <ConfidenceBadge
            confidence={reportDateConfidence}
            threshold={fieldConfidenceThreshold}
            label={placeholderValues ? 'placeholder' : undefined}
          />
        )}
      </div>
      {source}
      <fieldset className="review-fieldset" disabled={readOnly}>
        <DateInput id="review-report-date" value={reportDate ?? ''} onChange={(v) => onReportDateChange(v || null)} dayFirst />
      </fieldset>
      {reportDateFlagged && !readOnly && !confirmInBar && (
        <button
          type="button"
          className={`btn small mark-checked${compact ? ' review-field-check' : ''}`}
          aria-label="Mark as checked: Service date"
          aria-description={compact && advanceOnCheck ? 'Moves to the next field.' : undefined}
          onClick={() => onMarkChecked()}
        >
          {compact ? 'Check' : `Mark as checked${advanceOnCheck ? ' & next' : ''}`}
        </button>
      )}
    </div>
  );
}
