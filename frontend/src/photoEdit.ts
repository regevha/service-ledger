// Pure parts of the report-photo editor (report photos SL-168: AC-03, AC-04, AC-13, AC-17, AC-18, AC-24).
// The editor keeps the person's blur boxes and the crop as data in the coordinates of the shrunk,
// face-blurred photo (its "base") until Save, so Undo and Reset crop are exact; only on Save (and for
// the preview) are the boxes blurred on a copy of the base and the crop cut out (DESIGN.md 2.6).
// Everything here is plain data and arithmetic, so it runs in Vitest's node environment.

import type { Box } from './photoFaces';

export type { Box };

/** A point in CSS pixels, relative to the top left of the shown photo. */
export type Point = { x: number; y: number };

/** Photos per report (R-5). */
export const MAX_PHOTOS = 10;
/** Caption length (AC-04). */
export const CAPTION_MAX = 200;
/** The caption counter is announced from this length on (DESIGN.md 2.7). */
export const CAPTION_ANNOUNCE_FROM = 180;
/** A drag smaller than this in both directions (CSS px) is a tap, not a box (DESIGN.md 2.5). */
export const MIN_DRAG_CSS = 12;
/** The smallest crop, in photo pixels (DESIGN.md 2.6). */
export const MIN_CROP = 64;
/** The smallest blur box, in photo pixels. */
export const MIN_BOX = 4;
/** One arrow-key step: 2% of the photo (DESIGN.md 2.5). */
export const KEY_STEP = 0.02;
/** After this long on loading or checking, the "still working" line is added (S-13). */
export const SLOW_MS = 10_000;
/** After this long the photo counts as not checkable (S-20, AC-11a). */
export const CHECK_TIMEOUT_MS = 60_000;
/** sessionStorage key of the once-per-session reminder (AC-18, PLAN.md conventions). */
export const REMINDER_KEY = 'serviceLedger.photoReminderShown';

// ---------------------------------------------------------------------------------------------
// Words (DESIGN.md section 9)

export const S = {
  reminder:
    'Photos are seen by everyone who uses ServiceLedger, at every institution. Blur any sample or patient labels, names, badges and screens with personal data before you save.',
  limitHint: '10 of 10 photos. Remove a photo to add another.',
  modelLoading: 'Getting the face check ready…',
  modelLoadingFirst: 'Only the first time. This takes a few seconds.',
  slow: 'Still working. This can take longer on a phone. Keep this page open.',
  noFaces: 'No faces found. Check the photo and blur anything that should not be seen.',
  blurHint: 'Drag over the area you want to blur.',
  cropHint: 'Drag the corners to crop, then press Apply crop.',
  captionHint: "Say what the photo shows, for example the part or the error. Don't add names.",
  cannotCheck: "Photos can't be added from this browser. Open ServiceLedger in a current browser and try again.",
  tooMany: 'This report already has 10 photos.',
  wrongType: 'Only JPEG, PNG and WebP photos can be added.',
  unreadable: 'This photo could not be read.',
  tooLarge: 'This photo is too large (over 5 MB).',
  /** S-45; the server's sentence names its own setting, this is the fallback for an empty detail. */
  totalTooLarge: 'This photo would take the report over 10 MB of photos.',
  serverCheckFailed: 'The photo could not be checked. Nothing was saved.',
  reportGone: 'Report not found',
  reportGoneNext: 'It may have been deleted. Close this and go back to the reports list.',
  switchedOff: 'Photos are turned off for this site. Nothing was saved.',
  noAnswer: 'The photo could not be saved. Check your connection and try again.',
  captionFailed: 'The photo was saved without its caption. You can add the caption on the report page.',
  confirmTitle: 'Close without saving?',
  restNotAdded: 'The other photos were not added.',
} as const;

export function plural(n: number, one: string, many: string): string {
  return n === 1 ? one : many;
}

/** S-07: only the first k picked photos are in the editor. */
export function tooManyPickedText(k: number): string {
  return `A report can have 10 photos, so only the first ${k} you picked are here.`;
}

/** S-08, the toast after a batch; null when nothing was saved. A caption that failed is added (S-39). */
export function batchToast(saved: number, captionFailures = 0): string | null {
  if (saved <= 0) return null;
  const added = saved === 1 ? '1 photo added.' : `${saved} photos added.`;
  if (captionFailures <= 0) return added.slice(0, -1);
  const lost = captionFailures === 1 ? '1 caption was not saved' : `${captionFailures} captions were not saved`;
  return `${added} ${lost}; you can add captions on the report page.`;
}

/** S-12. */
export function checkingText(i: number): string {
  return `Checking photo ${i} for faces…`;
}

/** S-14 or S-15, then S-16 when the person drew boxes. */
export function summaryText(faces: number, drawn: number): string {
  const first = faces > 0 ? `${faces === 1 ? '1 face blurred.' : `${faces} faces blurred.`} Check that no face or name can still be seen.` : S.noFaces;
  if (drawn <= 0) return first;
  return `${first} ${drawn === 1 ? '1 area blurred by you.' : `${drawn} areas blurred by you.`}`;
}

/** The label of the photo's own image element (DESIGN.md 2.4). */
export function photoLabel(i: number, n: number, faces: number, drawn: number): string {
  const parts = [`Photo ${i} of ${n} as it will be saved.`];
  if (faces > 0) parts.push(faces === 1 ? '1 face blurred.' : `${faces} faces blurred.`);
  if (drawn > 0) parts.push(drawn === 1 ? '1 area blurred by you.' : `${drawn} areas blurred by you.`);
  return parts.join(' ');
}

/** S-41. */
export function unsavedText(n: number): string {
  const first = n === 1 ? '1 photo is not saved yet.' : `${n} photos are not saved yet.`;
  return `${first} They will not be added to the report. Photos you already saved stay.`;
}

// ---------------------------------------------------------------------------------------------
// Picking

/** How many of the picked photos fit (AC-24), and how many were left out. */
export function photosToTake(current: number, picked: number): { take: number; skipped: number } {
  const room = Math.max(0, MAX_PHOTOS - Math.max(0, current));
  const take = Math.min(room, Math.max(0, picked));
  return { take, skipped: Math.max(0, picked) - take };
}

/** The image type from the first bytes (AC-22): only JPEG, PNG and WebP; anything else is null. */
export function sniffImageType(bytes: Uint8Array): 'image/jpeg' | 'image/png' | 'image/webp' | null {
  const b = bytes;
  if (b.length >= 3 && b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff) return 'image/jpeg';
  if (b.length >= 8 && b[0] === 0x89 && b[1] === 0x50 && b[2] === 0x4e && b[3] === 0x47 && b[4] === 0x0d && b[5] === 0x0a && b[6] === 0x1a && b[7] === 0x0a)
    return 'image/png';
  if (
    b.length >= 12 &&
    b[0] === 0x52 && b[1] === 0x49 && b[2] === 0x46 && b[3] === 0x46 && // RIFF
    b[8] === 0x57 && b[9] === 0x45 && b[10] === 0x42 && b[11] === 0x50 // WEBP
  )
    return 'image/webp';
  return null;
}

// A tiny WebAssembly module that uses a SIMD instruction; the face runtime needs SIMD (SL-162).
const WASM_SIMD_PROBE = new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0, 1, 5, 1, 96, 0, 1, 123, 3, 2, 1, 0, 10, 10, 1, 8, 0, 65, 0, 253, 15, 253, 98, 11]);

/** What the face step needs from the browser; the real check passes `globalThis` pieces in. */
export type BrowserFeatures = {
  createImageBitmap?: unknown;
  canvasToBlob?: unknown;
  canvas2d?: boolean;
  WebAssembly?: { validate?: (bytes: Uint8Array<ArrayBuffer>) => boolean } | undefined;
};

/**
 * True when this browser can run the face step (DESIGN.md 2.1): canvas `toBlob`, a 2D context,
 * `createImageBitmap`, and WebAssembly with SIMD. Synchronous, so Add photos can refuse before the
 * picker opens (AC-11a).
 */
export function faceStepSupported(env: BrowserFeatures): boolean {
  if (typeof env.createImageBitmap !== 'function') return false;
  if (typeof env.canvasToBlob !== 'function') return false;
  if (!env.canvas2d) return false;
  const wasm = env.WebAssembly;
  if (!wasm || typeof wasm.validate !== 'function') return false;
  try {
    return wasm.validate(WASM_SIMD_PROBE) === true;
  } catch {
    return false;
  }
}

// ---------------------------------------------------------------------------------------------
// The once-per-session reminder (AC-18)

type ReadStore = { getItem(key: string): string | null };
type WriteStore = { setItem(key: string, value: string): void };

// When sessionStorage cannot be used (blocked), the flag lives in memory for this page.
let shownWithoutStorage = false;

/** True when the reminder should show: not yet shown in this browser session. */
export function reminderDue(store: ReadStore | null | undefined): boolean {
  if (shownWithoutStorage) return false;
  if (!store) return true;
  try {
    return store.getItem(REMINDER_KEY) !== '1';
  } catch {
    return true;
  }
}

/** Remembers for this browser session that the reminder was shown. Nothing else is stored. */
export function markReminderShown(store: WriteStore | null | undefined): void {
  shownWithoutStorage = true;
  try {
    store?.setItem(REMINDER_KEY, '1');
  } catch {
    // Blocked storage: the in-memory flag above still keeps it to once for this page.
  }
}

/** For tests: forget the in-memory flag. */
export function resetReminderMemory(): void {
  shownWithoutStorage = false;
}

// ---------------------------------------------------------------------------------------------
// Caption (AC-04)

/** The caption to send: trimmed, at most 200 characters; empty means none (null). */
export function cleanCaption(text: string): string | null {
  const t = text.trim().slice(0, CAPTION_MAX).trim();
  return t ? t : null;
}

/** The counter under the caption: its text, whether it shows in the warning colour, and whether it is announced. */
export function captionCounter(length: number): { text: string; full: boolean; announce: boolean } {
  return { text: `${length} / ${CAPTION_MAX}`, full: length >= CAPTION_MAX, announce: length >= CAPTION_ANNOUNCE_FROM };
}

// ---------------------------------------------------------------------------------------------
// Geometry

const round = (v: number) => Math.round(v);

/** A box from two corners, in any order. */
export function boxFromCorners(a: Point, b: Point): Box {
  return { x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), width: Math.abs(b.x - a.x), height: Math.abs(b.y - a.y) };
}

/** Whole pixels, inside a `w` x `h` photo, at least `min` on each side (when the photo allows), keeping the box where it is as far as it can. */
export function clampBox(box: Box, w: number, h: number, min = 1): Box {
  const minW = Math.min(min, w);
  const minH = Math.min(min, h);
  let width = Math.max(minW, Math.min(w, round(box.width)));
  let height = Math.max(minH, Math.min(h, round(box.height)));
  if (!Number.isFinite(width)) width = minW;
  if (!Number.isFinite(height)) height = minH;
  const x = Math.max(0, Math.min(w - width, round(box.x) || 0));
  const y = Math.max(0, Math.min(h - height, round(box.y) || 0));
  return { x, y, width, height };
}

/** The whole photo as a crop. */
export function fullCrop(w: number, h: number): Box {
  return { x: 0, y: 0, width: w, height: h };
}

export function sameBox(a: Box, b: Box): boolean {
  return a.x === b.x && a.y === b.y && a.width === b.width && a.height === b.height;
}

/** How the photo is shown: which part of it (`view`, photo pixels) at what size on screen (CSS px). */
export type View = { area: Box; shownWidth: number; shownHeight: number };

/** A point on the shown photo (CSS px) to photo pixels. */
export function toPhoto(p: Point, view: View): Point {
  const sx = view.area.width / (view.shownWidth || 1);
  const sy = view.area.height / (view.shownHeight || 1);
  return { x: view.area.x + p.x * sx, y: view.area.y + p.y * sy };
}

/** A distance on screen (CSS px) to photo pixels. */
export function toPhotoDelta(dx: number, dy: number, view: View): Point {
  return { x: (dx * view.area.width) / (view.shownWidth || 1), y: (dy * view.area.height) / (view.shownHeight || 1) };
}

/**
 * The blur box for a drag on the shown photo (DESIGN.md 2.5), in photo pixels inside the shown
 * area, or null for a tap (smaller than 12 x 12 CSS px).
 */
export function dragToBox(start: Point, end: Point, view: View): Box | null {
  const css = boxFromCorners(start, end);
  if (css.width < MIN_DRAG_CSS && css.height < MIN_DRAG_CSS) return null;
  const a = toPhoto({ x: css.x, y: css.y }, view);
  const b = toPhoto({ x: css.x + css.width, y: css.y + css.height }, view);
  const area = view.area;
  const x0 = Math.max(area.x, Math.floor(a.x));
  const y0 = Math.max(area.y, Math.floor(a.y));
  const x1 = Math.min(area.x + area.width, Math.ceil(b.x));
  const y1 = Math.min(area.y + area.height, Math.ceil(b.y));
  if (x1 - x0 < 1 || y1 - y0 < 1) return null;
  return { x: x0, y: y0, width: Math.max(MIN_BOX, x1 - x0), height: Math.max(MIN_BOX, y1 - y0) };
}

/** Where a box sits on the shown area, in percent of it, cut to it; null when it lies outside. */
export function boxToPercent(box: Box, area: Box): { left: number; top: number; width: number; height: number } | null {
  const x0 = Math.max(box.x, area.x);
  const y0 = Math.max(box.y, area.y);
  const x1 = Math.min(box.x + box.width, area.x + area.width);
  const y1 = Math.min(box.y + box.height, area.y + area.height);
  if (x1 <= x0 || y1 <= y0 || area.width <= 0 || area.height <= 0) return null;
  return {
    left: ((x0 - area.x) / area.width) * 100,
    top: ((y0 - area.y) / area.height) * 100,
    width: ((x1 - x0) / area.width) * 100,
    height: ((y1 - y0) / area.height) * 100,
  };
}

/** The box "Add a blur box" places: the middle quarter of the shown area (half its width and height, centred). */
export function middleQuarter(area: Box): Box {
  const width = Math.max(MIN_BOX, round(area.width / 2));
  const height = Math.max(MIN_BOX, round(area.height / 2));
  return { x: area.x + round((area.width - width) / 2), y: area.y + round((area.height - height) / 2), width, height };
}

export type ArrowKey = 'ArrowLeft' | 'ArrowRight' | 'ArrowUp' | 'ArrowDown';

export function isArrowKey(key: string): key is ArrowKey {
  return key === 'ArrowLeft' || key === 'ArrowRight' || key === 'ArrowUp' || key === 'ArrowDown';
}

/**
 * A box moved (arrows) or resized from its bottom-right corner (Shift + arrows) by 2% of the area
 * it lives in, kept inside that area and at least `min` on each side (DESIGN.md 2.5, 2.6).
 */
export function nudgeBox(box: Box, key: ArrowKey, resize: boolean, area: Box, min = MIN_BOX): Box {
  const stepX = Math.max(1, round(area.width * KEY_STEP));
  const stepY = Math.max(1, round(area.height * KEY_STEP));
  const dx = key === 'ArrowLeft' ? -stepX : key === 'ArrowRight' ? stepX : 0;
  const dy = key === 'ArrowUp' ? -stepY : key === 'ArrowDown' ? stepY : 0;
  const inArea = (b: Box) => {
    const c = clampBox({ ...b, x: b.x - area.x, y: b.y - area.y }, area.width, area.height, min);
    return { ...c, x: c.x + area.x, y: c.y + area.y };
  };
  if (!resize) return inArea({ ...box, x: box.x + dx, y: box.y + dy });
  const width = Math.max(min, Math.min(box.width + dx, area.x + area.width - box.x));
  const height = Math.max(min, Math.min(box.height + dy, area.y + area.height - box.y));
  return inArea({ ...box, width, height });
}

export type Corner = 'nw' | 'ne' | 'sw' | 'se';

/** The crop frame with one corner dragged by (dx, dy) photo pixels: inside the photo, at least 64 x 64 (DESIGN.md 2.6). */
export function dragCorner(crop: Box, corner: Corner, dx: number, dy: number, w: number, h: number, min = MIN_CROP): Box {
  const minW = Math.min(min, w);
  const minH = Math.min(min, h);
  let x0 = crop.x;
  let y0 = crop.y;
  let x1 = crop.x + crop.width;
  let y1 = crop.y + crop.height;
  if (corner === 'nw' || corner === 'sw') x0 = Math.max(0, Math.min(x1 - minW, x0 + dx));
  else x1 = Math.min(w, Math.max(x0 + minW, x1 + dx));
  if (corner === 'nw' || corner === 'ne') y0 = Math.max(0, Math.min(y1 - minH, y0 + dy));
  else y1 = Math.min(h, Math.max(y0 + minH, y1 + dy));
  return clampBox({ x: x0, y: y0, width: x1 - x0, height: y1 - y0 }, w, h, minW);
}

/** The crop frame moved by (dx, dy) photo pixels, kept inside the photo. */
export function moveBox(box: Box, dx: number, dy: number, w: number, h: number): Box {
  return clampBox({ ...box, x: box.x + dx, y: box.y + dy }, w, h, 1);
}

/** The largest size that fits `boxW` x `boxH` keeping the photo's shape (object-fit: contain); never zero. */
export function fitContain(w: number, h: number, boxW: number, boxH: number): { width: number; height: number } {
  if (w <= 0 || h <= 0 || boxW <= 0 || boxH <= 0) return { width: 1, height: 1 };
  const k = Math.min(boxW / w, boxH / h);
  return { width: Math.max(1, Math.floor(w * k)), height: Math.max(1, Math.floor(h * k)) };
}

/** The index of the box at a photo point, the topmost (last drawn) first; -1 when none. */
export function boxAt(boxes: Box[], p: Point): number {
  for (let i = boxes.length - 1; i >= 0; i--) {
    const b = boxes[i];
    if (p.x >= b.x && p.x <= b.x + b.width && p.y >= b.y && p.y <= b.y + b.height) return i;
  }
  return -1;
}

// ---------------------------------------------------------------------------------------------
// The person's edits: boxes and crop, with Undo (DESIGN.md 2.5, 2.6)

export type EditStep =
  | { kind: 'add'; box: Box }
  | { kind: 'remove'; index: number; box: Box }
  | { kind: 'crop'; before: Box };

export type Edits = {
  /** Photo width and height (the base). */
  width: number;
  height: number;
  /** Boxes the person drew, in photo pixels, in the order drawn. */
  boxes: Box[];
  crop: Box;
  history: EditStep[];
};

export function newEdits(width: number, height: number): Edits {
  return { width, height, boxes: [], crop: fullCrop(width, height), history: [] };
}

export function addBox(e: Edits, box: Box): Edits {
  const b = clampBox(box, e.width, e.height, MIN_BOX);
  return { ...e, boxes: [...e.boxes, b], history: [...e.history, { kind: 'add', box: b }] };
}

export function removeBox(e: Edits, index: number): Edits {
  if (index < 0 || index >= e.boxes.length) return e;
  const box = e.boxes[index];
  return { ...e, boxes: e.boxes.filter((_, i) => i !== index), history: [...e.history, { kind: 'remove', index, box }] };
}

export function setCrop(e: Edits, crop: Box): Edits {
  const c = clampBox(crop, e.width, e.height, MIN_CROP);
  if (sameBox(c, e.crop)) return e;
  return { ...e, crop: c, history: [...e.history, { kind: 'crop', before: e.crop }] };
}

export function resetCrop(e: Edits): Edits {
  return setCrop(e, fullCrop(e.width, e.height));
}

export function isCropped(e: Edits): boolean {
  return !sameBox(e.crop, fullCrop(e.width, e.height));
}

export function canUndo(e: Edits): boolean {
  return e.history.length > 0;
}

/** Takes back the last box, removal or crop exactly. */
export function undo(e: Edits): Edits {
  const last = e.history[e.history.length - 1];
  if (!last) return e;
  const history = e.history.slice(0, -1);
  if (last.kind === 'add') {
    // The added box is the last one drawn after it, unless later steps removed it; remove the last equal box.
    let at = -1;
    for (let i = e.boxes.length - 1; i >= 0; i--) if (sameBox(e.boxes[i], last.box)) { at = i; break; }
    return { ...e, boxes: at < 0 ? e.boxes : e.boxes.filter((_, i) => i !== at), history };
  }
  if (last.kind === 'remove') {
    const boxes = [...e.boxes];
    boxes.splice(Math.min(last.index, boxes.length), 0, last.box);
    return { ...e, boxes, history };
  }
  return { ...e, crop: last.before, history };
}

// ---------------------------------------------------------------------------------------------
// Photos in the batch

export type PhotoState = 'waiting' | 'checking' | 'ready' | 'error' | 'saving' | 'saved' | 'dropped';

export function isDone(s: PhotoState): boolean {
  return s === 'saved' || s === 'dropped';
}

/** The next photo still to do after `from` (wrapping round), or -1 when every photo is saved or dropped. */
export function nextOpen(states: PhotoState[], from: number): number {
  const n = states.length;
  for (let k = 1; k <= n; k++) {
    const i = (from + k) % n;
    if (!isDone(states[i])) return i;
  }
  return -1;
}

/** Photos that would be lost by closing now. */
export function unsavedCount(states: PhotoState[]): number {
  return states.filter((s) => !isDone(s)).length;
}

/** The tray tile's state word (S-24); empty for a photo that is ready, "Error" when its last save failed. */
export function trayWord(s: PhotoState, failed = false): string {
  if (failed && s === 'ready') return 'Error';
  switch (s) {
    case 'waiting':
    case 'checking':
    case 'saving':
      return 'Checking';
    case 'saved':
      return 'Saved';
    case 'dropped':
      return 'Dropped';
    case 'error':
      return 'Error';
    default:
      return '';
  }
}

/** The tray tile's label: "Photo 2 of 4, saved". */
export function trayLabel(i: number, n: number, s: PhotoState, failed = false): string {
  const word = trayWord(s, failed);
  return word ? `Photo ${i} of ${n}, ${word.toLowerCase()}` : `Photo ${i} of ${n}`;
}

/** Which waiting line to show: still working after 10 s, given up after 60 s. */
export function waitStage(elapsedMs: number): 'normal' | 'slow' | 'timeout' {
  if (elapsedMs >= CHECK_TIMEOUT_MS) return 'timeout';
  if (elapsedMs >= SLOW_MS) return 'slow';
  return 'normal';
}

// ---------------------------------------------------------------------------------------------
// Save errors (DESIGN.md 2.10)

export type SaveNext =
  /** Only Drop photo. */
  | 'drop'
  /** Drop photo drops this and every photo not yet saved (10 photos reached). */
  | 'drop-all'
  /** Crop it smaller and Save again, or Drop photo. */
  | 'crop-or-drop'
  /** Try again, or Drop photo. */
  | 'retry'
  /** Try again after checking whether the first try landed (no answer). */
  | 'retry-check'
  /** Close the editor. */
  | 'close';

export type SaveFailure = { message: string; next: SaveNext };

/** The message and next step for a failed upload; `status` 0 means no answer, `detail` is the server's sentence. */
export function saveFailure(status: number, detail: string): SaveFailure {
  if (status === 0) return { message: S.noAnswer, next: 'retry-check' };
  if (status === 404) {
    if (detail === S.reportGone) return { message: `${S.reportGone}. ${S.reportGoneNext}`, next: 'close' };
    return { message: S.switchedOff, next: 'close' };
  }
  if (status === 409) {
    if (/finalized/i.test(detail)) return { message: detail, next: 'close' };
    if (/already has 10 photos/i.test(detail)) return { message: `${S.tooMany} ${S.restNotAdded}`, next: 'drop-all' };
    return { message: detail || S.totalTooLarge, next: 'crop-or-drop' };
  }
  if (status === 413) return { message: detail || S.tooLarge, next: 'crop-or-drop' };
  if (status === 415) return { message: detail || S.wrongType, next: 'drop' };
  if (status === 422) return { message: detail || S.unreadable, next: 'drop' };
  if (status === 500) return { message: detail || S.serverCheckFailed, next: 'retry' };
  return { message: detail || S.noAnswer, next: 'retry' };
}

/**
 * After no answer: the photo the first try added, or null to send it again. It must be the only
 * photo in `now` whose id was not in `idsBefore` (the list taken before the first try) and whose
 * size is the size sent, so a photo someone else added meanwhile is never taken for this one.
 */
export function landedPhoto<P extends { id: string; width: number; height: number }>(
  idsBefore: readonly string[],
  now: readonly P[],
  sent: { width: number; height: number },
): P | null {
  const before = new Set(idsBefore);
  const fresh = now.filter((p) => !before.has(p.id) && p.width === sent.width && p.height === sent.height);
  return fresh.length === 1 ? fresh[0] : null;
}
