export type DraftProgress = {
  section: number;
  changeSection: (index: number) => void;
  status: 'initial' | 'saving' | 'saved' | 'failed';
  retry: () => void;
  finish: (checked: string[]) => void;
};

export function DraftActions({ draft, back, next, finish, confirm, pending, missed, review }: {
  draft: DraftProgress;
  back?: () => void;
  next?: () => void;
  finish?: () => void;
  confirm: boolean;
  pending: number;
  missed: boolean;
  review: () => void;
}) {
  const failed = draft.status === 'failed';
  const saving = draft.status === 'saving';
  return (
    <div className="review-actions draft-actions">
      {back && <button className="btn" onClick={back}>← Back</button>}
      {failed ? (
        <>
          <span role="alert">Not saved</span>
          <button className="btn" onClick={draft.retry}>Retry</button>
        </>
      ) : (
        <>
          <span role="status">{saving ? 'Saving…' : draft.status === 'saved' ? '✓ Saved' : ''}</span>
          {missed ? (
            <button className="btn" onClick={review}>Go to unchecked field</button>
          ) : next ? (
            <button className="btn primary" disabled={pending > 0} onClick={next}>{confirm ? 'Confirm & next →' : 'Next →'}</button>
          ) : (
            <button className="btn primary" disabled={pending > 0 || saving || !finish} onClick={finish}>Confirm &amp; finish</button>
          )}
        </>
      )}
    </div>
  );
}
