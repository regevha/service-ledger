import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { deleteHeldFile, getHeldPreview, heldFileUrl, releaseHeldFile, type HeldFile } from '../../api/emailIntake';
import { ApiError } from '../../api/http';
import { showToast } from '../../toast';
import { ReceivedTime } from './SourceLine';

function PreviewPage({ file, page, zoom, onReady, onRetry }: {
  file: HeldFile;
  page: number;
  zoom: number;
  onReady: (key: string | null) => void;
  onRetry: () => void;
}) {
  const [preview, setPreview] = useState<{ url: string; key: string } | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let url: string | undefined;
    getHeldPreview(file.id, page, controller.signal).then(({ image, key }) => {
      if (controller.signal.aborted) return;
      url = URL.createObjectURL(image);
      setPreview({ url, key });
    }).catch(() => {
      if (!controller.signal.aborted) setFailed(true);
    });
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [file.id, page]);

  if (failed) return <div className="ei-held-preview-status" role="alert">
    <p>Could not load this page.</p>
    <button type="button" className="btn small" onClick={onRetry}>Retry preview</button>
  </div>;
  if (!preview) return <div className="ei-held-preview-status" role="status">Loading PDF preview…</div>;
  return <img className="ei-held-page" src={preview.url} alt={`Page ${page} of ${file.page_count ?? 1}`}
    style={{ width: `${zoom * 100}%`, height: `${zoom * 100}%` }}
    onLoad={() => onReady(preview.key)} onError={() => { onReady(null); setFailed(true); }} />;
}

export function HeldPdfReview({ file, fileName, onClose, onComplete, onUnavailable }: {
  file: HeldFile;
  fileName: string;
  onClose: () => void;
  onComplete: (reportId?: string) => void;
  onUnavailable: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const cancelDelete = useRef<HTMLButtonElement>(null);
  const deleteButton = useRef<HTMLButtonElement>(null);
  const errorFocus = useRef<HTMLParagraphElement>(null);
  const previewPane = useRef<HTMLDivElement>(null);
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState(1);
  const [attempt, setAttempt] = useState(0);
  const [previewKey, setPreviewKey] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busy, setBusy] = useState<'release' | 'delete' | null>(null);
  const [error, setError] = useState('');
  const pageCount = file.page_count ?? 1;

  useLayoutEffect(() => {
    const element = dialog.current;
    if (!element) return;
    element.showModal();
    title.current?.focus();
    return () => element.close();
  }, []);

  useLayoutEffect(() => {
    if (confirmDelete) cancelDelete.current?.focus();
  }, [confirmDelete]);

  function backToReview() {
    setConfirmDelete(false);
    setError('');
    requestAnimationFrame(() => deleteButton.current?.focus());
  }

  function changePage(next: number) {
    setPreviewKey(null);
    setPage(next);
    previewPane.current?.scrollTo(0, 0);
  }

  function retryPreview() {
    setPreviewKey(null);
    setAttempt((value) => value + 1);
  }

  async function decide(action: 'release' | 'delete') {
    if (busy || (action === 'release' && !previewKey)) return;
    setBusy(action);
    setError('');
    try {
      if (action === 'delete') {
        await deleteHeldFile(file.id);
        showToast('PDF deleted');
        onComplete();
      } else if (previewKey) {
        const result = await releaseHeldFile(file.id, previewKey);
        onComplete(result.report_id);
      }
    } catch (e) {
      if (e instanceof ApiError && (e.status === 404 || e.message === 'This file was already released or deleted.')) {
        onUnavailable();
      } else {
        setError(e instanceof ApiError && e.status === 409 ? e.message
          : action === 'delete' ? 'Could not delete the PDF. Try again.' : 'Could not create a draft. Try again.');
        requestAnimationFrame(() => errorFocus.current?.focus());
      }
    } finally {
      setBusy(null);
    }
  }

  return <dialog ref={dialog} className="ei-held-dialog" aria-labelledby="held-review-title"
    onCancel={(event) => { event.preventDefault(); if (!busy) { if (confirmDelete) backToReview(); else onClose(); } }}>
    <div className="ei-held-review">
      <div className="ei-held-review-controls">
        <header className="ei-held-review-header">
          <div>
            <h2 id="held-review-title" ref={title} tabIndex={-1} dir="auto">{fileName}</h2>
            <p className="ei-sub">
              {[file.sender_label, file.sender_address].filter(Boolean).join(' · ') || 'Allowed sender'} · <ReceivedTime value={file.received_at} />
            </p>
            <p className="ei-held-reason">{file.reason}</p>
          </div>
          <button type="button" className="btn small" disabled={!!busy} onClick={onClose}>Close</button>
        </header>
        <div className="ei-held-toolbar">
          {pageCount > 1 && <div className="ei-actions ei-held-page-picker" role="group" aria-label="PDF pages">
            <button className="btn small" type="button" aria-label="Previous page" disabled={page === 1 || !!busy || confirmDelete}
              onClick={() => changePage(page - 1)}>‹</button>
            <label>
              <span>Page</span>
              <select aria-label="Go to page" value={page} disabled={!!busy || confirmDelete}
                onChange={(event) => changePage(Number(event.currentTarget.value))}>
                {Array.from({ length: pageCount }, (_, index) => index + 1).map((number) =>
                  <option key={number} value={number}>{number}</option>)}
              </select>
            </label>
            <span>of {pageCount}</span>
            <button className="btn small" type="button" aria-label="Next page" disabled={page >= pageCount || !!busy || confirmDelete}
              onClick={() => changePage(page + 1)}>›</button>
          </div>}
          <div className="ei-actions" role="group" aria-label="PDF zoom">
            <button className="btn small" type="button" aria-label="Zoom out" disabled={zoom <= 1 || confirmDelete}
              onClick={() => setZoom(zoom - 0.5)}>−</button>
            <span aria-live="polite">{Math.round(zoom * 100)}%</span>
            <button className="btn small" type="button" aria-label="Zoom in" disabled={zoom >= 3 || confirmDelete}
              onClick={() => setZoom(zoom + 0.5)}>+</button>
          </div>
          <a className="btn small" href={heldFileUrl(file.id)} target="_blank" rel="noopener noreferrer">Open in browser</a>
        </div>
      </div>
      <div ref={previewPane} className="ei-held-preview" role="region" aria-label="PDF preview" tabIndex={0}>
        <PreviewPage key={`${page}:${attempt}`} file={file} page={page} zoom={zoom} onReady={setPreviewKey} onRetry={retryPreview} />
      </div>
      <footer className="ei-held-review-footer">
        {error && <p ref={errorFocus} tabIndex={-1} className="banner banner-crit" role="alert">{error}</p>}
        {confirmDelete ? <>
          <p id="held-delete-description">Delete this PDF from ServiceLedger? This cannot be undone.</p>
          <div className="ei-actions" role="group" aria-labelledby="held-delete-description">
            <button ref={cancelDelete} type="button" className="btn" disabled={!!busy} onClick={backToReview}>Cancel</button>
            <button type="button" className="btn danger solid" disabled={!!busy}
              onClick={() => void decide('delete')}>{busy === 'delete' ? 'Deleting…' : 'Confirm delete'}</button>
          </div>
        </> : <div className="ei-actions">
          <button ref={deleteButton} type="button" className="btn danger" disabled={!!busy}
            onClick={() => { setConfirmDelete(true); setError(''); }}>Delete PDF</button>
          <button type="button" className="btn primary" disabled={!previewKey || !!busy}
            onClick={() => void decide('release')}>{busy === 'release' ? 'Creating…' : 'Create draft'}</button>
        </div>}
      </footer>
    </div>
  </dialog>;
}
