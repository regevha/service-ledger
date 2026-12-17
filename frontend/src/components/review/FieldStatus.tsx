import './reviewFields.css';

export function FieldStatus({ flagged, checked, confidence, label, name, notes }: {
  flagged: boolean;
  checked: boolean;
  confidence?: number;
  label?: 'Check manually' | 'Placeholder';
  name: string;
  notes?: string | null;
}) {
  const score = label || confidence === undefined ? undefined : Math.round(confidence * 100);
  const status = checked ? 'Checked' : label ?? (flagged ? 'Needs review' : undefined);
  if (score === undefined && !status && !notes) return null;

  return (
    <details className="review-field-status" onBlur={event => {
      if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
    }} onKeyDown={(event) => {
      if (event.key === 'Escape' && event.currentTarget.open) {
        event.stopPropagation();
        event.currentTarget.open = false;
      }
    }}>
      <summary>
        <span className={`review-field-state${flagged ? ' is-pending' : checked ? ' is-checked' : ''}`}>
          {status}
          {score !== undefined && <span>{score}%<span className="sr-only"> confidence</span></span>}
          {!status && score === undefined && 'Details'}
        </span>
        <svg width="10" height="8" viewBox="0 0 10 8" fill="none" aria-hidden="true">
          <path d="m1 2 4 4 4-4" stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
        <span className="sr-only">, details for {name}</span>
      </summary>
      <div className="review-field-status-detail">
        {score !== undefined && <p>{score}% extraction confidence</p>}
        {checked && <p>Marked as checked.</p>}
        {!checked && flagged && <p>Check this value before submitting.</p>}
        {label === 'Placeholder' && <p>This is a placeholder value.</p>}
        {label === 'Check manually' && <p>This field is filled in by the reviewer.</p>}
        {notes && <p>{notes}</p>}
      </div>
    </details>
  );
}
