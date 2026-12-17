import { useCallback, useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react';
import { ApiError, getReport } from '../api';
import { UploadGrouping } from './UploadGrouping';
import { ReportPicker } from './ReportPicker';
import { chooseIntakeRoute, isHtmlFile, isPhoto, isSupportedFile } from '../uploadFiles';
import { runItem } from '../batchRun';
import { STATE_LABEL, WORKING_STATES, runPool, summarize, type BatchItem } from '../batchState';
import { REPORT_TYPE_LABEL } from '../labels';
import './batchIntake.css';

// How many files are read at once. The reading itself is queued on the server's worker; a few in flight keeps
// the list moving without piling a whole folder of jobs onto it.
const LIMIT = 2;
const MAX_FILES = 30;

const iconPaths = {
  add: 'M12 5v14M5 12h14',
  file: 'M7 3h7l5 5v13H7zM14 3v5h5M10 13h6m-6 4h6',
  photo: 'M3 5h18v14H3zM4 17l5-4 3 2 4-5 4 4M8 9h1',
  read: 'M9 3H5a2 2 0 0 0-2 2v4m12-6h4a2 2 0 0 1 2 2v4M3 15v4a2 2 0 0 0 2 2h4m12-6v4a2 2 0 0 1-2 2h-4M7 12h10',
  remove: 'm6 6 12 12M18 6 6 18',
  retry: 'M3 12a9 9 0 1 1 3 7m-3-7V6m0 6h6',
  upload: 'M12 16V4m-5 5 5-5 5 5M4 15v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4',
};

function QueueIcon({ name }: { name: keyof typeof iconPaths }) {
  return (
    <svg className="upload-queue-icon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={iconPaths[name]} />
    </svg>
  );
}

/**
 * Several files at once: drop them, watch each go through upload, language check, identifying and reading, and
 * check each on the normal report screen. A file is approved there, not here: this screen only shows where each
 * one stands and takes the person to the next one to check.
 */
export function BatchIntake({
  active,
  items,
  setItems,
  incoming,
  onIncomingHandled,
  onGroupingChange,
  onOpenReport,
  onResume,
}: {
  /** Whether this screen is the one showing. It stays mounted while the person checks a report, so the list is kept. */
  active: boolean;
  items: BatchItem[];
  setItems: Dispatch<SetStateAction<BatchItem[]>>;
  /** File selections handed over from Home and New report, in arrival order. */
  incoming: { files: File[]; nonce: number }[];
  onIncomingHandled: (nonce: number) => void;
  onGroupingChange: (count: number) => void;
  onOpenReport: (reportId: string) => void;
  onResume: (reportId: string) => void;
}) {
  const [grouping, setGrouping] = useState<{ id: number; files: File[]; replace: number[] } | null>(null);
  function closeGrouping() {
    onGroupingChange(0);
    setGrouping(null);
  }
  const [running, setRunning] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const abort = useRef<AbortController | null>(null);
  const nextId = useRef(Math.max(0, ...items.map(item => item.id)) + 1);
  const nextGroupingId = useRef(1);
  const itemsRef = useRef<BatchItem[]>([]);
  useEffect(() => {
    itemsRef.current = items;
  }, [items]);

  const canAdd = !running && !grouping;
  const allApproved = items.length > 0 && items.every(item => item.state === 'approved');
  const room = allApproved ? MAX_FILES : MAX_FILES - items.length;

  const handledNonce = useRef(0);
  useEffect(() => {
    const request = incoming.find(({ nonce }) => nonce > handledNonce.current);
    if (!active || !canAdd || !request) return;
    handledNonce.current = request.nonce;
    selectFiles(request.files, true);
    onIncomingHandled(request.nonce);
  });

  const patch = useCallback((id: number, change: Partial<BatchItem>) => {
    setItems((current) => current.map((i) => (i.id === id ? { ...i, ...change } : i)));
  }, [setItems]);

  function showProblem(message: string | null, retain: boolean) {
    setProblem((previous) => retain && previous ? [previous, message].filter(Boolean).join(' ') : message);
  }

  function selectFiles(list: FileList | File[], retainProblem = false) {
    const supplied = Array.from(list);
    const files = supplied.filter(isSupportedFile);
    const route = chooseIntakeRoute(supplied);
    if (route.kind === 'problem') {
      showProblem(route.message, retainProblem);
      return;
    }
    if (route.kind === 'group') {
      if (files.length > MAX_FILES) {
        showProblem(`Choose up to ${MAX_FILES} files at a time.`, retainProblem);
        return;
      }
      const skipped = supplied.length - files.length;
      showProblem(skipped ? `${skipped} unsupported ${skipped === 1 ? 'file was' : 'files were'} left out.` : null, retainProblem);
      onGroupingChange(files.length);
      setGrouping({ id: nextGroupingId.current++, files, replace: [] });
    } else {
      add(supplied, [], retainProblem);
    }
  }

  function add(list: FileList | File[], replace: number[], retainProblem: boolean) {
    const files = Array.from(list);
    const accepted = files.filter(isSupportedFile);
    const skipped = files.length - accepted.length;
    const taken = accepted.slice(0, room + replace.length);
    const notes: string[] = [];
    if (skipped > 0) notes.push(`${skipped} unsupported ${skipped === 1 ? 'file was' : 'files were'} left out.`);
    if (accepted.length > taken.length) notes.push(`The queue holds ${MAX_FILES} reports. ${accepted.length - taken.length} could not be added.`);
    showProblem(notes.length ? notes.join(' ') : null, retainProblem);
    if (!taken.length) return [];
    const added = taken.map((file) => ({ id: nextId.current++, file, state: 'queued' as const }));
    setItems((current) => [
      ...current.filter((item) => !allApproved && !replace.includes(item.id)),
      ...added,
    ]);
    return added;
  }

  async function start(only?: BatchItem[]) {
    const queue = only ?? itemsRef.current.filter((i) => i.state === 'queued');
    if (queue.length === 0 || abort.current || (grouping && !only)) return;
    const controller = new AbortController();
    abort.current = controller;
    setRunning(true);
    try {
      await runPool(queue, LIMIT, async (item) => {
        if (controller.signal.aborted) {
          patch(item.id, { state: 'failed', message: 'Stopped before it started.' });
          return;
        }
        if (!item.file) return;
        await runItem(item.file, (change) => patch(item.id, change), controller.signal);
      });
    } finally {
      abort.current = null;
      setRunning(false);
    }
  }

  function retry(item: BatchItem) {
    patch(item.id, { state: 'queued', message: undefined, existingReportId: undefined, instrument: undefined, reportType: undefined });
    void start([{ ...item, state: 'queued' }]);
  }

  function remove(id: number) {
    setItems((current) => current.filter((i) => i.id !== id));
  }

  const localFiles = !!grouping || incoming.length > 0 || items.some(i =>
    i.file && (i.state === 'queued' || i.state === 'uploading' || i.state === 'failed'));
  useEffect(() => {
    if (!localFiles) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = true; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [localFiles]);

  // Reconcile reports changed while the queue was hidden.
  useEffect(() => {
    if (!active) return;
    const waiting = itemsRef.current.filter((i) => (i.state === 'ready' || i.state === 'attention') && i.reportId);
    if (waiting.length === 0) return;
    const controller = new AbortController();
    void Promise.all(
      waiting.map((i) =>
        getReport(i.reportId as string, controller.signal)
          .then((r) => ({ id: i.id, status: r.status, filename: r.attachments[0]?.original_filename }))
          .catch(error => {
            if (!controller.signal.aborted && error instanceof ApiError && error.status === 404) {
              patch(i.id, { state: 'failed', reportId: undefined, resume: undefined, message: 'Report unavailable. Select the file again.' });
            }
            return null;
          })
      )
    ).then((results) => {
      if (controller.signal.aborted) return;
      for (const r of results) {
        if (r && !r.filename && itemsRef.current.find(item => item.id === r.id)?.resume === 'interrupted') {
          patch(r.id, { state: 'failed', reportId: undefined, resume: undefined, message: 'Upload interrupted. Select the file again.' });
        }
        if (r?.filename) patch(r.id, { filename: r.filename });
        if (r?.status === 'finalized') patch(r.id, { state: 'approved', resume: undefined, message: undefined });
        if (r?.status === 'extracted' || r?.status === 'in_review') patch(r.id, { state: 'ready', resume: undefined, message: undefined });
      }
    });
    return () => {
      controller.abort();
    };
  }, [active, patch]);

  const counts = summarize(items);
  const waiting = items.filter((item) => item.state === 'queued');
  const nextReportId = items.find((item) => item.state === 'ready' && item.reportId)?.reportId;
  const duplicateCount = items.filter((item) => item.state === 'duplicate').length;
  const attentionCount = counts.stopped - duplicateCount;
  const readingCount = counts.working - waiting.length;
  const pendingFiles = incoming.reduce((count, request) => count + request.files.length, 0);

  return (
    <div className="section intake-upload upload-queue" data-testid="batch-screen">
      {!grouping && <h2 className="intake-heading">New report</h2>}
      {!grouping && active && !running && <ReportPicker location="batch" onChoose={files => selectFiles(files)} />}
      {!canAdd && pendingFiles > 0 && (
        <div className="upload-queue-detail" role="status">
          {pendingFiles} {pendingFiles === 1 ? 'file' : 'files'} waiting to be added.
        </div>
      )}
      {problem && (
        <div className="banner banner-warn" role="status">
          {problem}
        </div>
      )}

      {grouping && (
        <UploadGrouping
          key={grouping.id}
          files={grouping.files}
          queueCapacity={room + grouping.replace.length}
          onCancel={closeGrouping}
          onConfirm={(ready) => {
            const added = add(ready, grouping.replace, true);
            closeGrouping();
            void start(added);
          }}
        />
      )}
      {!grouping && items.length > 0 && !allApproved && (
        <section className="upload-queue-reports" aria-label="Reports in this upload">
          <div className="upload-queue-summary">
            <div className="upload-queue-counts" data-testid="batch-counts" role="status">
              <strong>{counts.total} {counts.total === 1 ? 'report' : 'reports'}</strong>
              {waiting.length > 0 && waiting.length < counts.total && <span>{waiting.length} waiting</span>}
              {readingCount > 0 && <span>{readingCount} processing</span>}
              {counts.ready > 0 && <span>{counts.ready} ready for review</span>}
              {counts.approved > 0 && <span>{counts.approved} finalized</span>}
              {attentionCount > 0 && <span className="upload-queue-warning">{attentionCount} {attentionCount === 1 ? 'needs' : 'need'} attention</span>}
              {duplicateCount > 0 && <span>{duplicateCount} already on file</span>}
            </div>
            {running && <progress className="upload-queue-progress" aria-label="Reports processed" value={counts.total - counts.working} max={counts.total} />}
            <div className="upload-queue-controls">
              {canAdd && waiting.length > 0 && (
                <>
                  {waiting.every(item => item.file && !isHtmlFile(item.file)) && <button type="button" className="btn" onClick={() => {
                    setGrouping({ id: nextGroupingId.current++, files: waiting.flatMap(item => item.file ?? []), replace: waiting.map((item) => item.id) });
                  }}>Arrange pages</button>}
                  <button type="button" className="btn primary" data-testid="batch-start" onClick={() => void start()}>
                    <QueueIcon name="upload" /> Upload {waiting.length} {waiting.length === 1 ? 'report' : 'reports'}
                  </button>
                </>
              )}
              {running && (
                <button type="button" className="btn" data-testid="batch-stop" onClick={() => abort.current?.abort()}>
                  Stop processing
                </button>
              )}
              {nextReportId && counts.ready > 1 && (
                <button type="button" className={`btn${canAdd && waiting.length > 0 ? '' : ' primary'}`} data-testid="batch-next" onClick={() => onOpenReport(nextReportId)}>
                  Review next report
                </button>
              )}
            </div>
          </div>

          <ul className="upload-queue-list" data-testid="batch-list">
            {items.map((item) => {
              const { reportId, existingReportId, state } = item;
              const filename = item.file?.name ?? item.filename ?? `Report ${item.id}`;
              const reportType = item.reportType && (REPORT_TYPE_LABEL[item.reportType as keyof typeof REPORT_TYPE_LABEL] ?? item.reportType);
              const detail = item.message ?? [item.instrument, reportType].filter(Boolean).join(' · ');
              const removable = state === 'queued' || state === 'failed' || state === 'duplicate' || (state === 'attention' && !reportId);

              return (
                <li key={item.id} className="upload-queue-row" data-testid="batch-row" data-state={state}>
                  <span className="upload-queue-file-icon"><QueueIcon name={item.file && isPhoto(item.file) ? 'photo' : 'file'} /></span>
                  <div className="upload-queue-file">
                    <strong>{filename}</strong>
                    <span className={`upload-queue-state${WORKING_STATES.includes(state) ? ' working' : ''}`} data-testid="batch-state">{STATE_LABEL[state]}</span>
                    {detail && <span className="upload-queue-detail">{detail}</span>}
                  </div>
                  <div className="upload-queue-row-actions">
                    {state === 'ready' && reportId && (
                      <button type="button" className="btn" data-testid={counts.ready === 1 ? 'batch-next' : undefined} onClick={() => onOpenReport(reportId)}>
                        <QueueIcon name="read" /> Review
                      </button>
                    )}
                    {state === 'attention' && reportId && (
                      <button type="button" className="btn" onClick={() => onResume(reportId)}>
                        {item.resume === 'translation' ? 'Review translation' : item.resume === 'interrupted' ? 'Resume' : 'Confirm details'}
                      </button>
                    )}
                    {state === 'approved' && reportId && (
                      <button type="button" className="btn" onClick={() => onOpenReport(reportId)}>Open</button>
                    )}
                    {state === 'duplicate' && existingReportId && (
                      <button type="button" className="btn" onClick={() => onOpenReport(existingReportId)}>Open existing report</button>
                    )}
                    {state === 'failed' && item.file && (
                      <button type="button" className="btn" disabled={!canAdd} onClick={() => retry(item)}>
                        <QueueIcon name="retry" /> Try again
                      </button>
                    )}
                    {removable && (
                      <button type="button" className="btn upload-queue-remove" aria-label={`Remove ${filename}`} title={`Remove ${filename}`} disabled={!canAdd} onClick={() => remove(item.id)}>
                        <QueueIcon name="remove" />
                      </button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        </section>
      )}
    </div>
  );
}
