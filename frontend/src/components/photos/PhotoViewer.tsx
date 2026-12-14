// The full-size photo viewer of the report page (report photos SL-170; DESIGN.md 4, 3.2, 4.1):
// Previous and Next (buttons, Left/Right arrows, swipe), Download, and while the report is not
// finalized Edit caption and Remove photo. A dialog over the whole page, rendered on document.body.

import { useCallback, useEffect, useId, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import { createPortal } from 'react-dom';
import { ApiError, deletePhoto, photoFileUrl, setPhotoCaption, type ReportPhoto } from '../../api';
import { captionCounter, CAPTION_MAX, cleanCaption, S } from '../../photoEdit';
import { changeFailureText, keyStep, stepIndex, swipeStep, viewerAlt, viewerControls, viewerPosition, W } from '../../photoStrip';
import { PHONE_QUERY, useMediaQuery } from '../../hooks/useMediaQuery';

const FOCUSABLE = 'a[href], button, input, [tabindex]:not([tabindex="-1"])';

function tabbables(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter((el) => !el.matches(':disabled') && el.getClientRects().length > 0);
}

/** Keeps Tab inside the dialog; runs on the document, so it also works when focus fell to <body>. */
function trapTab(e: KeyboardEvent, root: HTMLElement | null): void {
  if (!root) return;
  const els = tabbables(root);
  if (!els.length) return;
  const first = els[0];
  const last = els[els.length - 1];
  const active = document.activeElement;
  if (!active || !root.contains(active)) {
    e.preventDefault();
    (e.shiftKey ? last : first).focus();
  } else if (e.shiftKey && active === first) {
    e.preventDefault();
    last.focus();
  } else if (!e.shiftKey && active === last) {
    e.preventDefault();
    first.focus();
  }
}

function errorDetail(e: unknown): { status: number; detail: string } {
  return e instanceof ApiError ? { status: e.status, detail: e.message } : { status: 0, detail: '' };
}

export function PhotoViewer({
  reportId,
  photos,
  index,
  locked,
  onIndex,
  onClose,
  onRemoved,
  onCaptionSaved,
}: {
  reportId: string;
  photos: ReportPhoto[];
  index: number;
  /** The report is finalized: no Edit caption, no Remove photo (AC-02). */
  locked: boolean;
  onIndex: (index: number) => void;
  onClose: () => void;
  /** The photo was deleted on the server; the strip drops it and says which photo shows next. */
  onRemoved: (photoId: string) => void;
  onCaptionSaved: (photo: ReportPhoto) => void;
}) {
  const phone = useMediaQuery(PHONE_QUERY);
  const total = photos.length;
  const photo = photos[Math.min(index, total - 1)];
  const controls = viewerControls(index, total, locked);
  const position = viewerPosition(index, total);

  const [loaded, setLoaded] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [status, setStatus] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [removeError, setRemoveError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const [savingCaption, setSavingCaption] = useState(false);
  const [captionError, setCaptionError] = useState<string | null>(null);

  const ids = useId();
  const dialogRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const cancelRemoveRef = useRef<HTMLButtonElement>(null);
  const captionInputRef = useRef<HTMLInputElement>(null);
  const editButtonRef = useRef<HTMLButtonElement>(null);
  const removeButtonRef = useRef<HTMLButtonElement>(null);
  const closedRef = useRef(false);
  const historyToken = `photo-viewer-${ids}`;
  const swipeRef = useRef<{ id: number; x: number; y: number } | null>(null);
  // A control to focus once the render that brings it back (or enables it) has happened.
  const pendingFocusRef = useRef<'edit' | 'remove' | null>(null);

  const busy = removing || savingCaption;
  const canMove = !editing && !confirming && !busy;

  const close = useCallback(() => {
    if (closedRef.current) return;
    closedRef.current = true;
    if (window.history.state?.photoViewer === historyToken) window.history.back();
    onClose();
  }, [onClose, historyToken]);

  const go = useCallback(
    (delta: number) => {
      const next = stepIndex(index, delta, total);
      if (next === index) return;
      setStatus('');
      onIndex(next);
    },
    [index, total, onIndex],
  );

  // A new photo starts without an open confirm or caption edit.
  const photoId = photo?.id;
  const [shownId, setShownId] = useState(photoId);
  if (shownId !== photoId) {
    setShownId(photoId);
    setConfirming(false);
    setRemoveError(null);
    setEditing(false);
    setCaptionError(null);
  }

  // Focus the Close button on open; lock the page behind the dialog.
  useEffect(() => {
    closeRef.current?.focus();
    const previous = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = previous;
    };
  }, []);

  // The phone's Back button closes the viewer: a history entry with the same address, so the hash router sees no change.
  useEffect(() => {
    const token = historyToken;
    if (window.history.state?.photoViewer !== token) window.history.pushState({ ...window.history.state, photoViewer: token }, '');
    const onPop = () => {
      if (closedRef.current || window.history.state?.photoViewer === token) return;
      closedRef.current = true;
      onClose();
    };
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, [historyToken, onClose]);

  // Keys on the document: Tab stays inside, Escape closes the confirm or caption edit first, then the
  // viewer; Left/Right move unless something else is open or the caret is in the caption input.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (closedRef.current) return;
      if (e.key === 'Tab') {
        trapTab(e, dialogRef.current);
        return;
      }
      if (e.key === 'Escape') {
        e.preventDefault();
        if (busy) return;
        if (confirming) {
          setConfirming(false);
          setRemoveError(null);
          pendingFocusRef.current = 'remove';
        } else if (editing) {
          setEditing(false);
          setCaptionError(null);
          pendingFocusRef.current = 'edit';
        } else close();
        return;
      }
      const step = keyStep(e.key);
      if (!step || !canMove || e.altKey || e.ctrlKey || e.metaKey) return;
      if (e.target instanceof HTMLInputElement) return;
      e.preventDefault();
      go(step);
    };
    const onFocusIn = (e: FocusEvent) => {
      const root = dialogRef.current;
      if (closedRef.current || !root || !(e.target instanceof Node) || root.contains(e.target)) return;
      closeRef.current?.focus();
    };
    document.addEventListener('keydown', onKey);
    document.addEventListener('focusin', onFocusIn);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('focusin', onFocusIn);
    };
  }, [busy, canMove, close, confirming, editing, go]);

  useEffect(() => {
    const want = pendingFocusRef.current;
    if (!want) return;
    const el = want === 'edit' ? editButtonRef.current : removeButtonRef.current;
    if (el && !el.disabled) {
      pendingFocusRef.current = null;
      el.focus();
    }
  });

  // Cancel is focused first in the remove confirm; the caption input when editing starts.
  useEffect(() => {
    if (confirming) cancelRemoveRef.current?.focus();
  }, [confirming]);
  useEffect(() => {
    if (editing) captionInputRef.current?.focus();
  }, [editing]);

  if (!photo) return null;

  const onPointerDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (e.pointerType === 'mouse' || !canMove) return;
    swipeRef.current = { id: e.pointerId, x: e.clientX, y: e.clientY };
  };
  const onPointerUp = (e: ReactPointerEvent<HTMLDivElement>) => {
    const start = swipeRef.current;
    swipeRef.current = null;
    if (!start || start.id !== e.pointerId || !canMove) return;
    const step = swipeStep(e.clientX - start.x, e.clientY - start.y);
    if (step) go(step);
  };

  async function remove() {
    if (busy) return;
    setRemoving(true);
    setRemoveError(null);
    try {
      await deletePhoto(reportId, photo.id);
      setConfirming(false);
      setStatus(W.removed);
      // Focus stays in the dialog on a control that is still there after the photo goes.
      closeRef.current?.focus();
      onRemoved(photo.id);
      // That was the last photo: the viewer closes (and the strip says so).
      if (total <= 1) close();
    } catch (e) {
      const { status: code, detail } = errorDetail(e);
      setRemoveError(changeFailureText('remove', code, detail));
    } finally {
      setRemoving(false);
    }
  }

  async function saveCaption() {
    if (busy) return;
    setSavingCaption(true);
    setCaptionError(null);
    try {
      const updated = await setPhotoCaption(reportId, photo.id, cleanCaption(draft));
      setEditing(false);
      setStatus(W.captionSaved);
      onCaptionSaved(updated);
      pendingFocusRef.current = 'edit';
    } catch (e) {
      const { status: code, detail } = errorDetail(e);
      setCaptionError(changeFailureText('caption', code, detail));
    } finally {
      setSavingCaption(false);
    }
  }

  const src = photoFileUrl(photo.id);
  const imgKey = `${photo.id}:${attempt}`;
  const isLoaded = loaded === imgKey;
  const isFailed = failed === imgKey;
  const counter = captionCounter(draft.length);

  const prevButton = (wide: boolean) => (
    <button
      type="button"
      className={wide ? 'btn photo-viewer-step' : 'photo-viewer-arrow photo-viewer-arrow-prev'}
      onClick={() => go(-1)}
      disabled={controls.prevDisabled || !canMove}
      aria-label={wide ? undefined : 'Previous'}
    >
      <span aria-hidden="true">‹</span>
      {wide && ' Previous'}
    </button>
  );
  const nextButton = (wide: boolean) => (
    <button
      type="button"
      className={wide ? 'btn photo-viewer-step' : 'photo-viewer-arrow photo-viewer-arrow-next'}
      onClick={() => go(1)}
      disabled={controls.nextDisabled || !canMove}
      aria-label={wide ? undefined : 'Next'}
    >
      {wide && 'Next '}
      <span aria-hidden="true">›</span>
    </button>
  );

  const changeTools = controls.change && !editing && (
    <div className="photo-viewer-tools">
      <button ref={editButtonRef} type="button" className="btn small" onClick={() => {
        setDraft(photo.caption ?? '');
        setCaptionError(null);
        setConfirming(false);
        setEditing(true);
      }} disabled={busy}>
        Edit caption
      </button>
      <button ref={removeButtonRef} type="button" className="btn small danger" onClick={() => {
        setRemoveError(null);
        setConfirming(true);
      }} disabled={busy || confirming}>
        Remove photo
      </button>
    </div>
  );

  return createPortal(
    <div className="photo-viewer-backdrop">
      <div
        ref={dialogRef}
        className="photo-viewer"
        role="dialog"
        aria-modal="true"
        aria-label={position}
        data-testid="photo-viewer"
      >
        <div className="photo-viewer-bar">
          <span className="photo-viewer-position">{position}</span>
          <span className="photo-viewer-status" role="status" aria-live="polite">
            {status}
          </span>
          <a className="btn small photo-viewer-download" href={photoFileUrl(photo.id, { download: true })} download>
            Download
          </a>
          <button ref={closeRef} type="button" className="btn small photo-viewer-close" aria-label="Close photo" onClick={close}>
            <span aria-hidden="true">×</span>
          </button>
        </div>

        <div
          className="photo-viewer-stage"
          onPointerDown={onPointerDown}
          onPointerUp={onPointerUp}
          onPointerCancel={() => {
            swipeRef.current = null;
          }}
        >
          {!phone && controls.nav && prevButton(false)}
          {isFailed ? (
            <div className="banner banner-warn photo-viewer-failed" role="alert">
              <span>{W.photoFailed}</span>
              <button type="button" className="btn small" onClick={() => setAttempt((a) => a + 1)}>
                Try again
              </button>
            </div>
          ) : (
            <>
              {!isLoaded && <div className="spinner photo-viewer-spinner" role="status" aria-label="Loading photo" />}
              <img
                key={imgKey}
                className={`photo-viewer-img${isLoaded ? ' is-loaded' : ''}`}
                src={src}
                alt={viewerAlt(photo.caption, index, total)}
                draggable={false}
                onLoad={() => setLoaded(imgKey)}
                onError={() => setFailed(imgKey)}
              />
            </>
          )}
          {!phone && controls.nav && nextButton(false)}
        </div>

        <div className="photo-viewer-foot">
          {editing ? (
            <div className="photo-viewer-edit">
              <label htmlFor={`${ids}-caption`}>Caption (optional)</label>
              <input
                ref={captionInputRef}
                id={`${ids}-caption`}
                type="text"
                maxLength={CAPTION_MAX}
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    void saveCaption();
                  }
                }}
                aria-describedby={`${ids}-caption-hint${captionError ? ` ${ids}-caption-error` : ''}`}
                disabled={savingCaption}
              />
              <div className="photo-editor-caption-foot">
                <span id={`${ids}-caption-hint`} className="hint-text">
                  {S.captionHint}
                </span>
                <span className={`photo-caption-count${counter.full ? ' is-full' : ''}`} aria-live={counter.announce ? 'polite' : 'off'}>
                  {counter.text}
                </span>
              </div>
              {captionError && (
                <p id={`${ids}-caption-error`} className="photo-viewer-error" role="alert">
                  {captionError}
                </p>
              )}
              <div className="photo-viewer-tools">
                <button type="button" className="btn small primary" onClick={() => void saveCaption()} disabled={savingCaption}>
                  {savingCaption ? 'Saving…' : 'Save caption'}
                </button>
                <button
                  type="button"
                  className="btn small"
                  onClick={() => {
                    setEditing(false);
                    setCaptionError(null);
                    pendingFocusRef.current = 'edit';
                  }}
                  disabled={savingCaption}
                >
                  Cancel
                </button>
              </div>
            </div>
          ) : (
            photo.caption && <p className="photo-viewer-caption">{photo.caption}</p>
          )}

          {confirming && (
            <div className="banner banner-crit photo-viewer-confirm" role="alertdialog" aria-labelledby={`${ids}-confirm`}>
              <p id={`${ids}-confirm`}>{W.removeConfirm}</p>
              {removeError && (
                <p className="photo-viewer-error" role="alert">
                  {removeError}
                </p>
              )}
              <div className="photo-viewer-tools">
                <button type="button" className="btn small danger solid" onClick={() => void remove()} disabled={removing}>
                  {removing ? 'Removing…' : 'Remove photo'}
                </button>
                <button
                  ref={cancelRemoveRef}
                  type="button"
                  className="btn small"
                  onClick={() => {
                    setConfirming(false);
                    setRemoveError(null);
                    pendingFocusRef.current = 'remove';
                  }}
                  disabled={removing}
                >
                  Cancel
                </button>
              </div>
            </div>
          )}

          {!phone && changeTools}
          {phone && (controls.nav || controls.change) && (
            <div className="photo-viewer-nav">
              {controls.nav && (
                <div className="photo-viewer-steps">
                  {prevButton(true)}
                  {nextButton(true)}
                </div>
              )}
              {changeTools}
            </div>
          )}
        </div>
      </div>
    </div>,
    document.body,
  );
}
