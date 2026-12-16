// The "Photos" block of the report page (report photos SL-170; DESIGN.md 1, 3): a sideways strip of
// thumbnails with captions, Add photos while the report is not finalized, and the full-size viewer.
// Thumbnails and photos are plain <img> links to the API (the session cookie goes with them); nothing
// is kept in browser storage.

import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { listPhotos, photoThumbnailUrl, useReportPhotosEnabled, type ReportPhoto } from '../../api';
import { showToast } from '../../toast';
import { indexAfterRemove, serverBlurredText, skeletonCount, stripCountText, stripView, tileLabel, W } from '../../photoStrip';
import { PhotoAddButton } from './PhotoAddButton';
import type { PhotoBatchResult } from './PhotoEditor';
import { PhotoViewer } from './PhotoViewer';

type ListState = { key: string; photos: ReportPhoto[] | null; failed: boolean };

export function PhotoStrip({
  reportId,
  photoCount,
  locked,
  onCountChange,
}: {
  reportId: string;
  /** `photo_count` from the report; undefined from a backend that does not send it (the list is asked for). */
  photoCount?: number;
  /** The report is finalized: read-only, no Add photos, nothing in the viewer that changes it (AC-02). */
  locked: boolean;
  /** The number of photos after a load, an add or a remove (the delete confirm names them). */
  onCountChange?: (count: number) => void;
}) {
  const enabled = useReportPhotosEnabled();
  const headingId = useId();
  const [nonce, setNonce] = useState(0);
  const [list, setList] = useState<ListState | null>(null);
  const [missing, setMissing] = useState<ReadonlySet<string>>(() => new Set());
  const [blurred, setBlurred] = useState(0);
  const [open, setOpen] = useState<number | null>(null);
  const sectionRef = useRef<HTMLDivElement>(null);
  const focusPhotoRef = useRef<string | null>(null);
  const focusIndexRef = useRef<number | null>(null);
  const onCountChangeRef = useRef(onCountChange);
  useEffect(() => {
    onCountChangeRef.current = onCountChange;
  });

  const key = `${reportId}:${nonce}`;
  const current = list?.key === key ? list : null;
  // While the list is asked for again (after a batch, or Try again), the last list of this report stays.
  const stale = list && !current && list.key.startsWith(`${reportId}:`) ? list.photos : null;
  const photos = current ? current.photos : stale;
  // Nothing to ask for while the report says it has none, until a batch was added here.
  const needsList = enabled === true && (nonce > 0 || photoCount === undefined || photoCount > 0);
  const known = photos ? photos.length : needsList ? (photoCount ?? null) : (photoCount ?? 0);
  const view = stripView(enabled, locked, known);

  useEffect(() => {
    if (!needsList) return;
    const run = { cancelled: false };
    listPhotos(reportId).then(
      (found) => {
        if (run.cancelled) return;
        setList({ key, photos: found, failed: false });
        onCountChangeRef.current?.(found.length);
      },
      () => {
        if (!run.cancelled) setList({ key, photos: null, failed: true });
      },
    );
    return () => {
      run.cancelled = true;
    };
  }, [needsList, reportId, key]);

  // After a batch, focus the first new thumbnail once it is in the strip; after the viewer closes,
  // the tile of the photo it showed last (or Add photos, or the heading, when none is left).
  useEffect(() => {
    const root = sectionRef.current;
    if (focusPhotoRef.current && photos) {
      const tile = root?.querySelector<HTMLElement>(`[data-photo-id="${focusPhotoRef.current}"]`);
      if (tile) {
        focusPhotoRef.current = null;
        tile.focus();
      }
    }
    if (focusIndexRef.current !== null && open === null) {
      const i = focusIndexRef.current;
      focusIndexRef.current = null;
      const tiles = root?.querySelectorAll<HTMLElement>('.photo-tile[data-photo-id]');
      const target =
        (tiles && tiles.length ? tiles[Math.min(i, tiles.length - 1)] : null) ??
        root?.querySelector<HTMLElement>('[data-testid="photo-add"]:not(:disabled)') ??
        document.getElementById(headingId);
      target?.focus();
    }
  });

  // A remove or a caption saved in the viewer changes the list in place (no new request).
  const setPhotos = (update: (prev: ReportPhoto[]) => ReportPhoto[]) => {
    if (!list?.photos) return;
    const next = update(list.photos);
    setList({ ...list, photos: next });
    onCountChangeRef.current?.(next.length);
  };

  const batchDone = (result: PhotoBatchResult) => {
    const n = result.saved.filter((p) => p.server_blurred).length;
    setBlurred(result.serverBlurred ? Math.max(n, 1) : 0);
    if (result.saved.length) focusPhotoRef.current = result.saved[0].id;
    setNonce((v) => v + 1);
  };

  const openRef = useRef(open);
  useEffect(() => {
    openRef.current = open;
  });
  const closeViewer = useCallback(() => {
    focusIndexRef.current = openRef.current ?? 0;
    setOpen(null);
  }, []);

  if (view === 'none') return null;

  const count = known ?? 0;
  const addButton = !locked && (
    <PhotoAddButton reportId={reportId} photoCount={photos ? photos.length : count} onDone={batchDone} />
  );

  if (view === 'button') {
    return (
      <div className="photo-section photo-section-empty" ref={sectionRef}>
        {addButton}
      </div>
    );
  }

  const blurredText = serverBlurredText(blurred);

  return (
    <section className="photo-section" aria-labelledby={headingId} ref={sectionRef} data-testid="photo-section">
      <div className="photo-section-head">
        <h2 className="field-list-title" id={headingId} tabIndex={-1}>
          {W.heading}
        </h2>
        {(photos || known !== null) && (
          <span className="field-list-count" data-testid="photo-count">
            {stripCountText(count, locked)}
          </span>
        )}
        {addButton && <div className="photo-section-add">{addButton}</div>}
      </div>

      {blurredText && (
        <div className="banner banner-info photo-blurred-notice" role="status">
          <span>{blurredText}</span>
          <button type="button" className="btn small" onClick={() => setBlurred(0)}>
            OK
          </button>
        </div>
      )}

      {current?.failed ? (
        <div className="banner banner-warn photo-list-failed" role="alert">
          <span>{W.listFailed}</span>
          <button type="button" className="btn small" onClick={() => setNonce((v) => v + 1)}>
            Try again
          </button>
        </div>
      ) : !photos ? (
        <div className="photo-strip-wrap" aria-busy="true">
          <span className="sr-only" role="status">
            {W.loading}
          </span>
          <ul className="photo-strip" aria-hidden="true">
            {Array.from({ length: skeletonCount(known) }, (_, i) => (
              <li key={i} className="photo-tile photo-tile-skeleton">
                <span className="photo-tile-img" />
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <div className="photo-strip-wrap" tabIndex={0} role="region" aria-label="Photo strip">
          <ul className="photo-strip">
            {photos.map((p, i) => {
              const captionId = `${headingId}-cap-${p.id}`;
              return (
                <li key={p.id}>
                  <button
                    type="button"
                    className="photo-tile"
                    data-photo-id={p.id}
                    data-testid="photo-tile"
                    aria-label={tileLabel(i, photos.length)}
                    aria-describedby={p.caption ? captionId : undefined}
                    onClick={() => setOpen(i)}
                  >
                    {missing.has(p.id) ? (
                      <span className="photo-tile-img photo-tile-missing">{W.thumbMissing}</span>
                    ) : (
                      <img
                        className="photo-tile-img"
                        src={photoThumbnailUrl(p.id)}
                        alt=""
                        loading="lazy"
                        draggable={false}
                        onError={() => setMissing((prev) => new Set(prev).add(p.id))}
                      />
                    )}
                    {p.caption && (
                      <span className="photo-tile-caption" id={captionId}>
                        {p.caption}
                      </span>
                    )}
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      )}

      {photos && open !== null && photos[open] && (
        <PhotoViewer
          reportId={reportId}
          photos={photos}
          index={open}
          locked={locked}
          onIndex={setOpen}
          onClose={closeViewer}
          onRemoved={(id) => {
            const at = photos.findIndex((p) => p.id === id);
            const next = indexAfterRemove(at < 0 ? 0 : at, photos.length);
            setPhotos((prev) => prev.filter((p) => p.id !== id));
            // None left: the viewer closes itself; the toast says what happened.
            if (next === null) showToast(W.removed);
            else setOpen(next);
          }}
          onCaptionSaved={(updated) => setPhotos((prev) => prev.map((p) => (p.id === updated.id ? updated : p)))}
        />
      )}
    </section>
  );
}
