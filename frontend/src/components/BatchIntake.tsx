import { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { getReport } from '../api';
import { runItem } from '../batchRun';
import { STATE_LABEL, WORKING_STATES, runPool, stateForReportStatus, summarize, type BatchItem } from '../batchState';
import { REPORT_TYPE_LABEL } from '../labels';

// How many files are read at once. The reading itself is queued on the server's worker; a few in flight keeps
// the list moving without piling a whole folder of jobs onto it.
const LIMIT = 2;
const MAX_FILES = 30;

/**
 * Several files at once: drop them, watch each go through upload, language check, identifying and reading, and
 * check each on the normal report screen. A file is approved there, not here: this screen only shows where each
 * one stands and takes the person to the next one to check.
 */
export function BatchIntake({
  host,
  active,
  incoming,
  onOpenReport,
  onHasItems,
  technician,
  reviewHost,
  reviewFooterHost,
  onManualReview,
  manualResult,
  reviewReportId,
  finalizedReportId,
  onBackToUpload,
}: {
  host: HTMLDivElement | null;
  /** Visible inside intake, or retained while the user checks an individual report. */
  active: boolean;
  /** Files handed over from Home. Each new nonce adds its files to the bounded read queue. */
  incoming?: { files: File[]; nonce: number } | null;
  onOpenReport: (reportId: string) => void;
  onHasItems: (hasItems: boolean) => void;
  technician: string;
  reviewHost?: HTMLDivElement | null;
  reviewFooterHost?: HTMLDivElement | null;
  onManualReview?: (id: number, file: File) => void;
  manualResult?: { itemId: number; reportId: string } | null;
  reviewReportId?: string;
  finalizedReportId?: string | null;
  onBackToUpload?: () => void;
}) {
  const [items, setItems] = useState<BatchItem[]>([]);
  const [running, setRunning] = useState(false);
  const [paused, setPaused] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const abort = useRef<AbortController | null>(null);
  const nextId = useRef(1);
  const itemsRef = useRef<BatchItem[]>([]);
  useEffect(() => {
    itemsRef.current = items;
  }, [items]);

  useEffect(() => onHasItems(items.length > 0), [items.length, onHasItems]);

  // The common intake picker provides each accepted selection exactly once.
  const handledNonce = useRef(0);
  useEffect(() => {
    if (incoming && incoming.nonce !== handledNonce.current) {
      handledNonce.current = incoming.nonce;
      add(incoming.files);
    }
  });

  const patch = useCallback((id: number, change: Partial<BatchItem>) => {
    setItems((current) => current.map((i) => (i.id === id ? { ...i, ...change } : i)));
  }, []);

  function add(list: FileList | File[]) {
    const files = Array.from(list);
    const accepted = files;
    const room = MAX_FILES - items.length;
    const taken = accepted.slice(0, Math.max(room, 0));
    const notes: string[] = [];
    if (accepted.length > taken.length) notes.push(`This upload queue holds ${MAX_FILES} files; the rest were left out.`);
    setProblem(notes.length > 0 ? notes.join(' ') : null);
    setItems((current) => [...current, ...taken.map((file) => ({ id: nextId.current++, file, state: 'queued' as const }))]);
  }

  const start = useCallback(async (only?: BatchItem[]) => {
    if (abort.current) return;
    const queue = only ?? itemsRef.current.filter(i => i.state === 'queued');
    if (queue.length === 0) return;
    const controller = new AbortController();
    abort.current = controller;
    setRunning(true);
    try {
      await runPool(queue, LIMIT, async item => {
        if (controller.signal.aborted) {
          patch(item.id, { state: 'failed', message: 'Stopped before it started.' });
          return;
        }
        // An item waiting for a pool slot can be removed without sending it.
        if (!itemsRef.current.some(current => current.id === item.id)) return;
        await runItem(item.file, technician.trim() || null, change => patch(item.id, change), controller.signal);
      });
    } finally {
      abort.current = null;
      setRunning(false);
    }
  }, [patch, technician]);

  const hasQueued = items.some(item => item.state === 'queued');
  useEffect(() => {
    if (!running && !paused && hasQueued) void start();
  }, [hasQueued, paused, running, start]);

  function retry(item: BatchItem) {
    patch(item.id, { state: 'queued', message: undefined, existingReportId: undefined });
    void start([{ ...item, state: 'queued' }]);
  }

  function remove(id: number) {
    setItems((current) => current.filter((i) => i.id !== id));
  }

  // Back from checking a report: the ones finalized there show as approved.
  useEffect(() => {
    if (!active) return;
    const waiting = itemsRef.current.filter((i) => i.state === 'ready' && i.reportId);
    if (waiting.length === 0) return;
    let live = true;
    void Promise.all(
      waiting.map((i) =>
        getReport(i.reportId as string)
          .then((r) => ({ id: i.id, state: stateForReportStatus(r.status) }))
          .catch(() => null)
      )
    ).then((results) => {
      if (!live) return;
      for (const r of results) if (r && r.state === 'approved') patch(r.id, { state: 'approved' });
    });
    return () => {
      live = false;
    };
  }, [active, patch]);

  useEffect(() => {
    if (finalizedReportId) {
      setItems(current => current.map(item =>
        item.state === 'ready' && item.reportId === finalizedReportId ? { ...item, state: 'approved' } : item
      ));
    }
  }, [finalizedReportId]);

  useEffect(() => {
    if (manualResult) {
      patch(manualResult.itemId, { state: 'approved', reportId: manualResult.reportId, canReviewManually: false, message: undefined });
    }
  }, [manualResult, patch]);

  const counts = summarize(items);
  const reportIndex = reviewReportId ? items.findIndex(item => item.reportId === reviewReportId) : -1;
  const selected = items[reportIndex];
  const nextFromReport = selected?.state === 'approved'
    ? [...items.slice(reportIndex + 1), ...items.slice(0, reportIndex)].find(item => item.state === 'ready' && item.reportId)
    : undefined;
  const queuedCount = items.filter(item => item.state === 'queued').length;
  const readingCount = items.filter(item => WORKING_STATES.includes(item.state)).length;
  const duplicateCount = items.filter(item => item.state === 'duplicate').length;
  const attentionCount = items.filter(item => item.state === 'attention' || item.state === 'failed').length;
  const finished = counts.approved > 0 && counts.approved + duplicateCount === counts.total;
  const review = reviewHost && selected && createPortal(
    <nav className="batch-bar" aria-label="Upload review" style={{ marginBlockEnd: '.75rem' }} data-testid="batch-review-progress">
      <div className="batch-counts" aria-live="polite">
        <strong>{finished ? 'Upload complete' : <>{items.every(item => item.reportId) ? 'Report' : 'File'} {reportIndex + 1} of {counts.total}</>}</strong>
        <span>{counts.approved} approved</span>
        {counts.ready > 0 && <span>{counts.ready} ready to review</span>}
        {readingCount > 0 && <span>{readingCount} processing</span>}
        {queuedCount > 0 && <span>{queuedCount} not started</span>}
        {duplicateCount > 0 && <span>{duplicateCount} already on file</span>}
        {attentionCount > 0 && <span className="batch-flag">{attentionCount} need attention</span>}
      </div>
      {onBackToUpload && <button type="button" className="btn small" onClick={onBackToUpload}>View upload summary</button>}
    </nav>,
    reviewHost,
  );
  const next = reviewFooterHost && selected?.state === 'approved' && createPortal(
    nextFromReport?.reportId
      ? <button type="button" className="btn primary" autoFocus={finalizedReportId === selected.reportId}
          onClick={() => onOpenReport(nextFromReport.reportId as string)}>Review next report</button>
      : onBackToUpload && <button type="button" className="btn primary" autoFocus={finalizedReportId === selected.reportId}
          onClick={onBackToUpload}>{finished ? 'Back to upload summary' : 'View pending files'}</button>,
    reviewFooterHost,
  );
  const nextToCheck = items.find((i) => i.state === 'ready' && i.reportId);
  const canResume = paused && !running && hasQueued;

  if (!host || items.length === 0) return <>{review}{next}</>;
  return <>{review}{next}{createPortal(
    <section className="batch batch-inline" aria-labelledby="batch-inline-title" data-testid="batch-screen">
      <h3 id="batch-inline-title">Reports in this upload</h3>
      <p className="batch-sub">Files begin reading automatically. Refresh clears this queue, not uploaded reports.</p>
      {problem && (
        <div className="banner banner-warn" role="status">
          {problem}
        </div>
      )}

      {items.length > 0 && (
        <>
          <div className="batch-bar">
            <div className="batch-counts" data-testid="batch-counts" aria-live="polite">
              <span>{counts.total} files</span>{readingCount > 0 && <span>{readingCount} processing</span>}{queuedCount > 0 && <span>{queuedCount} queued</span>}
              <span>{counts.ready} ready to review</span>
              <span>{counts.approved} approved</span>
              {duplicateCount > 0 && <span>{duplicateCount} already on file</span>}
              {attentionCount > 0 && <span className="batch-flag">{attentionCount} need attention</span>}
            </div>
            <div className="batch-actions">
              {!running && items.some((item) => item.state === 'approved') && (
                <button type="button" className="btn" onClick={() => setItems((current) => current.filter((item) => item.state !== 'approved'))}>
                  Clear approved
                </button>
              )}
              {canResume && (
                <button type="button" className={nextToCheck ? "btn" : "btn primary"} data-testid="batch-start" onClick={() => setPaused(false)}>
                  Resume reading
                </button>
              )}
              {running && (
                <button type="button" className="btn" data-testid="batch-stop" onClick={() => { setPaused(true); abort.current?.abort(); }}>
                  Stop reading
                </button>
              )}
              {nextToCheck && (
                <button type="button" className="btn primary" data-testid="batch-next" onClick={() => onOpenReport(nextToCheck.reportId as string)}>
                  Review next
                </button>
              )}
            </div>
          </div>

          <ul className="batch-list" data-testid="batch-list">
            {items.map((item) => (
              <li key={item.id} className={`batch-row state-${item.state}`} data-testid="batch-row" data-state={item.state}>
                <div className="batch-file">
                  <span className="batch-name">{item.file.name}</span>
                  <span className="batch-detail">
                    {item.message ??
                      ([item.instrument, item.reportType ? (REPORT_TYPE_LABEL[item.reportType as keyof typeof REPORT_TYPE_LABEL] ?? item.reportType) : null].filter(Boolean).join(' · ') ||
                        `${Math.max(1, Math.round(item.file.size / 1024))} KB`)}
                  </span>
                </div>
                <span className={`batch-state${WORKING_STATES.includes(item.state) ? ' working' : ''}`} data-testid="batch-state">
                  {STATE_LABEL[item.state]}
                </span>
                <div className="batch-row-actions">
                  {item.state === 'ready' && item.reportId && (
                    <button type="button" className="btn small primary" onClick={() => onOpenReport(item.reportId as string)}>
                      Review
                    </button>
                  )}
                  {item.state === 'approved' && item.reportId && (
                    <button type="button" className="btn small" onClick={() => onOpenReport(item.reportId as string)}>
                      Open
                    </button>
                  )}
                  {item.state === 'duplicate' && item.existingReportId && (
                    <button type="button" className="btn small" onClick={() => onOpenReport(item.existingReportId as string)}>
                      Open it
                    </button>
                  )}
                  {item.state === 'attention' && item.canReviewManually && onManualReview && (
                    <button type="button" className="btn small primary" onClick={() => onManualReview(item.id, item.file)}>
                      Review this file manually
                    </button>
                  )}
                  {item.state === 'failed' && (
                    <button type="button" className="btn small" onClick={() => retry(item)} disabled={running}>
                      Try again
                    </button>
                  )}
                  {(item.state === 'queued' || item.state === 'failed' || item.state === 'attention' || item.state === 'duplicate') && (
                    <button type="button" className="btn small" aria-label={`Remove ${item.file.name}`} onClick={() => remove(item.id)}>
                      Remove
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>,
    host,
  )}</>;
}
