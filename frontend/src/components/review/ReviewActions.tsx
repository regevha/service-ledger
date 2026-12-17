/** The buttons under the field list: Next, Save corrections, Edit, Cancel. */
export function ReviewActions({
  readOnly,
  flaggedCount,
  busy,
  confirmingEdit,
  onNext: goToNextFlagged,
  nextSection,
  onNextSection,
  onAskEdit,
  onCancelEdit,
  onSave,
}: {
  readOnly: boolean;
  flaggedCount: number;
  busy: 'save' | 'finalize' | null;
  confirmingEdit: boolean;
  onNext: () => void;
  nextSection?: string;
  onNextSection: () => void;
  onAskEdit?: () => void;
  onCancelEdit?: () => void;
  onSave: () => void;
}) {
  return (
    <div className="review-actions" aria-busy={busy !== null}>
      <div className="review-actions-status">
        {nextSection ? (
          <button type="button" className="btn small review-section-next" onClick={onNextSection}
            aria-label={`Continue to ${nextSection}`}>Next →</button>
        ) : readOnly ? (
          <span>Finalized. Press Edit to change it.</span>
        ) : flaggedCount > 0 ? (
          <>
            <span className="review-actions-count">
              {flaggedCount} field{flaggedCount === 1 ? '' : 's'} need{flaggedCount === 1 ? 's' : ''} attention
            </span>
            <button
              type="button"
              className="btn small"
              onClick={goToNextFlagged}
              title={`${flaggedCount} field${flaggedCount === 1 ? '' : 's'} need${flaggedCount === 1 ? 's' : ''} attention`}
            >
              <span className="next-long">Next ↓</span>
              <span className="next-short" aria-hidden="true">
                {flaggedCount} ↓
              </span>
            </button>
          </>
        ) : null}
      </div>
      <div className="review-actions-buttons">
        {readOnly ? (
          onAskEdit && (
            <button className="btn" onClick={onAskEdit} aria-expanded={confirmingEdit}>
              Edit
            </button>
          )
        ) : (
          <>
            {onCancelEdit && (
              <button className="btn review-cancel-edit" onClick={onCancelEdit} disabled={busy !== null}>
                Cancel
              </button>
            )}
            <button className="btn" onClick={onSave} disabled={busy !== null}>
              {busy === 'save' ? 'Saving…' : 'Save corrections'}
            </button>
          </>
        )}
      </div>
    </div>
  );
}
