import { useLayoutEffect, useRef, useState } from 'react';
import { attachmentPageUrl } from '../../api';
import { useFieldLocations } from '../../hooks/useFieldLocations';
import { useDocumentViewport } from '../../hooks/useDocumentViewport';
import { MARK_LABEL, type FieldMark } from '../../reviewMarks';
import { OriginalText } from '../OriginalText';
import { getScanFitPageZoom } from '../scanZoom';
import { DocumentZoom } from './DocumentZoom';

const IMAGE_WIDTH = 1100;
const MIN_ZOOM = 1;
const MAX_ZOOM = 4;
const ZOOM_STEP = 0.25;

/**
 * The document as page images with every field drawn where its value was read: a box in the colour of the
 * field's state, named when it is pointed at. Pointing at a field in the list lights its box and, when the field
 * is focused, scrolls the page to it; clicking a box goes to the field. A field whose place is not known has no
 * box (the list says so next to it), and a scan or photo, which has no text to search, shows its pages plain.
 */
export function FieldsOnPage({
  attachmentId,
  fieldLocations,
  marks,
  labels,
  active,
  reveal,
  onHover,
  onPick,
}: {
  attachmentId: string;
  fieldLocations: ReturnType<typeof useFieldLocations>;
  /** The state of each field that can be drawn, by field name. */
  marks: Record<string, FieldMark>;
  labels: Record<string, string>;
  active: string | null;
  /** Scroll the active field's box into view (true when it was focused in the list, false when only hovered). */
  reveal: boolean;
  onHover: (name: string | null) => void;
  onPick: (name: string) => void;
}) {
  const { locations, pages, loading, kind } = fieldLocations;
  const document = useDocumentViewport(attachmentId);
  const pane = useRef<HTMLDivElement>(null);
  const [broken, setBroken] = useState(false);
  const [zoom, setZoom] = useState(() => document.initialZoom ?? MIN_ZOOM);
  const zoomAnchor = useRef<{ page: Element; x: number; y: number } | null>(null);

  function changeZoom(next: number, fittingPage?: HTMLElement) {
    document.stopRestoring();
    const nextZoom = fittingPage ? next : Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, next));
    document.remember(pane.current, Math.max(nextZoom, MIN_ZOOM));
    const el = pane.current;
    if (el) {
      const viewport = el.getBoundingClientRect();
      const x = viewport.left + el.clientWidth / 2;
      const y = viewport.top + el.clientHeight / 2;
      const page = fittingPage ?? Array.from(el.children).find((child) => {
        const rect = child.getBoundingClientRect();
        return child.classList.contains('fop-page') && rect.height > 0 && rect.top <= y && rect.bottom >= y;
      });
      if (page) {
        const rect = page.getBoundingClientRect();
        if (fittingPage && nextZoom === zoom) {
          el.scrollTop += rect.top - viewport.top + (rect.height - el.clientHeight) / 2;
        } else {
          zoomAnchor.current = fittingPage ? { page, x: .5, y: .5 } :
            { page, x: (x - rect.left) / rect.width, y: (y - rect.top) / rect.height };
        }
      }
    }
    setZoom(nextZoom);
  }

  function fitCurrentPage() {
    const el = pane.current;
    if (!el) return;
    const midpoint = el.getBoundingClientRect().top + el.clientHeight / 2;
    const pages = Array.from(el.querySelectorAll<HTMLElement>('[data-document-page]'));
    const page = pages.find(item => item.getBoundingClientRect().bottom > midpoint) ?? pages.at(-1);
    const image = page?.querySelector('img');
    if (!page || !image) return;
    const width = parseFloat(getComputedStyle(el).gridTemplateColumns);
    const height = el.clientHeight - 20;
    const fit = getScanFitPageZoom(width, height, image.naturalWidth, image.naturalHeight);
    if (fit !== undefined) changeZoom(fit, page);
  }

  useLayoutEffect(() => {
    const anchor = zoomAnchor.current;
    const el = pane.current;
    zoomAnchor.current = null;
    if (!anchor || !el?.contains(anchor.page)) return;
    const viewport = el.getBoundingClientRect();
    const page = anchor.page.getBoundingClientRect();
    el.scrollBy({
      left: page.left + page.width * anchor.x - viewport.left - el.clientWidth / 2,
      top: page.top + page.height * anchor.y - viewport.top - el.clientHeight / 2,
      behavior: 'instant',
    });
  }, [zoom]);

  useLayoutEffect(() => {
    if (!active || !reveal) return;
    const box = pane.current?.querySelector<HTMLElement>(`[data-box="${CSS.escape(active)}"]`);
    const el = pane.current;
    if (!box || !el) return;
    const b = box.getBoundingClientRect();
    const p = el.getBoundingClientRect();
    const top = b.top < p.top + 40 || b.bottom > p.top + el.clientHeight - 40
      ? b.top - p.top - el.clientHeight / 3
      : 0;
    const left = b.left < p.left || b.right > p.left + el.clientWidth
      ? b.left - p.left - el.clientWidth / 3
      : 0;
    if (top || left) {
      document.stopRestoring();
      el.scrollBy({ top, left, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' });
    }
  }, [active, reveal, locations]);

  if (kind === 'text') return <OriginalText attachmentId={attachmentId} />;
  const placed = locations ? Object.keys(locations.fields).length : 0;
  const note = loading
    ? 'Finding the fields on the page…'
    : locations === null
      ? 'The positions could not be loaded, so the pages are shown without the fields.'
      : !locations.has_text
        ? placed > 0
          ? 'This is a scan or photo, so the boxes are where the reading says it found each value. They are approximate and may be a little off.'
          : 'No field locations were recorded for this scan.'
        : placed === 0
          ? 'None of the values could be found on the page.'
          : null;

  return (
    <div className="fop" data-testid="fields-on-page">
      <div className="fop-legend" aria-label="What the colours mean">
        {(['ok', 'flag', 'changed'] as FieldMark[]).map((m) => (
          <span key={m} className="fop-key">
            <i className={`fop-swatch ${m}`} aria-hidden="true" />
            {MARK_LABEL[m]}
          </span>
        ))}
      </div>
      {note && <div className="fop-note" data-testid="fields-on-page-note">{note}</div>}
      <div className="fop-zoom">
        <DocumentZoom zoom={zoom} min={MIN_ZOOM} max={MAX_ZOOM} step={ZOOM_STEP} onZoom={changeZoom} onFitPage={fitCurrentPage} />
      </div>
      <div
        className="fop-pages" ref={pane} tabIndex={0} role="region" aria-label="Original document pages"
        onScroll={(e) => document.onScroll(e, Math.max(zoom, MIN_ZOOM))}
        onPointerDown={document.stopRestoring}
        onWheel={document.stopRestoring}
        onKeyDown={document.stopRestoring}
      >
        {Array.from({ length: Math.max(pages, 1) }, (_, i) => i + 1).map((page) => (
          <div className="fop-page" key={page} data-page={page} data-document-page={page} style={{ width: `${zoom * 100}%` }}>
            <img
              src={attachmentPageUrl(attachmentId, page, IMAGE_WIDTH)}
              alt={`Page ${page} of the original`}
              onLoad={() => document.restore(pane.current)}
              onError={() => setBroken(true)}
            />
            {locations &&
              Object.entries(locations.fields)
                .filter(([, loc]) => loc.page === page)
                .map(([name, loc]) =>
                  loc.rects.map((r, k) => (
                    <button
                      key={`${name}-${k}`}
                      type="button"
                      data-box={name}
                      className={`fop-box ${marks[name] ?? 'ok'}${active === name ? ' active' : ''}${loc.ambiguous || loc.source === 'model' ? ' guess' : ''}`}
                      style={{ left: `${(r.x - 0.004) * 100}%`, top: `${(r.y - 0.003) * 100}%`, width: `${(r.w + 0.008) * 100}%`, height: `${(r.h + 0.006) * 100}%` }}
                      aria-label={`${labels[name] ?? name}${loc.ambiguous || loc.source === 'model' ? ' (position is approximate)' : ''}`}
                      title={`${labels[name] ?? name}${loc.source === 'model' ? ': approximate position' : loc.ambiguous ? ': this text is on the page more than once, so the spot may be a different one' : ''}`}
                      onMouseEnter={() => onHover(name)}
                      onMouseLeave={() => onHover(null)}
                      onClick={() => onPick(name)}
                    >
                      {k === 0 && <span className="fop-name">{labels[name] ?? name}</span>}
                    </button>
                  )),
                )}
          </div>
        ))}
        {broken && <div className="fop-note">A page could not be shown.</div>}
      </div>
    </div>
  );
}
