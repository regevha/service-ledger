import { useEffect, useRef, type RefObject } from 'react';

/**
 * Asks before a finalized report is reopened (back to in review) for changes. It opens in the page just above the
 * sticky action bar, so it scrolls itself to the middle of the window first (as the finalize prompt does) and then
 * focuses Reopen; focus alone scrolled it only to the window's bottom edge, under the bar (issue #538).
 */
export function EditConfirm({ onReopen, onClose, thenReread = false }: { onReopen: () => void; onClose: () => void; thenReread?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const reopenRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    ref.current?.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
    reopenRef.current?.focus({ preventScroll: true });
  }, []);
  return (
    <div
      className="banner banner-warn"
      id="edit-confirm"
      role="alertdialog"
      aria-label="Reopen a finalized report"
      ref={ref}
      onKeyDown={(e) => e.key === 'Escape' && onClose()}
    >
      <div>
        {thenReread ? 'Reopen this report to re-read it? ' : 'Reopen this report? '}It goes back to In review and leaves the finalized counts until you finalize it
        again.{thenReread ? ' Nothing else changes until you apply a new reading.' : ''}
      </div>
      <div className="banner-actions">
        <button type="button" className="btn small primary" ref={reopenRef} onClick={onReopen}>
          {thenReread ? 'Reopen and re-read' : 'Reopen'}
        </button>
        <button type="button" className="btn small" onClick={() => onClose()}>
          Cancel
        </button>
      </div>
    </div>
  );
}

/** Asks before finalizing a report that still has fields needing attention. */
export function FinalizeConfirm({
  flaggedCount, busy, confirmRef, onReview, onFinalizeAnyway, onClose,
}: {
  flaggedCount: number;
  busy: 'save' | 'finalize' | 'reopen' | null;
  confirmRef: RefObject<HTMLDivElement | null>;
  onReview: () => void;
  onFinalizeAnyway: () => void;
  onClose: () => void;
}) {
  return (
    <div
      className="banner banner-warn finalize-confirm"
      id="finalize-confirm"
      role="alertdialog"
      aria-label="Confirm finalize"
      ref={confirmRef}
      onKeyDown={(e) => {
        if (e.key === 'Escape') onClose();
      }}
    >
      <div>
        {flaggedCount} field{flaggedCount === 1 ? '' : 's'} still need{flaggedCount === 1 ? 's' : ''} attention.
        Finalize anyway? A finalized report goes into search, analytics and exports.
      </div>
      <button type="button" className="btn small" onClick={onReview}>
        Review them
      </button>{' '}
      <button type="button" className="btn small" onClick={onFinalizeAnyway} disabled={busy !== null}>
        Finalize anyway
      </button>
    </div>
  );
}
