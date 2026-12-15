// The "Add photos" editor (report photos SL-168; DESIGN.md section 2). One dialog for the batch the
// person picked. Each photo is shrunk (imageUpload.prepareUpload), drawn into a canvas and put
// through the face step (photoFaces.blurFaces) before anything of it is shown. The person can then
// blur more areas, crop, add a caption and save or drop it. Only the canvas rendered from the
// face-blurred photo, with the person's boxes blurred and the crop applied, is uploaded (AC-03,
// AC-11, AC-17). Nothing is kept in localStorage, sessionStorage or IndexedDB except the
// once-per-session reminder flag (AC-18); no object URLs are made (the preview is a canvas).

import { useCallback, useEffect, useId, useMemo, useReducer, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react';
import { ApiError, listPhotos, setPhotoCaption, uploadPhoto, type ReportPhoto } from '../../api';
import { useUnsavedChangesGuard } from '../../hooks/useUnsavedChangesGuard';
import { MAX_SIDE, prepareUpload, scaledSize } from '../../imageUpload';
import { blurBox, blurFaces, loadFaceDetector, type Box } from '../../photoFaces';
import {
  addBox,
  boxAt,
  boxFromCorners,
  boxToPercent,
  canUndo,
  captionCounter,
  CAPTION_MAX,
  CHECK_TIMEOUT_MS,
  checkingText,
  cleanCaption,
  dragCorner,
  dragToBox,
  fitContain,
  isArrowKey,
  isCropped,
  isDone,
  landedPhoto,
  markReminderShown,
  middleQuarter,
  moveBox,
  MIN_CROP,
  newEdits,
  nextOpen,
  nudgeBox,
  photoLabel,
  reminderDue,
  removeBox,
  resetCrop,
  S,
  saveFailure,
  setCrop,
  sniffImageType,
  summaryText,
  toPhoto,
  toPhotoDelta,
  tooManyPickedText,
  trayLabel,
  trayWord,
  undo,
  unsavedCount,
  unsavedText,
  waitStage,
  type Corner,
  type Edits,
  type Point,
  type PhotoState,
  type SaveFailure,
  type View,
} from '../../photoEdit';

const JPEG_QUALITY = 0.85;

export type PhotoBatchResult = {
  /** Photos saved in this batch, in the order saved. */
  saved: ReportPhoto[];
  /** At least one came back blurred on the server (DESIGN.md 3.4). */
  serverBlurred: boolean;
  /** Photos saved whose caption could not be set (S-39). */
  captionFailures: number;
};

// ---------------------------------------------------------------------------------------------
// Canvas work (browser only; the geometry is in photoEdit.ts)

function newCanvas(width: number, height: number): HTMLCanvasElement {
  const c = document.createElement('canvas');
  c.width = width;
  c.height = height;
  return c;
}

function context(c: HTMLCanvasElement): CanvasRenderingContext2D {
  const ctx = c.getContext('2d');
  if (!ctx) throw new Error('This browser cannot edit images.');
  return ctx;
}

/** Frees a canvas's pixels at once instead of waiting for the garbage collector. */
function release(c: HTMLCanvasElement | null | undefined): void {
  if (!c) return;
  c.width = 0;
  c.height = 0;
}

/** The shrunk JPEG decoded into a canvas at its own size (at most MAX_SIDE, as a guard). */
async function decodeToCanvas(blob: Blob): Promise<HTMLCanvasElement> {
  const bitmap = await createImageBitmap(blob, { imageOrientation: 'from-image' });
  try {
    const { width, height } = scaledSize(bitmap.width, bitmap.height, MAX_SIDE);
    const c = newCanvas(width, height);
    const ctx = context(c);
    ctx.fillStyle = '#fff';
    ctx.fillRect(0, 0, width, height);
    ctx.drawImage(bitmap, 0, 0, width, height);
    return c;
  } finally {
    bitmap.close();
  }
}

/** Draws the photo as it will be stored: the person's boxes blurred on the whole photo, then the `area` cut out. */
function renderInto(target: HTMLCanvasElement, base: HTMLCanvasElement, boxes: Box[], area: Box): void {
  const hits = boxes.filter((b) => boxToPercent(b, area));
  let work: HTMLCanvasElement | null = null;
  if (hits.length) {
    work = newCanvas(base.width, base.height);
    context(work).drawImage(base, 0, 0);
    for (const b of hits) blurBox(work, b);
  }
  target.width = area.width;
  target.height = area.height;
  context(target).drawImage(work ?? base, area.x, area.y, area.width, area.height, 0, 0, area.width, area.height);
  release(work);
}

function canvasToJpeg(c: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) =>
    c.toBlob((blob) => (blob ? resolve(blob) : reject(new Error('This browser cannot encode the photo.'))), 'image/jpeg', JPEG_QUALITY),
  );
}

class TimedOut extends Error {}

function withTimeout<T>(p: Promise<T>, ms: number): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const t = setTimeout(() => reject(new TimedOut('timed out')), ms);
    p.then(
      (v) => {
        clearTimeout(t);
        resolve(v);
      },
      (e: unknown) => {
        clearTimeout(t);
        reject(e);
      },
    );
  });
}

type CheckResult = { ok: true; base: HTMLCanvasElement; faces: Box[] } | { ok: false; problem: string };

/** Type check, shrink, decode, face step. The unblurred pixels live only in memory, inside this function. */
async function checkPhoto(file: File): Promise<CheckResult> {
  const head = new Uint8Array(await file.slice(0, 12).arrayBuffer());
  const type = sniffImageType(head);
  if (!type) return { ok: false, problem: S.wrongType };
  let base: HTMLCanvasElement;
  try {
    // The type from the bytes, so prepareUpload always shrinks and re-encodes (AC-23).
    const shrunk = await prepareUpload([new File([file], 'photo', { type })]);
    base = await decodeToCanvas(shrunk);
  } catch {
    return { ok: false, problem: S.unreadable };
  }
  try {
    const faces = await blurFaces(base);
    return { ok: true, base, faces };
  } catch {
    release(base);
    return { ok: false, problem: S.cannotCheck };
  }
}

// ---------------------------------------------------------------------------------------------
// Batch state

type Item = {
  key: number;
  state: PhotoState;
  /** Why the photo cannot be saved (S-20, S-31, S-32): Drop photo only. */
  problem: string | null;
  /** The shrunk photo with faces blurred; null until checked and after it is saved or dropped. */
  base: HTMLCanvasElement | null;
  faces: Box[];
  edits: Edits | null;
  caption: string;
  failure: SaveFailure | null;
  startedAt: number;
  /** The report's photo ids just before the last POST, and the size sent: after no answer, decides whether it landed. */
  lastTry: { ids: string[]; width: number; height: number } | null;
};

type BatchState = { items: Item[]; current: number };

type Action =
  | { type: 'patch'; i: number; p: Partial<Item> }
  | { type: 'failOpen'; problem: string }
  | { type: 'finish'; i: number; state: 'saved' | 'dropped' }
  | { type: 'dropOpen' }
  | { type: 'go'; i: number };

function reducer(s: BatchState, a: Action): BatchState {
  switch (a.type) {
    case 'patch':
      return { ...s, items: s.items.map((it, i) => (i === a.i ? { ...it, ...a.p } : it)) };
    case 'failOpen':
      return {
        ...s,
        items: s.items.map((it) => (isDone(it.state) || it.state === 'saving' ? it : { ...it, state: 'error', problem: a.problem, base: null, edits: null })),
      };
    case 'finish': {
      const items = s.items.map((it, i) => (i === a.i ? { ...it, state: a.state, base: null, failure: null } : it));
      const next = s.current === a.i ? nextOpen(items.map((it) => it.state), a.i) : s.current;
      return { items, current: next < 0 ? s.current : next };
    }
    case 'dropOpen':
      // A photo being saved is left alone: its POST may still land.
      return { ...s, items: s.items.map((it) => (isDone(it.state) || it.state === 'saving' ? it : { ...it, state: 'dropped', base: null })) };
    case 'go':
      return a.i >= 0 && a.i < s.items.length ? { ...s, current: a.i } : s;
  }
}

const FOCUSABLE = 'button, input, [tabindex]:not([tabindex="-1"])';

/** The elements Tab can reach in `root`, in DOM order. */
function tabbables(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter((el) => !el.matches(':disabled') && el.getClientRects().length > 0);
}

/**
 * Keeps Tab inside `root` (the dialog, or the confirm while it is open). Runs on the document, so it
 * also works when focus has fallen to <body> (an element that had focus was removed or disabled).
 */
function trapTab(e: globalThis.KeyboardEvent, root: HTMLElement | null): void {
  if (e.key !== 'Tab' || !root) return;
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

/** The photo's status line (PhotoWorkspace), a stable place for focus when the focused control goes away. */
const STATUS_SELECTOR = '[data-photo-status]';

function sessionStore(): Storage | null {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

// ---------------------------------------------------------------------------------------------
// The dialog

export function PhotoEditor({
  reportId,
  files,
  skipped,
  onClose,
}: {
  reportId: string;
  /** The photos to edit, already cut to what fits under 10 (photoEdit.photosToTake). */
  files: File[];
  /** How many picked photos were left out (S-07). */
  skipped: number;
  onClose: (result: PhotoBatchResult) => void;
}) {
  const [batch, dispatch] = useReducer(reducer, files, (fs): BatchState => ({
    items: fs.map((_, key) => ({ key, state: 'waiting', problem: null, base: null, faces: [], edits: null, caption: '', failure: null, startedAt: 0, lastTry: null })),
    current: 0,
  }));
  const { items, current } = batch;
  const item = items[current];
  const n = items.length;

  const [model, setModel] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [openedAt] = useState(() => Date.now());
  const [now, setNow] = useState(() => Date.now());
  const [showReminder, setShowReminder] = useState(() => reminderDue(sessionStore()));
  const [notice, setNotice] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);

  const titleId = useId();
  const dialogRef = useRef<HTMLDivElement>(null);
  const confirmRef = useRef<HTMLDivElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const itemsRef = useRef(items);
  const savedRef = useRef<ReportPhoto[]>([]);
  const serverBlurredRef = useRef(false);
  const captionFailuresRef = useRef(0);
  const closedRef = useRef(false);
  const historyToken = `photo-editor-${useId()}`;

  useEffect(() => {
    itemsRef.current = items;
  });

  const unsaved = unsavedCount(items.map((it) => it.state));
  useUnsavedChangesGuard(unsaved > 0);

  const finish = useCallback(() => {
    if (closedRef.current) return;
    closedRef.current = true;
    for (const it of itemsRef.current) release(it.base);
    if (window.history.state?.photoEditor === historyToken) window.history.back();
    onClose({ saved: savedRef.current, serverBlurred: serverBlurredRef.current, captionFailures: captionFailuresRef.current });
  }, [onClose, historyToken]);

  const requestClose = useCallback(() => {
    if (unsavedCount(itemsRef.current.map((it) => it.state)) > 0) setConfirming(true);
    else finish();
  }, [finish]);

  // Keep editing (or Escape in the confirm): focus goes back to Close once the confirm is gone (not
  // before: while it is open, focus outside it is pulled back into it).
  const refocusCloseRef = useRef(false);
  const keepEditing = useCallback(() => {
    refocusCloseRef.current = true;
    setConfirming(false);
  }, []);
  useEffect(() => {
    if (confirming || !refocusCloseRef.current) return;
    refocusCloseRef.current = false;
    closeRef.current?.focus();
  }, [confirming]);

  // Tab and Escape on the document while the editor is open, so they keep working when focus has
  // fallen to <body>, and focus that lands on the page behind the dialog is brought back (aria-modal).
  // A control that handles Escape itself (a blur box, the crop frame) stops it from reaching here.
  useEffect(() => {
    const root = () => (confirming ? confirmRef.current : dialogRef.current);
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (closedRef.current) return;
      if (e.key === 'Tab') trapTab(e, root());
      else if (e.key === 'Escape' && !e.defaultPrevented) {
        e.preventDefault();
        if (confirming) keepEditing();
        else requestClose();
      }
    };
    const onFocusIn = (e: FocusEvent) => {
      const r = root();
      if (closedRef.current || !r || !(e.target instanceof Node) || r.contains(e.target)) return;
      if (confirming) tabbables(r)[0]?.focus();
      else headingRef.current?.focus();
    };
    document.addEventListener('keydown', onKey);
    document.addEventListener('focusin', onFocusIn);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('focusin', onFocusIn);
    };
  }, [confirming, keepEditing, requestClose]);

  // The reminder flag is the only thing this editor stores (AC-18).
  useEffect(() => {
    if (showReminder) markReminderShown(sessionStore());
  }, [showReminder]);

  // Focus the heading on open; lock the page behind the dialog.
  useEffect(() => {
    headingRef.current?.focus();
    const previous = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = previous;
    };
  }, []);

  // The phone's Back button closes the editor (asking first when photos are not saved).
  useEffect(() => {
    const token = historyToken;
    if (window.history.state?.photoEditor !== token) window.history.pushState({ ...window.history.state, photoEditor: token }, '');
    const onPop = () => {
      if (closedRef.current || window.history.state?.photoEditor === token) return;
      if (unsavedCount(itemsRef.current.map((it) => it.state)) > 0) {
        window.history.pushState({ ...window.history.state, photoEditor: token }, '');
        setConfirming(true);
      } else finish();
    };
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, [finish, historyToken]);

  // Free every canvas if the editor goes away some other way.
  useEffect(
    () => () => {
      for (const it of itemsRef.current) release(it.base);
    },
    [],
  );

  // The face step, one photo after another, photo 1 first (DESIGN.md 2.3).
  useEffect(() => {
    const run = { cancelled: false };
    void (async () => {
      let ready = true;
      try {
        await withTimeout(loadFaceDetector(), CHECK_TIMEOUT_MS);
      } catch {
        ready = false;
      }
      if (run.cancelled) return;
      if (!ready) {
        setModel('failed');
        dispatch({ type: 'failOpen', problem: S.cannotCheck });
        return;
      }
      setModel('ready');
      for (let i = 0; i < files.length; i++) {
        if (run.cancelled) return;
        if (itemsRef.current[i]?.state !== 'waiting') continue;
        dispatch({ type: 'patch', i, p: { state: 'checking', startedAt: Date.now() } });
        const check = checkPhoto(files[i]);
        let result: CheckResult;
        try {
          result = await withTimeout(check, CHECK_TIMEOUT_MS);
        } catch {
          // Too slow: give up on this photo and free its canvas if the check still finishes.
          void check.then((r) => r.ok && release(r.base), () => {});
          result = { ok: false, problem: S.cannotCheck };
        }
        if (run.cancelled || itemsRef.current[i]?.state === 'dropped') {
          if (result.ok) release(result.base);
          if (run.cancelled) return;
          continue;
        }
        if (result.ok) {
          dispatch({
            type: 'patch',
            i,
            p: { state: 'ready', base: result.base, faces: result.faces, edits: newEdits(result.base.width, result.base.height) },
          });
        } else {
          dispatch({ type: 'patch', i, p: { state: 'error', problem: result.problem } });
        }
      }
    })();
    return () => {
      run.cancelled = true;
    };
  }, [files]);

  // A clock for the "still working" line while something is loading or being checked.
  const waiting = model === 'loading' || items.some((it) => it.state === 'checking');
  useEffect(() => {
    if (!waiting) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [waiting]);

  // Every photo saved or dropped: close.
  useEffect(() => {
    if (items.length && items.every((it) => isDone(it.state))) finish();
  }, [items, finish]);

  // ----- Actions on the current photo

  const drop = (i: number) => {
    if (batch.items[i].failure?.next === 'drop-all') {
      for (const it of batch.items) if (!isDone(it.state) && it.state !== 'saving') release(it.base);
      dispatch({ type: 'dropOpen' });
      return;
    }
    release(batch.items[i].base);
    dispatch({ type: 'finish', i, state: 'dropped' });
  };

  const save = async (i: number) => {
    const it = batch.items[i];
    if (!it.base || !it.edits) return;
    const retryCheck = it.failure?.next === 'retry-check';
    dispatch({ type: 'patch', i, p: { state: 'saving', failure: null } });
    let canvas: HTMLCanvasElement | null = null;
    try {
      // The ids before every POST: if this one gets no answer, the next try can tell whether it
      // landed by id and size, never by count (another person may add a photo meanwhile).
      const list = await listPhotos(reportId);
      let photo: ReportPhoto | null = retryCheck && it.lastTry ? landedPhoto(it.lastTry.ids, list, it.lastTry) : null;
      if (!photo) {
        const { width, height } = it.edits.crop;
        dispatch({ type: 'patch', i, p: { lastTry: { ids: list.map((ph) => ph.id), width, height } } });
        canvas = newCanvas(1, 1);
        renderInto(canvas, it.base, it.edits.boxes, it.edits.crop);
        const jpeg = await canvasToJpeg(canvas);
        release(canvas);
        canvas = null;
        photo = await uploadPhoto(reportId, jpeg);
      }
      const caption = cleanCaption(it.caption);
      if (caption && photo.caption !== caption) {
        try {
          photo = await setPhotoCaption(reportId, photo.id, caption);
        } catch {
          captionFailuresRef.current += 1;
          setNotice(S.captionFailed);
        }
      }
      savedRef.current = [...savedRef.current, photo];
      if (photo.server_blurred) serverBlurredRef.current = true;
      release(it.base);
      dispatch({ type: 'finish', i, state: 'saved' });
    } catch (err) {
      release(canvas);
      const failure = err instanceof ApiError ? saveFailure(err.status, err.message) : { message: S.unreadable, next: 'drop' as const };
      dispatch({ type: 'patch', i, p: { state: 'ready', failure } });
    }
  };

  // ----- Words for the stage and the live region

  const elapsed = now - (item.state === 'checking' ? item.startedAt : openedAt);
  const slow = waitStage(Math.max(0, elapsed)) !== 'normal';
  let status: string;
  if (item.state === 'waiting' && model === 'loading') status = S.modelLoading;
  else if (item.state === 'waiting' || item.state === 'checking') status = checkingText(current + 1);
  else if (item.state === 'error') status = item.problem ?? S.cannotCheck;
  else if (item.state === 'saving') status = 'Saving…';
  else if (item.state === 'saved') status = `Photo ${current + 1} saved.`;
  else if (item.state === 'dropped') status = `Photo ${current + 1} dropped.`;
  else status = summaryText(item.faces.length, item.edits?.boxes.length ?? 0);
  const waitingLines =
    item.state === 'waiting' && model === 'loading' ? [S.modelLoading, S.modelLoadingFirst] : item.state === 'waiting' || item.state === 'checking' ? [status] : null;
  const slowShown = slow && waitingLines !== null;
  // The polite region repeats the stage's words, S-13 included once it shows (DESIGN.md 2.3, 7).
  const liveText = item.failure ? item.failure.message : slowShown ? `${status} ${S.slow}` : status;

  // While a photo is being saved, the person stays on it (no Previous, Next or tray).
  const anySaving = items.some((it) => it.state === 'saving');

  const reminder = showReminder ? (
    <div className="banner banner-info photo-editor-reminder">
      <span>{S.reminder}</span>
      <button
        type="button"
        className="btn small"
        onClick={() => {
          (dialogRef.current?.querySelector<HTMLElement>(STATUS_SELECTOR) ?? headingRef.current)?.focus({ preventScroll: true });
          setShowReminder(false);
        }}
      >
        Got it
      </button>
    </div>
  ) : null;

  return (
    <div className="photo-editor-backdrop" role="presentation">
      <div
        ref={dialogRef}
        className="photo-editor"
        data-testid="photo-editor"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
      >
        <header className="photo-editor-head">
          <button ref={closeRef} type="button" className="btn photo-icon-btn" aria-label="Close" onClick={requestClose}>
            <span aria-hidden="true">×</span>
          </button>
          <h2 id={titleId} ref={headingRef} tabIndex={-1} className="photo-editor-title">
            <span className="photo-editor-title-main">Add photos</span>
            <span className="photo-editor-position">
              <span className="photo-editor-sep" aria-hidden="true">
                {' · '}
              </span>
              Photo {current + 1} of {n}
            </span>
          </h2>
          {n > 1 && (
            <div className="photo-editor-nav">
              <button type="button" className="btn photo-icon-btn" aria-label="Previous photo" disabled={current === 0 || anySaving} onClick={() => dispatch({ type: 'go', i: current - 1 })}>
                <span className="photo-nav-icon" aria-hidden="true">‹</span>
                <span className="photo-nav-text" aria-hidden="true">Previous</span>
              </button>
              <button type="button" className="btn photo-icon-btn" aria-label="Next photo" disabled={current === n - 1 || anySaving} onClick={() => dispatch({ type: 'go', i: current + 1 })}>
                <span className="photo-nav-text" aria-hidden="true">Next</span>
                <span className="photo-nav-icon" aria-hidden="true">›</span>
              </button>
            </div>
          )}
        </header>

        {skipped > 0 && <div className="banner banner-info photo-editor-limit">{tooManyPickedText(n)}</div>}

        <div className="photo-editor-body">
          <PhotoWorkspace
            key={item.key}
            item={item}
            index={current}
            count={n}
            waitingLines={waitingLines}
            slow={slowShown}
            statusText={status}
            reminder={reminder}
            notice={notice}
            onDismissNotice={() => setNotice(null)}
            onEdits={(edits) => dispatch({ type: 'patch', i: current, p: { edits } })}
            onCaption={(caption) => dispatch({ type: 'patch', i: current, p: { caption } })}
            onSave={() => void save(current)}
            onDrop={() => drop(current)}
            onClose={finish}
          />

          <ol className="photo-editor-tray" aria-label="Photos in this batch">
            {items.map((it, i) => {
              const failed = it.failure !== null;
              const word = trayWord(it.state, failed);
              return (
                <li key={it.key}>
                  <button
                    type="button"
                    className={`photo-editor-tray-tile is-${it.state}${failed && it.state === 'ready' ? ' is-error' : ''}${i === current ? ' is-current' : ''}`}
                    aria-label={trayLabel(i + 1, n, it.state, failed)}
                    aria-current={i === current ? 'true' : undefined}
                    disabled={anySaving}
                    onClick={() => dispatch({ type: 'go', i })}
                  >
                    <span className="photo-tray-number" aria-hidden="true">
                      {i + 1}
                    </span>
                    {(it.state === 'checking' || it.state === 'saving' || it.state === 'waiting') && <span className="spinner photo-tray-spinner" aria-hidden="true" />}
                    {word && (
                      <span className="photo-tray-word" aria-hidden="true">
                        {word}
                      </span>
                    )}
                  </button>
                </li>
              );
            })}
          </ol>
        </div>

        <div className="sr-only" aria-live="polite">
          {liveText}
        </div>

        {confirming && (
          <div className="photo-editor-confirm-backdrop" role="presentation">
            <div ref={confirmRef} className="photo-editor-confirm" role="alertdialog" aria-modal="true" aria-labelledby={`${titleId}-confirm`} aria-describedby={`${titleId}-confirm-text`}>
              <h2 id={`${titleId}-confirm`}>{S.confirmTitle}</h2>
              <p id={`${titleId}-confirm-text`}>{unsavedText(unsaved)}</p>
              <div className="leave-dialog-actions">
                <button type="button" className="btn" autoFocus onClick={keepEditing}>
                  Keep editing
                </button>
                <button type="button" className="btn danger" onClick={finish}>
                  Close without saving
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------------------------
// One photo: stage, tools, caption, actions. Keyed by photo, so its modes reset on every move.

type Mode = 'none' | 'blur' | 'keybox' | 'crop';
type Drag =
  | { kind: 'box'; start: Point; end: Point }
  | { kind: 'corner'; corner: Corner; origin: Point; startCrop: Box }
  | { kind: 'move'; origin: Point; startCrop: Box };

/**
 * Where a crop handle's 44 x 44 px hit area goes: centred on its corner, but clamped so all of it
 * stays inside the frame (which clips) when the crop touches an edge (DESIGN.md 2.6, 7).
 */
function handleStyle(m: { left: number; top: number; width: number; height: number }, c: Corner): { left: string; top: string } {
  const x = c === 'nw' || c === 'sw' ? m.left : m.left + m.width;
  const y = c === 'nw' || c === 'ne' ? m.top : m.top + m.height;
  const at = (p: number) => `clamp(0px, calc(${p}% - 22px), calc(100% - 44px))`;
  return { left: at(x), top: at(y) };
}

function PhotoWorkspace({
  item,
  index,
  count,
  waitingLines,
  slow,
  statusText,
  reminder,
  notice,
  onDismissNotice,
  onEdits,
  onCaption,
  onSave,
  onDrop,
  onClose,
}: {
  item: Item;
  index: number;
  count: number;
  waitingLines: string[] | null;
  slow: boolean;
  statusText: string;
  reminder: ReactNode;
  notice: string | null;
  onDismissNotice: () => void;
  onEdits: (e: Edits) => void;
  onCaption: (c: string) => void;
  onSave: () => void;
  onDrop: () => void;
  onClose: () => void;
}) {
  const [mode, setMode] = useState<Mode>('none');
  const [selected, setSelected] = useState(-1);
  const [showMarks, setShowMarks] = useState(true);
  const [pending, setPending] = useState<Box | null>(null);
  const [cropDraft, setCropDraft] = useState<Box | null>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [stage, setStage] = useState({ width: 0, height: 0 });

  const ids = useId();
  const stageRef = useRef<HTMLDivElement>(null);
  const frameRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const pendingRef = useRef<HTMLDivElement>(null);
  const cropRef = useRef<HTMLDivElement>(null);
  const statusRef = useRef<HTMLDivElement>(null);
  const blurBtnRef = useRef<HTMLButtonElement>(null);
  const cropBtnRef = useRef<HTMLButtonElement>(null);

  const { base, edits } = item;
  const ready = item.state === 'ready' && !!base && !!edits;
  const showPhoto = !!base && !!edits && (item.state === 'ready' || item.state === 'saving');
  const area: Box = useMemo(
    () => (edits ? (mode === 'crop' ? { x: 0, y: 0, width: edits.width, height: edits.height } : edits.crop) : { x: 0, y: 0, width: 1, height: 1 }),
    [edits, mode],
  );
  const shown = fitContain(area.width, area.height, stage.width, stage.height);
  const view: View = { area, shownWidth: shown.width, shownHeight: shown.height };
  const locked = item.state !== 'ready';
  const failure = item.failure;
  const busy = mode === 'keybox' || mode === 'crop' || drag !== null;
  const canSave = ready && !busy && !(failure && ['drop', 'drop-all', 'close'].includes(failure.next));

  // Move focus to the photo's status when a new photo is shown (DESIGN.md 7).
  useEffect(() => {
    statusRef.current?.focus({ preventScroll: true });
  }, []);

  // The stage's size, to fit the photo in it.
  useEffect(() => {
    const el = stageRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      setStage({ width: Math.floor(width), height: Math.floor(height) });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // The preview: drawn only once the face step is done (base exists), exactly as it will be stored.
  const boxes = edits?.boxes;
  useEffect(() => {
    const c = canvasRef.current;
    if (!c || !base || !boxes || !showPhoto) return;
    renderInto(c, base, boxes, area);
  }, [base, boxes, showPhoto, area]);

  useEffect(() => {
    if (mode === 'keybox') pendingRef.current?.focus();
    if (mode === 'crop') cropRef.current?.focus();
  }, [mode]);

  const point = (e: PointerEvent): Point => {
    const r = frameRef.current?.getBoundingClientRect();
    return r ? { x: e.clientX - r.left, y: e.clientY - r.top } : { x: 0, y: 0 };
  };

  // A control that is about to go away (or turn disabled) hands focus to a stable one first, so focus
  // never falls to <body> (DESIGN.md 7). The mode buttons and the status line stay rendered.
  const focusBlurButton = () => blurBtnRef.current?.focus();
  const focusCropButton = () => cropBtnRef.current?.focus();
  const focusStatus = () => statusRef.current?.focus({ preventScroll: true });

  /** Save and Try again: both turn disabled or go away while saving, so focus goes to the status ("Saving…"). */
  const save = () => {
    focusStatus();
    onSave();
  };

  /**
   * Drop photo turns disabled once pressed, so focus goes to the status ("Photo n dropped.") first and never
   * rests on a disabled button (#521). The next photo's status, or Add photos when the editor closes, takes it after.
   */
  const drop = () => {
    focusStatus();
    onDrop();
  };

  const setModeTo = (m: Mode) => {
    setSelected(-1);
    setPending(null);
    setDrag(null);
    if (m === 'crop' && edits) setCropDraft(edits.crop);
    else setCropDraft(null);
    setMode(m);
  };

  // ----- Blur boxes

  const onFrameDown = (e: PointerEvent<HTMLDivElement>) => {
    if (mode !== 'blur' || !ready) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    const p = point(e);
    setDrag({ kind: 'box', start: p, end: p });
  };
  const onFrameMove = (e: PointerEvent<HTMLDivElement>) => {
    if (drag?.kind === 'box') setDrag({ ...drag, end: point(e) });
  };
  const onFrameUp = (e: PointerEvent<HTMLDivElement>) => {
    if (drag?.kind !== 'box' || !edits) return;
    const end = point(e);
    const box = dragToBox(drag.start, end, view);
    setDrag(null);
    if (box) {
      onEdits(addBox(edits, box));
      setSelected(-1);
    } else {
      // A tap: select the drawn box under it, if any.
      setSelected(boxAt(edits.boxes, toPhoto(end, view)));
    }
  };

  const onPendingKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if (!pending || !edits) return;
    if (isArrowKey(e.key)) {
      e.preventDefault();
      setPending(nudgeBox(pending, e.key, e.shiftKey, area));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      focusBlurButton();
      onEdits(addBox(edits, pending));
      setPending(null);
      setMode('blur');
    } else if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      focusBlurButton();
      setPending(null);
      setMode('blur');
    }
  };

  // ----- Crop

  const startCropDrag = (e: PointerEvent<HTMLDivElement>, corner: Corner | null) => {
    if (mode !== 'crop' || !cropDraft) return;
    e.preventDefault();
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    const origin = point(e);
    setDrag(corner ? { kind: 'corner', corner, origin, startCrop: cropDraft } : { kind: 'move', origin, startCrop: cropDraft });
  };
  const onCropMove = (e: PointerEvent<HTMLDivElement>) => {
    if (!edits || !drag || drag.kind === 'box') return;
    const p = point(e);
    const d = toPhotoDelta(p.x - drag.origin.x, p.y - drag.origin.y, view);
    setCropDraft(
      drag.kind === 'corner'
        ? dragCorner(drag.startCrop, drag.corner, d.x, d.y, edits.width, edits.height)
        : moveBox(drag.startCrop, d.x, d.y, edits.width, edits.height),
    );
  };
  const onCropUp = () => {
    if (drag && drag.kind !== 'box') setDrag(null);
  };
  const onCropKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if (!cropDraft || !edits) return;
    if (isArrowKey(e.key)) {
      e.preventDefault();
      setCropDraft(nudgeBox(cropDraft, e.key, e.shiftKey, { x: 0, y: 0, width: edits.width, height: edits.height }, MIN_CROP));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      applyCrop();
    } else if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      leaveCrop();
    }
  };
  /** Cancel (or Escape, or Crop pressed again): the crop frame and Apply crop go away, focus goes to Crop. */
  const leaveCrop = () => {
    focusCropButton();
    setModeTo('none');
  };
  const applyCrop = () => {
    if (edits && cropDraft) onEdits(setCrop(edits, cropDraft));
    leaveCrop();
  };

  // ----- Marks

  const faceMarks = item.faces.map((b) => boxToPercent(b, area));
  const drawnMarks = (edits?.boxes ?? []).map((b) => boxToPercent(b, area));
  const pct = (p: { left: number; top: number; width: number; height: number }) => ({
    left: `${p.left}%`,
    top: `${p.top}%`,
    width: `${p.width}%`,
    height: `${p.height}%`,
  });
  const dragMark = drag?.kind === 'box' && shown.width > 0 ? boxFromCorners(drag.start, drag.end) : null;
  const pendingMark = pending ? boxToPercent(pending, area) : null;
  const cropMark = mode === 'crop' && cropDraft ? boxToPercent(cropDraft, area) : null;

  const caption = item.caption;
  const counter = captionCounter(caption.length);

  return (
    <>
      <div ref={stageRef} className={`photo-editor-stage${mode === 'blur' || mode === 'crop' ? ' is-drawing' : ''}`}>
        {showPhoto ? (
          <div
            ref={frameRef}
            className="photo-editor-frame"
            style={{ width: shown.width, height: shown.height }}
            onPointerDown={onFrameDown}
            onPointerMove={(e) => (drag?.kind === 'box' ? onFrameMove(e) : onCropMove(e))}
            onPointerUp={(e) => (drag?.kind === 'box' ? onFrameUp(e) : onCropUp())}
            onPointerCancel={() => setDrag(null)}
          >
            <canvas ref={canvasRef} className="photo-editor-canvas" role="img" aria-label={photoLabel(index + 1, count, item.faces.length, edits?.boxes.length ?? 0)} />
            {showMarks &&
              faceMarks.map(
                (m, i) =>
                  m && (
                    <div key={`f${i}`} className="photo-mark photo-mark-auto" style={pct(m)} aria-hidden="true">
                      <span className="photo-mark-label">Face</span>
                    </div>
                  ),
              )}
            {showMarks &&
              drawnMarks.map(
                (m, i) =>
                  m && (
                    <div key={`d${i}`} className={`photo-mark photo-mark-drawn${i === selected ? ' is-selected' : ''}`} style={pct(m)} aria-hidden="true">
                      <span className="photo-mark-label">Blurred</span>
                    </div>
                  ),
              )}
            {dragMark && (
              <div
                className="photo-mark photo-mark-drawn is-draft"
                style={{ left: dragMark.x, top: dragMark.y, width: dragMark.width, height: dragMark.height }}
                aria-hidden="true"
              />
            )}
            {pendingMark && (
              <div
                ref={pendingRef}
                className="photo-mark photo-mark-drawn is-pending"
                style={pct(pendingMark)}
                tabIndex={0}
                role="group"
                aria-label="New blur box. Arrow keys move it, Shift and arrow keys resize it, Enter applies it, Escape cancels."
                onKeyDown={onPendingKey}
              >
                <span className="photo-mark-label">Blurred</span>
              </div>
            )}
            {cropMark && (
              <div
                ref={cropRef}
                className="photo-crop"
                style={pct(cropMark)}
                tabIndex={0}
                role="group"
                aria-label="Crop frame. Arrow keys move it, Shift and arrow keys resize it, Enter applies the crop, Escape cancels."
                onKeyDown={onCropKey}
                onPointerDown={(e) => startCropDrag(e, null)}
              >
                {(['nw', 'ne', 'sw', 'se'] as const).map((c) => (
                  <span key={c} className={`photo-crop-corner photo-crop-${c}`} aria-hidden="true" />
                ))}
              </div>
            )}
            {cropMark &&
              (['nw', 'ne', 'sw', 'se'] as const).map((c) => (
                <div
                  key={c}
                  className={`photo-crop-handle photo-crop-handle-${c}`}
                  style={handleStyle(cropMark, c)}
                  aria-hidden="true"
                  onPointerDown={(e) => startCropDrag(e, c)}
                />
              ))}
          </div>
        ) : (
          <div className="photo-editor-wait">
            {item.state === 'error' ? (
              <div className="banner banner-warn" role="alert">
                {item.problem}
              </div>
            ) : waitingLines ? (
              <>
                <p className="photo-editor-wait-line">
                  <span className="spinner" aria-hidden="true" />
                  {waitingLines[0]}
                </p>
                {waitingLines.slice(1).map((l) => (
                  <p key={l} className="photo-editor-wait-sub">
                    {l}
                  </p>
                ))}
                {slow && <p className="photo-editor-wait-sub">{S.slow}</p>}
              </>
            ) : (
              <p className="photo-editor-wait-line">{item.state === 'saved' ? 'Saved' : item.state === 'dropped' ? 'Dropped' : ''}</p>
            )}
          </div>
        )}
      </div>

      <div className="photo-editor-panel">
        {reminder}
        {notice && (
          <div className="banner banner-warn photo-editor-notice" role="status">
            <span>{notice}</span>
            <button type="button" className="btn small" onClick={onDismissNotice}>
              OK
            </button>
          </div>
        )}
        <div ref={statusRef} tabIndex={-1} className="photo-editor-status" data-photo-status="">
          <span className="sr-only">{`Photo ${index + 1} of ${count}: `}</span>
          {statusText}
        </div>

        <fieldset className="photo-editor-fieldset" disabled={locked}>
          <legend className="sr-only">Edit photo {index + 1}</legend>
          <div className="photo-editor-tools" role="toolbar" aria-label="Photo tools">
            {mode !== 'crop' && (
              <button ref={blurBtnRef} type="button" className="btn small" aria-pressed={mode === 'blur' || mode === 'keybox'} onClick={() => setModeTo(mode === 'blur' ? 'none' : 'blur')}>
                Blur an area
              </button>
            )}
            <button
              ref={cropBtnRef}
              type="button"
              className="btn small"
              aria-pressed={mode === 'crop'}
              onClick={() => (mode === 'crop' ? leaveCrop() : setModeTo('crop'))}
              disabled={mode === 'keybox'}
            >
              Crop
            </button>
            {mode === 'crop' ? (
              <>
                <button type="button" className="btn small primary" onClick={applyCrop}>
                  Apply crop
                </button>
                <button type="button" className="btn small" onClick={leaveCrop}>
                  Cancel
                </button>
              </>
            ) : (
              <>
                <button
                  type="button"
                  className="btn small"
                  disabled={!edits || !canUndo(edits) || busy}
                  onClick={() => {
                    if (!edits) return;
                    const next = undo(edits);
                    if (!canUndo(next)) focusBlurButton(); // Undo is about to turn disabled
                    onEdits(next);
                    setSelected(-1);
                  }}
                >
                  Undo
                </button>
                {mode === 'blur' && (
                  <button
                    type="button"
                    className="btn small"
                    onClick={() => {
                      setPending(middleQuarter(area));
                      setSelected(-1);
                      setMode('keybox');
                    }}
                  >
                    Add a blur box
                  </button>
                )}
                {selected >= 0 && edits && (
                  <button
                    type="button"
                    className="btn small"
                    onClick={() => {
                      focusBlurButton();
                      onEdits(removeBox(edits, selected));
                      setSelected(-1);
                    }}
                  >
                    Remove this blur
                  </button>
                )}
                {edits && isCropped(edits) && mode === 'none' && (
                  <button
                    type="button"
                    className="btn small"
                    onClick={() => {
                      focusCropButton();
                      onEdits(resetCrop(edits));
                    }}
                  >
                    Reset crop
                  </button>
                )}
                <button type="button" className="btn small" aria-pressed={!showMarks} onClick={() => setShowMarks(!showMarks)}>
                  {showMarks ? 'Hide marks' : 'Show marks'}
                </button>
              </>
            )}
          </div>
          {(mode === 'blur' || mode === 'keybox') && <p className="hint-text">{S.blurHint}</p>}
          {mode === 'crop' && <p className="hint-text">{S.cropHint}</p>}

          <div className="photo-editor-caption">
            <label htmlFor={`${ids}-caption`}>Caption (optional)</label>
            <input
              id={`${ids}-caption`}
              type="text"
              maxLength={CAPTION_MAX}
              value={caption}
              onChange={(e) => onCaption(e.target.value)}
              aria-describedby={`${ids}-caption-hint`}
            />
            <div className="photo-editor-caption-foot">
              <span id={`${ids}-caption-hint`} className="hint-text">
                {S.captionHint}
              </span>
              <span className={`photo-caption-count${counter.full ? ' is-full' : ''}`} aria-live={counter.announce ? 'polite' : 'off'}>
                {counter.text}
              </span>
            </div>
          </div>
        </fieldset>

        {failure && (
          <div className="banner banner-crit photo-editor-error" role="alert">
            <span>{failure.message}</span>
            {(failure.next === 'retry' || failure.next === 'retry-check') && (
              <button type="button" className="btn small" onClick={save}>
                Try again
              </button>
            )}
            {failure.next === 'close' && (
              <button type="button" className="btn small" onClick={onClose}>
                Close
              </button>
            )}
          </div>
        )}
      </div>

      <div className="photo-editor-actions">
        <button type="button" className="btn" onClick={drop} disabled={item.state === 'saving' || isDone(item.state)}>
          Drop photo
        </button>
        <button type="button" className="btn primary" onClick={save} disabled={!canSave}>
          {item.state === 'saving' ? (
            <>
              <span className="spinner" aria-hidden="true" />
              Saving…
            </>
          ) : (
            'Save photo'
          )}
        </button>
      </div>
    </>
  );
}
