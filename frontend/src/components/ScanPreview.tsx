import { useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { ScanPages } from './ScanPages';
import { useMediaQuery } from '../hooks/useMediaQuery';
import { ReviewBackButton } from './review/ReviewBackButton';

const SCAN_PREF_KEY = 'sl.review.showScan';

// Per-viewer convenience only: browser storage can be empty or throw, so the page works without it.
function readScanPref(defaultOpen: boolean): boolean {
  try {
    const pref = localStorage.getItem(SCAN_PREF_KEY);
    return pref === null ? defaultOpen : pref !== 'off';
  } catch {
    return defaultOpen;
  }
}
function writeScanPref(on: boolean) {
  try {
    localStorage.setItem(SCAN_PREF_KEY, on ? 'on' : 'off');
  } catch {
    /* not remembered; nothing else depends on it */
  }
}

/** Wide layouts support a side pane. Compact layouts open the original in a dialog. */
export function useScanPreview(scanInlineUrl?: string, scanAttachmentId?: string, defaultOpen = true) {
  const wide = useMediaQuery('(min-width: 900px)');
  const phone = useMediaQuery('(max-width: 620px)');
  const narrow = useMediaQuery('(max-width: 899px)');
  const [scanOpen, setScanOpen] = useState(() => readScanPref(defaultOpen));
  const [phoneView, setPhoneView] = useState<'fields' | 'scan'>('fields');
  // Beside the form: the page images with the fields drawn on them, or the browser's own PDF viewer.
  const [scanMode, setScanMode] = useState<'fields' | 'original'>('fields');
  return {
    wide,
    phone,
    scanOpen,
    // Opening a particular excerpt should not change the default for later reports.
    revealScan: () => setScanOpen(true),
    toggleScan: () => {
      setScanOpen(!scanOpen);
      writeScanPref(!scanOpen);
    },
    phoneView,
    setPhoneView,
    scanMode,
    setScanMode,
    scanInlineUrl,
    scanAttachmentId,
    // Side by side with the form (wide screens only).
    showScan: Boolean(scanInlineUrl) && wide && scanOpen,
    phoneScan: narrow && Boolean(scanAttachmentId),
  };
}

export type ScanPreviewState = ReturnType<typeof useScanPreview>;

/** "Hide scan" / "Show scan" — only offered where the scan can sit beside the form. */
export function ScanToggleButton({ preview }: { preview: ScanPreviewState }) {
  if (!preview.scanInlineUrl || !preview.wide) return null;
  return (
    <button type="button" className="btn small" onClick={preview.toggleScan}>
      {preview.scanOpen ? 'Hide scan' : 'Show scan'}
    </button>
  );
}

function ScanDialog({ attachmentId, back }: { attachmentId: string; back: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog ref={ref} className="scan-dialog" aria-label="Original scan"
      onCancel={event => { event.preventDefault(); back(); }}>
      <ReviewBackButton className="scan-return" label="Back to fields" onClick={back} />
      <ScanPages attachmentId={attachmentId} fullscreen searchable />
    </dialog>
  );
}

export function OriginalScanDialog({ preview, onReturn }: {
  preview: ScanPreviewState;
  onReturn?: () => void;
}) {
  if (!preview.phoneScan || !preview.scanAttachmentId || preview.phoneView !== 'scan') return null;
  return <ScanDialog attachmentId={preview.scanAttachmentId}
    back={() => { preview.setPhoneView('fields'); onReturn?.(); }} />;
}

/** The form (children) with the scan beside it on a wide screen; hidden on a phone while its scan is showing. */
export function ScanSplit({
  preview,
  rail,
  scanOverride,
  scanPages,
  children,
}: {
  preview: ScanPreviewState;
  /** A jump list shown to the left of the scan on a wide screen. */
  rail?: ReactNode;
  /** The page images with the fields drawn on them; shown in place of the PDF viewer, which stays one click away. */
  scanOverride?: ReactNode;
  scanPages?: ReactNode;
  children: ReactNode;
}) {
  const drawn = Boolean(scanOverride) && preview.scanMode === 'fields';
  return (
    <div
      className={`review-split${preview.showScan ? ' with-scan' : ''}${rail ? ' with-rail' : ''}`}
    >
      {rail}
      {preview.showScan && (
        <aside className={`review-scan${drawn ? ' drawn' : ''}${scanPages ? ' rendered-pages' : ''}`} aria-label="Original scan">
          {scanOverride && (
            <div className="review-scan-modes" role="tablist" aria-label="How to show the original">
              {(['fields', 'original'] as const).map((m) => (
                <button
                  key={m}
                  type="button"
                  role="tab"
                  aria-selected={preview.scanMode === m}
                  className={`view-switch-button${preview.scanMode === m ? ' active' : ''}`}
                  data-testid={`scan-mode-${m}`}
                  onClick={() => preview.setScanMode(m)}
                >
                  {m === 'fields' ? 'Fields on the page' : 'PDF viewer'}
                </button>
              ))}
            </div>
          )}
          {drawn ? scanOverride : scanPages ?? <iframe src={`${preview.scanInlineUrl}#view=FitH`} title="Original scan" />}
        </aside>
      )}
      <div className="review-fields">{children}</div>
    </div>
  );
}
