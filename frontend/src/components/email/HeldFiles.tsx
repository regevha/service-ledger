import { useRef, useState, type MouseEvent } from 'react';
import { useAsyncEffect } from '../../hooks/useAsyncEffect';
import { listHeldFiles, type HeldFile } from '../../api/emailIntake';
import { showToast } from '../../toast';
import { ReceivedTime } from './SourceLine';
import { HeldPdfReview } from './HeldPdfReview';

function heldFileName(file: HeldFile) {
  return file.original_filename || `Attachment ${file.position}`;
}

function fileSize(bytes: number) {
  return bytes < 1024 * 1024 ? `${Math.round(bytes / 1024)} KB` : `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function HeldFiles({ onCount, refresh }: { onCount: (count: number) => void; refresh: number }) {
  const [rows, setRows] = useState<HeldFile[]>([]);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  const [selected, setSelected] = useState<HeldFile | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const trigger = useRef<HTMLButtonElement | null>(null);
  const { loading } = useAsyncEffect(async (isCancelled) => {
    try {
      const items = await listHeldFiles();
      if (!isCancelled()) { setRows(items); onCount(items.length); }
    } catch {
      if (!isCancelled()) setError('Could not load the held files. Try again.');
    }
  }, [retry, onCount, refresh], 'Could not load the held files.');

  function openReview(row: HeldFile, event: MouseEvent<HTMLButtonElement>) {
    trigger.current = event.currentTarget;
    setSelected(row);
  }

  function closeReview() {
    setSelected(null);
    requestAnimationFrame(() => {
      if (trigger.current?.isConnected) trigger.current.focus();
      else heading.current?.focus();
    });
  }

  function finishReview(row: HeldFile, reportId?: string) {
    const remaining = rows.filter((item) => item.id !== row.id);
    setRows(remaining);
    onCount(remaining.length);
    setSelected(null);
    if (reportId) {
      showToast('Draft created');
      window.location.hash = `#/reports/${reportId}`;
    } else {
      requestAnimationFrame(() => heading.current?.focus());
    }
  }

  function refreshUnavailable(row: HeldFile) {
    finishReview(row);
    setError('This PDF was already handled. The queue was refreshed.');
    setRetry((value) => value + 1);
  }

  return <>
    <header className="ei-panel-heading">
      <h2 ref={heading} tabIndex={-1}>PDFs to review</h2>
    </header>
    {error && <div className="banner banner-crit" role="alert">
      {error} <button type="button" className="btn small" onClick={() => { setError(''); setRetry((value) => value + 1); }}>Refresh</button>
    </div>}
    {loading && <p role="status">Loading held files…</p>}
    {!loading && !rows.length && !error && <p className="hint-text">Nothing to check.</p>}
    {!!rows.length && <ul className="ei-held-list" aria-label="Held PDFs">
      {rows.map((row) => <li key={row.id} className="ei-held-row">
        <div className="ei-held-file">
          <strong dir="auto">{heldFileName(row)}</strong>
          <span className="ei-sub">
            {[row.sender_label, row.sender_address].filter(Boolean).join(' · ') || 'Allowed sender'}
          </span>
          <span className="ei-sub"><ReceivedTime value={row.received_at} /></span>
        </div>
        <div className="ei-held-detail">
          <span>{row.reason}</span>
          <span className="ei-sub">{row.page_count === null ? '' : `${row.page_count} page${row.page_count === 1 ? '' : 's'} · `}{fileSize(row.size_bytes)}</span>
        </div>
        <button className="btn" type="button" aria-label={`Review PDF: ${heldFileName(row)}`} onClick={(event) => openReview(row, event)}>Review PDF</button>
      </li>)}
    </ul>}
    {selected && <HeldPdfReview key={selected.id} file={selected} fileName={heldFileName(selected)} onClose={closeReview}
      onComplete={(reportId) => finishReview(selected, reportId)} onUnavailable={() => refreshUnavailable(selected)} />}
  </>;
}
