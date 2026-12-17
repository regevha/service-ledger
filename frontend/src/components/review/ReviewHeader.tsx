import { RowMenu, type RowMenuItem } from '../RowMenu';
import type { ReactNode } from 'react';
import { ScanToggleButton, type useScanPreview } from '../ScanPreview';
import type { useReviewSearch } from '../../hooks/useReviewSearch';
import { ReviewBackButton } from './ReviewBackButton';

/** "Extracted in 14.2 s": how long reading the document took. Under a tenth of a second (the demo reader) says so. */
function extractionTimeText(seconds: number): string {
  return seconds < 0.05 ? 'Extracted in under 0.1 s' : `Extracted in ${seconds.toFixed(1)} s`;
}

/** The heading row of the review screen: title, unit line, extraction time and the buttons beside it. */
export function ReviewHeader({
  compact, actions, heading, meta, extractionSeconds, instrumentLine, onChangeInstrument, onBack, backLabel,
  search, preview, originalScanUrl, pdfUrl, linksInMenu,
}: {
  heading: ReactNode;
  compact: boolean;
  actions?: RowMenuItem[];
  meta: ReactNode;
  extractionSeconds?: number | null;
  instrumentLine?: string;
  onChangeInstrument?: () => void;
  onBack?: () => void;
  backLabel?: string;
  search: ReturnType<typeof useReviewSearch>;
  preview: ReturnType<typeof useScanPreview>;
  originalScanUrl?: string;
  pdfUrl?: string;
  linksInMenu?: boolean;
}) {
  const { phone, phoneScan } = preview;
  const openOriginal = () => {
    if (phoneScan) preview.setPhoneView('scan');
    else if (originalScanUrl) window.open(originalScanUrl, '_blank', 'noopener');
  };
  const useMenu = compact || (linksInMenu && phone);
  const canSearch = compact || !(phoneScan && preview.phoneView === 'scan');
  return (
    <div className="section-title-row review-header">
      {onBack && <ReviewBackButton label={backLabel ?? 'Back to report details'} onClick={onBack}
        testId={backLabel ? undefined : 'back-to-classify'} />}
      <div className="review-header-body">
        <div className="section-title report-heading">{heading}</div>
        {instrumentLine && (
          <div className="report-instrument-line" data-testid="review-instrument-line">
            <span>{instrumentLine}</span>
            {onChangeInstrument && (
              <button type="button" className="link-button" onClick={onChangeInstrument}
                data-testid="back-to-classify" title="Change the instrument or report type and read the fields again">
                Change
              </button>
            )}
          </div>
        )}
        {(meta || extractionSeconds != null) && (
          <div className="report-heading-meta">
            {meta}
            {meta && extractionSeconds != null && ' · '}
            {extractionSeconds != null && <span data-testid="extraction-time">{extractionTimeText(extractionSeconds)}</span>}
          </div>
        )}
      </div>
      <div className="section-title-actions">
        {useMenu ? (
          <RowMenu label="Report actions" items={[
            ...(compact && canSearch ? [{ label: 'Search values', onSelect: search.openSearch }] : []),
            ...(pdfUrl ? [{ label: 'Download PDF', onSelect: () => window.location.assign(pdfUrl) }] : []),
            ...(originalScanUrl ? [{ label: 'View original scan', onSelect: openOriginal }] : []),
            ...(actions ?? []),
            ...(!compact && canSearch ? [{ label: 'Search values', onSelect: search.openSearch }] : []),
          ]} />
        ) : <>
          {canSearch && (
            <button
              type="button"
              className="btn review-icon-button"
              data-testid="review-search-toggle"
              aria-label="Search values"
              aria-expanded={search.open}
              title="Search the values (Ctrl+F)"
              onClick={() => (search.open ? search.closeSearch() : search.openSearch())}
            >
              <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
                <circle cx="7" cy="7" r="4.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
                <path d="M10.5 10.5 14 14" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
              </svg>
            </button>
          )}
          <ScanToggleButton preview={preview} />
          {originalScanUrl && phoneScan && <button type="button" className="btn small" onClick={openOriginal}>View original scan</button>}
          {originalScanUrl && !phoneScan && (
            <a className="btn small" href={originalScanUrl} target="_blank" rel="noreferrer"
              aria-label="View original scan in a new tab" title="View original scan in a new tab">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M10 5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5M14 3h7v7M21 3 10 14" />
              </svg>
            </a>
          )}
          {pdfUrl && !(phone && (linksInMenu || phoneScan)) && (
            <a className="btn small" href={pdfUrl}>
              Download PDF
            </a>
          )}
        </>}
      </div>
    </div>
  );
}
