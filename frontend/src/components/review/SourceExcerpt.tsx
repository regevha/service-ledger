import { Fragment, useState, type CSSProperties } from 'react';
import { attachmentPageUrl, type FieldExcerpt, type FieldLocation, type PageRect } from '../../api';

const IMAGE_WIDTH = 1100;

function scaledRect(rect: PageRect, crop: PageRect): CSSProperties {
  return {
    left: `${((rect.x - crop.x) / crop.w) * 100}%`,
    top: `${((rect.y - crop.y) / crop.h) * 100}%`,
    width: `${(rect.w / crop.w) * 100}%`,
    height: `${(rect.h / crop.h) * 100}%`,
  };
}

function excerptBounds(rects: PageRect[]): PageRect | null {
  if (rects.length === 0) return null;
  const left = Math.min(...rects.map((rect) => rect.x));
  const right = Math.max(...rects.map((rect) => rect.x + rect.w));
  const top = Math.min(...rects.map((rect) => rect.y));
  const bottom = Math.max(...rects.map((rect) => rect.y + rect.h));
  const w = Math.min(1, Math.max(right - left + 0.08, 0.34));
  const h = Math.min(1, Math.max(bottom - top + 0.045, 0.06));
  return {
    x: Math.min(1 - w, Math.max(0, (left + right - w) / 2)),
    y: Math.min(1 - h, Math.max(0, (top + bottom - h) / 2)),
    w,
    h,
  };
}

export function SourceExcerpt({
  attachmentId,
  label,
  manual,
  singlePage,
  excerpt,
  location,
  loading,
  onOpen,
  activeExcerpt,
}: {
  attachmentId: string;
  label: string;
  manual: boolean;
  singlePage?: boolean;
  excerpt?: FieldExcerpt;
  location?: FieldLocation;
  loading: boolean;
  onOpen: () => void;
  activeExcerpt?: FieldExcerpt;
}) {
  const [ratios, setRatios] = useState<Record<string, number | null>>({});
  const pageNumber = excerpt?.page ?? location?.page;
  const crop = manual ? null : excerpt?.crop ?? (location && !location.ambiguous ? excerptBounds(location.rects) : null);
  const src = crop && pageNumber ? attachmentPageUrl(attachmentId, pageNumber, IMAGE_WIDTH) : undefined;
  const continuation = excerpt?.continuation ?? [];
  const failed = src && (ratios[src] === null || continuation.some(part =>
    ratios[attachmentPageUrl(attachmentId, part.page, IMAGE_WIDTH)] === null));
  const kind = excerpt?.kind ?? location?.source;
  const hint = kind === 'comparison' ? 'Compare both sections'
    : kind === 'ocr' ? 'OCR · verify against scan'
    : kind === 'model' ? 'Approximate location'
    : kind === 'template' ? 'Template position' : undefined;
  const pairs = excerpt?.pairs;
  const activeBox = activeExcerpt?.crop;
  const note = manual ? 'Suggested field · check manually'
    : loading ? 'Finding source…'
    : !crop ? 'No clear match'
    : failed ? 'Could not load excerpt' : undefined;

  function piece(bounds: PageRect, alt: string, highlight = false, url = src) {
    const pageRatio = url && ratios[url];
    const ratio = pageRatio ? pageRatio * bounds.w / bounds.h : undefined;
    return (
      <span className="review-source-crop" aria-busy={!ratio}
        style={ratio ? { aspectRatio: ratio, maxWidth: pairs?.length ? undefined : Math.min(IMAGE_WIDTH * bounds.w, (continuation.length || bounds.h > .13 ? 500 : 200) * ratio) } : undefined}>
        <img key={url} src={url} alt={alt}
          style={{ ...scaledRect({ x: 0, y: 0, w: 1, h: 1 }, bounds), visibility: ratio ? 'visible' : 'hidden' }}
          onLoad={(event) => {
            const { naturalWidth, naturalHeight } = event.currentTarget;
            if (url && naturalHeight) setRatios(old => ({ ...old, [url]: naturalWidth / naturalHeight }));
          }}
          onError={() => url && setRatios(old => ({ ...old, [url]: null }))}
        />
        {highlight && activeBox && ratio && (
          <span className="source-focus-band" aria-hidden="true"
            style={{ top: ((activeBox.y + activeBox.h / 2 - bounds.y) / bounds.h * 100) + '%' }} />
        )}
      </span>
    );
  }

  return (
    <section className="review-source" aria-label={`Original scan excerpt for ${label}`}>
      <button type="button" className="review-source-open" onClick={onOpen}
        aria-label="View full scan" title="View full scan">
        <span className="review-source-header">
          <span role="status">{note ?? (singlePage ? hint : `Page ${pageNumber}${hint ? ' · ' + hint : ''}`)}</span>
          <svg width="16" height="16" viewBox="0 0 20 20" stroke="currentColor" strokeWidth="1.7" fill="none" aria-hidden="true"><path d="M3 8V3h5m4 0h5v5m0 4v5h-5m-4 0H3v-5" /></svg>
        </span>
        {!note && crop && src && (
          <span className="review-source-image">
            {pairs?.length ? pairs.map(({ title, cell }, index) => (
              <span className={kind === 'timesheet' ? 'review-source-pair time-columns' : 'review-source-pair'} data-current={activeExcerpt?.pairs?.[0]?.cell === cell || undefined} key={index}>
                {piece(title, `Section ${index + 1}`)}
                {piece(cell, `${label} in section ${index + 1}`)}
              </span>
            )) : piece(crop, `Excerpt for ${label} from page ${pageNumber} of the original scan`, true)}
            {continuation.map(part => (
              <Fragment key={part.page}>
                <span className="review-source-divider">Page {part.page}</span>
                {piece(part.crop, `Continued on page ${part.page}`, false, attachmentPageUrl(attachmentId, part.page, IMAGE_WIDTH))}
              </Fragment>
            ))}
          </span>
        )}
      </button>
    </section>
  );
}
