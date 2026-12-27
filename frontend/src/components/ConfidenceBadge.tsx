// A tiny shared component — used by IntakeFlow.tsx (both the
// classification-confirmation step and, via ReviewScreen, the field review
// step) and by ReviewScreen.tsx directly when a report's still-live
// extraction confidences are available. Pulled into its own file, the same
// way labels.ts pulls out label maps, so those call sites don't have to
// import it from one another.
//
// A percentage is only shown where a model produced it. Without an API key the
// numbers are fixed constants or hash-derived placeholders, not measurements,
// so the badge says what actually happened instead (`label`). The colour still
// follows the threshold, so a "not found" value is still flagged for review.
export function ConfidenceBadge({
  confidence,
  threshold,
  label,
  checked = false,
  unsure = false,
  needsReview = false,
}: {
  confidence: number;
  threshold: number;
  label?: string;
  // The person marked a low-confidence read as checked: the badge keeps the number but stops asking for review.
  checked?: boolean;
  // Accepted, though the model is not sure (an inferred field between its accept level and the threshold).
  unsure?: boolean;
  // Flagged whatever the number says (an inferred field the model returned no value for).
  needsReview?: boolean;
}) {
  const pct = Math.round(confidence * 100);
  if (unsure) return <span className="badge badge-warn">{label ?? `${pct}% confident · not sure`}</span>;
  const ok = confidence >= threshold && !needsReview;
  // One pattern everywhere: the percentage is always the model's confidence; a low one adds what to do.
  const text = ok ? `${pct}% confident` : checked ? `${pct}% confident · checked` : `${pct}% confident · review`;
  return (
    <span className={`badge ${ok || checked ? 'badge-good' : 'badge-warn'}`}>
      {label ?? text}
    </span>
  );
}

type Reader = 'model' | 'text_layer' | 'stub' | undefined;

// The wording for a classification badge. `fromTaskCode` is true when the
// report type came from the form's task code rather than a guess.
export function classificationLabel(reader: Reader, confidence: number, fromTaskCode = false): string | undefined {
  if (reader === 'text_layer') {
    if (confidence <= 0) return 'not found';
    return fromTaskCode ? 'from task code' : 'read from document text';
  }
  if (reader === 'stub') return 'sample value';
  return undefined;
}
