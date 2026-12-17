import { useEffect, useEffectEvent, useId, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { attachmentPageUrl, getAttachmentPageCount } from '../api';
import { useDocumentViewport } from '../hooks/useDocumentViewport';
import type { ScanMatch } from './scanText';
import { createScanTapTracker, getScanFitPageZoom } from './scanZoom';
import { useScanText } from './useScanText';
import { OriginalText } from './OriginalText';
import { DocumentZoom } from './review/DocumentZoom';
import './scanText.css';
import './scanViewer.css';

const ZOOM_KEY = 'scan-zoom';
const MIN_ZOOM = 1;
const MAX_ZOOM = 4;

/**
 * The scan as page images, for a phone: Android Chrome cannot show a PDF in an
 * iframe, so the server renders each page to a PNG. Pinch (or the +/- buttons)
 * zooms; the pane scrolls both ways when zoomed in.
 */
function readZoom(): number {
  try {
    const v = Number(sessionStorage.getItem(ZOOM_KEY));
    return v >= MIN_ZOOM && v <= MAX_ZOOM ? v : 1;
  } catch {
    return 1;
  }
}

interface ScanPagesProps {
  attachmentId: string;
  fallback?: ReactNode;
  fullscreen?: boolean;
  searchable?: boolean;
  onExpand?: () => void;
}

export function ScanPages(props: ScanPagesProps) {
  return <ScanPageViewer key={props.attachmentId} {...props} />;
}

function ScanPageViewer({ attachmentId, fallback, fullscreen, searchable = false, onExpand }: ScanPagesProps) {
  const document = useDocumentViewport(attachmentId);
  const [pages, setPages] = useState<number | null>(null);
  const [textOnly, setTextOnly] = useState(false);
  const [error, setError] = useState(false);
  const [zoom, setZoom] = useState(() => document.initialZoom ?? readZoom());
  const rememberedZoom = Math.max(zoom, MIN_ZOOM);
  const zoomRef = useRef(zoom);
  const pane = useRef<HTMLDivElement>(null);

  const [retry, setRetry] = useState(0);
  const [currentPage, setCurrentPage] = useState(1);
  const search = useScanText(attachmentId, pages, searchable);
  const searchId = useId();
  const searchButton = useRef<HTMLButtonElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const jumpTarget = useRef<ScanMatch | undefined>(undefined);
  const activeMatch = search.matches[search.active];
  const highlights = useMemo(() => {
    const byPage = new Map<number, ScanMatch[]>();
    for (const match of search.matches) {
      const onPage = byPage.get(match.page);
      if (onPage) onPage.push(match);
      else byPage.set(match.page, [match]);
    }
    return byPage;
  }, [search.matches]);

  function positionMatch() {
    const el = pane.current;
    const target = jumpTarget.current;
    if (!el || !target) return;
    const page = el.querySelector<HTMLElement>(`[data-document-page="${target.page}"]`);
    if (!page) return;
    const rect = page.getBoundingClientRect();
    const viewport = el.getBoundingClientRect();
    const word = target.words[0];
    el.scrollTop += rect.top - viewport.top + rect.height * (word.y + word.h / 2) - el.clientHeight / 2;
    el.scrollLeft += rect.left - viewport.left + rect.width * (word.x + word.w / 2) - el.clientWidth / 2;
    document.remember(el, rememberedZoom);
  }

  useLayoutEffect(() => {
    if (search.open) searchInput.current?.focus();
  }, [error, pages, search.open]);

  useLayoutEffect(() => {
    jumpTarget.current = activeMatch;
    if (activeMatch) {
      document.stopRestoring();
      positionMatch();
    }
  // Recenter the selected match when expanding or returning to the inline viewer.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeMatch, fullscreen]);

  function stopRestoring() {
    jumpTarget.current = undefined;
    document.stopRestoring();
  }

  function closeSearch() {
    search.setOpen(false);
    searchButton.current?.focus();
  }

  function updateCurrentPage(el: HTMLDivElement) {
    const mid = el.getBoundingClientRect().top + el.clientHeight / 2;
    const page = Array.from(el.querySelectorAll<HTMLElement>('[data-document-page]'))
      .find(img => img.getBoundingClientRect().bottom > mid);
    if (page) setCurrentPage(Number(page.dataset.documentPage));
    else if (searchable) setCurrentPage(pages ?? 1);
  }

  useEffect(() => {
    let live = true;

    getAttachmentPageCount(attachmentId)
      .then((r) => {
        if (!live) return;
        if (r.kind === 'text') setTextOnly(true);
        else setPages(r.page_count);
      })
      .catch(() => live && setError(true));
    return () => {
      live = false;
    };
  }, [attachmentId, retry]);

  const anchor = useRef<{ x: number; y: number; page: HTMLElement } | null>(null);
  useLayoutEffect(() => {
    const el = pane.current;
    const point = anchor.current;
    anchor.current = null;
    if (!el || !point || !el.contains(point.page)) return;
    const rect = point.page.getBoundingClientRect();
    const viewport = el.getBoundingClientRect();
    el.scrollLeft += rect.left - viewport.left - el.clientLeft + rect.width * point.x - el.clientWidth / 2;
    el.scrollTop += rect.top - viewport.top - el.clientTop + rect.height * point.y - el.clientHeight / 2;
    document.remember(el, rememberedZoom);
  }, [rememberedZoom, zoom, document]);

  function applyZoom(next: number, fittingPage?: HTMLElement) {
    const z = fittingPage ? next : Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, next));
    const el = pane.current;
    if (el && z !== zoomRef.current) {
      const viewport = el.getBoundingClientRect();
      const x = viewport.left + el.clientLeft + el.clientWidth / 2;
      const y = viewport.top + el.clientTop + el.clientHeight / 2;
      const page = fittingPage ?? Array.from(el.querySelectorAll<HTMLElement>('[data-document-page]'))
        .find((item) => item.getBoundingClientRect().bottom > y);
      if (page) {
        const rect = page.getBoundingClientRect();
        if (rect.width && rect.height) anchor.current = fittingPage
          ? { page, x: .5, y: .5 }
          : { page, x: (x - rect.left) / rect.width, y: (y - rect.top) / rect.height };
      }
    }
    zoomRef.current = z;
    stopRestoring();
    const persisted = Math.max(z, MIN_ZOOM);
    document.remember(el, persisted);
    setZoom(z);
    try {
      sessionStorage.setItem(ZOOM_KEY, String(persisted));
    } catch {
      /* the zoom is just not remembered */
    }
  }

  function fitCurrentPage() {
    const el = pane.current;
    const page = el?.querySelector<HTMLElement>(`[data-document-page="${currentPage}"]`);
    if (!el || !page) return;
    const image = page instanceof HTMLImageElement ? page : page.querySelector('img');
    if (!image) return;
    const fit = getScanFitPageZoom(el.clientWidth, el.clientHeight, image.naturalWidth, image.naturalHeight);
    if (fit !== undefined) {
      if (fit === zoomRef.current) {
        el.scrollTop += page.getBoundingClientRect().top - el.getBoundingClientRect().top - el.clientTop
          + (page.getBoundingClientRect().height - el.clientHeight) / 2;
      }
      applyZoom(fit, page);
    }
  }

  const applyTouchZoom = useEffectEvent(applyZoom);
  useEffect(() => {
    const el = pane.current;
    if (!el) return;
    let startDist = 0;
    let startZoom = 1;
    const taps = createScanTapTracker();
    const point = (t: Touch) => ({ x: t.clientX, y: t.clientY });
    const dist = (t: TouchList) => Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY);
    const onStart = (e: TouchEvent) => {
      if (e.touches.length === 1) taps.start(point(e.touches[0]), e.timeStamp);
      else taps.cancel();
      if (e.touches.length === 2) {
        startDist = dist(e.touches);
        startZoom = zoomRef.current;
      }
    };
    const onMove = (e: TouchEvent) => {
      if (e.touches.length === 1) taps.move(point(e.touches[0]));
      if (e.touches.length === 2 && startDist > 0) {
        if (e.cancelable) e.preventDefault();
        applyTouchZoom(startZoom * (dist(e.touches) / startDist));
      }
    };
    const onEnd = (e: TouchEvent) => {
      startDist = 0;
      if (e.touches.length === 0 && e.changedTouches.length === 1) {
        if (taps.end(point(e.changedTouches[0]), e.timeStamp)) applyTouchZoom(zoomRef.current > 1.01 ? 1 : 2);
      }
    };
    const onCancel = () => {
      startDist = 0;
      taps.cancel();
    };
    el.addEventListener('touchstart', onStart, { passive: true });
    el.addEventListener('touchmove', onMove, { passive: false });
    el.addEventListener('touchend', onEnd, { passive: true });
    el.addEventListener('touchcancel', onCancel, { passive: true });
    return () => {
      el.removeEventListener('touchstart', onStart);
      el.removeEventListener('touchmove', onMove);
      el.removeEventListener('touchend', onEnd);
      el.removeEventListener('touchcancel', onCancel);
    };
  }, [pages]);

  if (textOnly) return <OriginalText attachmentId={attachmentId} onExpand={onExpand} />;
  if (error && (fullscreen || searchable)) return (
    <div role="alert" className="banner banner-warn">Could not load scan.
      <button type="button" className="btn" onClick={() => { setPages(null); setError(false); setRetry(n => n + 1); }}>Retry</button>
      {searchable && fallback}
    </div>
  );
  if (error) return fallback ?? <div className="banner banner-warn">The scan could not be shown. Use "View original scan" instead.</div>;
  if (pages === null) {
    return (
      <div className="working-panel">
        <div className="spinner" />
        <div>Loading scan…</div>
      </div>
    );
  }

  return (
    <div className={searchable ? 'scan-pages scan-pages-searchable' : 'scan-pages'}>
      <div className="scan-zoom-bar">
        {(fullscreen || searchable) && pages > 1 && <span className="scan-position">Page {currentPage} / {pages}</span>}
        {searchable && <button type="button" className="btn small scan-icon" ref={searchButton}
          aria-label="Find in document" title="Find in document" aria-expanded={search.open} aria-controls={searchId}
          onClick={() => search.open ? closeSearch() : search.setOpen(true)}>
          <ScanIcon path="M20 20l-4-4m2-5a7 7 0 1 1-14 0 7 7 0 0 1 14 0Z" />
        </button>}
        <DocumentZoom zoom={zoom} min={MIN_ZOOM} max={MAX_ZOOM} step={.5} onZoom={applyZoom} onFitPage={fitCurrentPage} />
        {onExpand && <button type="button" className="btn small scan-icon" aria-label="Expand original scan"
          title="Expand original scan" onClick={onExpand}>
          <ScanIcon path="M14 4h6v6m0-6-6 6M10 20H4v-6m0 6 6-6" />
        </button>}
      </div>
      {searchable && <div id={searchId} hidden={!search.open}>
        {search.open && <div className="scan-text-controls"
          onKeyDown={(event) => {
            if (event.key === 'Escape') {
              event.preventDefault();
              event.stopPropagation();
              closeSearch();
            }
          }}>
          <input className="scan-text-query" type="search" ref={searchInput} dir="auto"
            aria-label="Search document text" placeholder="Find in document" value={search.query}
            onChange={event => search.updateQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
                event.preventDefault();
                search.move(event.shiftKey ? -1 : 1);
              }
            }} />
          <button type="button" className="btn small scan-icon" aria-label="Previous match" title="Previous match"
            disabled={search.matches.length < 2} onClick={() => search.move(-1)}>
            <ScanIcon path="m6 15 6-6 6 6" />
          </button>
          <button type="button" className="btn small scan-icon" aria-label="Next match" title="Next match"
            disabled={search.matches.length < 2} onClick={() => search.move(1)}>
            <ScanIcon path="m6 9 6 6 6-6" />
          </button>
          {search.hasQuery && <div className="scan-text-status">
            <span role="status">
              {search.status}
            </span>
            {search.incomplete && !search.loading && <button type="button" className="btn small" onClick={search.retry}>
              Retry text search
            </button>}
          </div>}
        </div>}
      </div>}
      <div
        className="scan-pane"
        ref={pane}
        aria-label="Original scan pages"
        role="region"
        tabIndex={0}
        onScroll={(e) => {
          document.onScroll(e, rememberedZoom);
          updateCurrentPage(e.currentTarget);
        }}
        onPointerDown={stopRestoring}
        onWheel={stopRestoring}
        onKeyDown={stopRestoring}
      >
        <div className="scan-sheet" style={{ width: `${zoom * 100}%` }}>
          {Array.from({ length: pages }, (_, i) => {
            const page = i + 1;
            const image = <img
              key={i}
              className="scan-page"
              data-document-page={searchable ? undefined : page}
              src={attachmentPageUrl(attachmentId, page, 1200)}
              alt={`Scan page ${page} of ${pages}`}
              draggable={false}
              loading={i === 0 || document.initialZoom !== undefined || activeMatch?.page === page ? 'eager' : 'lazy'}
              onError={() => (fullscreen || searchable) && setError(true)}
              onLoad={() => {
                document.restore(pane.current);
                if (jumpTarget.current && page <= jumpTarget.current.page) positionMatch();
                if (pane.current) updateCurrentPage(pane.current);
              }}
            />;
            if (!searchable) return image;
            return <div className="scan-text-page" data-document-page={page} key={page}>
              {image}
              {highlights.get(page)?.map((match, index) => match.words.map((word, part) => (
                <span key={`${index}-${part}`} aria-hidden="true"
                  className={match === activeMatch ? 'scan-text-highlight active' : 'scan-text-highlight'}
                  style={{ left: `${word.x * 100}%`, top: `${word.y * 100}%`, width: `${word.w * 100}%`, height: `${word.h * 100}%` }} />
              )))}
            </div>;
          })}
        </div>
      </div>
    </div>
  );
}

function ScanIcon({ path }: { path: string }) {
  return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={path} /></svg>;
}
