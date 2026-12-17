import { useRef, useState } from 'react';
import { ScanPages } from '../ScanPages';
import { ReviewBackButton } from './ReviewBackButton';

/** Keep one viewer mounted so expanding preserves the query, match, and zoom. */
export function OriginalCheckViewer({ attachmentId, originalUrl }: { attachmentId: string; originalUrl?: string }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [expanded, setExpanded] = useState(false);

  function expand() {
    const el = dialog.current!;
    el.open = false;
    el.showModal();
    setExpanded(true);
    requestAnimationFrame(() => el.querySelector<HTMLButtonElement>('.scan-return')?.focus());
  }

  function collapse() {
    const el = dialog.current!;
    el.close();
    el.open = true;
    setExpanded(false);
    requestAnimationFrame(() => el.querySelector<HTMLButtonElement>('[aria-label="Expand original scan"]')?.focus());
  }

  return (
    <dialog open ref={dialog} className={expanded ? 'scan-dialog' : 'original-check-viewer'}
      aria-label="Original document" onCancel={event => { event.preventDefault(); collapse(); }}>
      {expanded && <ReviewBackButton className="scan-return" label="Back to fields" onClick={collapse} />}
      <ScanPages attachmentId={attachmentId} searchable fullscreen={expanded}
        onExpand={expanded ? undefined : expand}
        fallback={originalUrl && <a href={originalUrl} target="_blank" rel="noreferrer">Open original</a>} />
    </dialog>
  );
}
