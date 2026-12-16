import { useState } from 'react';
import { ApiError, deleteReport } from '../../api';

/**
 * "Discard this report" on the Classify and Review steps of a new upload (issue #558, UX review should-fix 8):
 * the person can give up on a report that was uploaded by mistake, or that is not worth keeping, without
 * finishing it first. It asks once, then deletes the draft with its scan, and intake starts over.
 */
export function DiscardNewReport({
  reportId,
  onDiscarded,
  disabled = false,
}: {
  reportId: string;
  onDiscarded: () => void;
  /** While the report is being saved or finalized, so the two cannot race. */
  disabled?: boolean;
}) {
  const [confirming, setConfirming] = useState(false);
  // After "Keep it" the focus goes back to the button that opened the question.
  const [keptIt, setKeptIt] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function discard() {
    setBusy(true);
    setError(null);
    try {
      await deleteReport(reportId);
      onDiscarded();
    } catch (e) {
      // Already gone (deleted elsewhere): it is discarded all the same.
      if (e instanceof ApiError && e.status === 404) {
        onDiscarded();
        return;
      }
      setError(e instanceof ApiError ? e.message : 'Could not discard this report.');
      setBusy(false);
    }
  }

  if (!confirming) {
    return (
      <div className="cta-row discard-new-report">
        <button type="button" className="btn small" onClick={() => setConfirming(true)} disabled={disabled} autoFocus={keptIt}>
          Discard this report
        </button>
      </div>
    );
  }
  return (
    <div className="banner banner-crit discard-new-report" role="alertdialog" aria-label="Discard this report">
      <div>
        Discard this report? The uploaded file and everything read from it are deleted. This cannot be undone.
        {error && <div role="alert">{error}</div>}
      </div>
      <button type="button" className="btn small danger solid" onClick={() => void discard()} disabled={busy || disabled}>
        {busy ? 'Discarding…' : 'Discard report'}
      </button>{' '}
      <button
        type="button"
        className="btn small"
        onClick={() => {
          setConfirming(false);
          setError(null);
          setKeptIt(true);
        }}
        disabled={busy}
        autoFocus
      >
        Keep it
      </button>
    </div>
  );
}
