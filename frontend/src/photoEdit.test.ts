import { beforeEach, describe, expect, it } from 'vitest';
import {
  addBox,
  batchToast,
  boxAt,
  boxFromCorners,
  boxToPercent,
  canUndo,
  captionCounter,
  checkingText,
  clampBox,
  cleanCaption,
  dragCorner,
  dragToBox,
  faceStepSupported,
  fitContain,
  fullCrop,
  isArrowKey,
  isCropped,
  isDone,
  landedPhoto,
  markReminderShown,
  middleQuarter,
  MAX_PHOTOS,
  moveBox,
  newEdits,
  nextOpen,
  nudgeBox,
  photoLabel,
  photosToTake,
  plural,
  REMINDER_KEY,
  reminderDue,
  removeBox,
  resetCrop,
  resetReminderMemory,
  S,
  sameBox,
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
  type BrowserFeatures,
  type View,
} from './photoEdit';

const bytes = (...b: number[]) => new Uint8Array(b);

describe('words', () => {
  it('pluralises', () => {
    expect(plural(1, 'photo', 'photos')).toBe('photo');
    expect(plural(0, 'photo', 'photos')).toBe('photos');
    expect(plural(3, 'photo', 'photos')).toBe('photos');
  });

  it('S-07 names how many are in the editor', () => {
    expect(tooManyPickedText(3)).toBe('A report can have 10 photos, so only the first 3 you picked are here.');
  });

  it('S-08 toast after a batch, none when nothing was saved', () => {
    expect(batchToast(0)).toBeNull();
    expect(batchToast(1)).toBe('1 photo added');
    expect(batchToast(4)).toBe('4 photos added');
    expect(batchToast(2, 1)).toBe('2 photos added. 1 caption was not saved; you can add captions on the report page.');
    expect(batchToast(3, 2)).toBe('3 photos added. 2 captions were not saved; you can add captions on the report page.');
  });

  it('S-12 checking line', () => {
    expect(checkingText(2)).toBe('Checking photo 2 for faces…');
  });

  it('S-14, S-15 and S-16 summary', () => {
    expect(summaryText(0, 0)).toBe(S.noFaces);
    expect(summaryText(1, 0)).toBe('1 face blurred. Check that no face or name can still be seen.');
    expect(summaryText(3, 0)).toBe('3 faces blurred. Check that no face or name can still be seen.');
    expect(summaryText(0, 1)).toBe(`${S.noFaces} 1 area blurred by you.`);
    expect(summaryText(2, 4)).toBe('2 faces blurred. Check that no face or name can still be seen. 4 areas blurred by you.');
  });

  it('labels the photo as it will be saved', () => {
    expect(photoLabel(2, 4, 2, 0)).toBe('Photo 2 of 4 as it will be saved. 2 faces blurred.');
    expect(photoLabel(1, 1, 1, 1)).toBe('Photo 1 of 1 as it will be saved. 1 face blurred. 1 area blurred by you.');
    expect(photoLabel(1, 3, 0, 2)).toBe('Photo 1 of 3 as it will be saved. 2 areas blurred by you.');
    expect(photoLabel(1, 3, 0, 0)).toBe('Photo 1 of 3 as it will be saved.');
  });

  it('S-41 close confirm text', () => {
    expect(unsavedText(1)).toBe('1 photo is not saved yet. They will not be added to the report. Photos you already saved stay.');
    expect(unsavedText(3)).toMatch(/^3 photos are not saved yet\./);
  });

  it('keeps the AC-18 reminder and the AC-11a line word for word', () => {
    expect(S.reminder).toBe(
      'Photos are seen by everyone who uses ServiceLedger, at every institution. Blur any sample or patient labels, names, badges and screens with personal data before you save.',
    );
    expect(S.cannotCheck).toBe("Photos can't be added from this browser. Open ServiceLedger in a current browser and try again.");
  });
});

describe('picking', () => {
  it('takes only what fits under 10 photos', () => {
    expect(photosToTake(0, 3)).toEqual({ take: 3, skipped: 0 });
    expect(photosToTake(8, 5)).toEqual({ take: 2, skipped: 3 });
    expect(photosToTake(10, 2)).toEqual({ take: 0, skipped: 2 });
    expect(photosToTake(12, 1)).toEqual({ take: 0, skipped: 1 });
    expect(photosToTake(-1, 12)).toEqual({ take: MAX_PHOTOS, skipped: 2 });
    expect(photosToTake(0, 0)).toEqual({ take: 0, skipped: 0 });
  });

  it('knows JPEG, PNG and WebP by their first bytes', () => {
    expect(sniffImageType(bytes(0xff, 0xd8, 0xff, 0xe0))).toBe('image/jpeg');
    expect(sniffImageType(bytes(0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0))).toBe('image/png');
    expect(sniffImageType(bytes(0x52, 0x49, 0x46, 0x46, 1, 2, 3, 4, 0x57, 0x45, 0x42, 0x50))).toBe('image/webp');
  });

  it('refuses GIF, PDF, HEIC, a RIFF that is not WebP, and too few bytes', () => {
    expect(sniffImageType(new TextEncoder().encode('GIF89a'))).toBeNull();
    expect(sniffImageType(new TextEncoder().encode('%PDF-1.4'))).toBeNull();
    expect(sniffImageType(bytes(0, 0, 0, 0x18, 0x66, 0x74, 0x79, 0x70, 0x68, 0x65, 0x69, 0x63))).toBeNull();
    expect(sniffImageType(bytes(0x52, 0x49, 0x46, 0x46, 1, 2, 3, 4, 0x57, 0x41, 0x56, 0x45))).toBeNull();
    expect(sniffImageType(bytes(0xff, 0xd8))).toBeNull();
    expect(sniffImageType(bytes(0x89, 0x50, 0x4e, 0x47))).toBeNull();
    expect(sniffImageType(bytes())).toBeNull();
  });
});

describe('faceStepSupported', () => {
  const fn = () => {};
  const full: BrowserFeatures = { createImageBitmap: fn, canvasToBlob: fn, canvas2d: true, WebAssembly: globalThis.WebAssembly };

  it('is true with canvas, createImageBitmap and WebAssembly SIMD (Node has SIMD)', () => {
    expect(faceStepSupported(full)).toBe(true);
  });

  it('is false when any part is missing', () => {
    expect(faceStepSupported({ ...full, createImageBitmap: undefined })).toBe(false);
    expect(faceStepSupported({ ...full, canvasToBlob: undefined })).toBe(false);
    expect(faceStepSupported({ ...full, canvas2d: false })).toBe(false);
    expect(faceStepSupported({ ...full, WebAssembly: undefined })).toBe(false);
    expect(faceStepSupported({ ...full, WebAssembly: {} })).toBe(false);
  });

  it('is false without SIMD or when the check throws', () => {
    expect(faceStepSupported({ ...full, WebAssembly: { validate: () => false } })).toBe(false);
    expect(
      faceStepSupported({
        ...full,
        WebAssembly: {
          validate: () => {
            throw new Error('no');
          },
        },
      }),
    ).toBe(false);
  });
});

describe('reminder once per session', () => {
  beforeEach(() => resetReminderMemory());

  const store = () => {
    const m = new Map<string, string>();
    return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), m };
  };

  it('is due until marked, then not', () => {
    const s = store();
    expect(reminderDue(s)).toBe(true);
    markReminderShown(s);
    expect(s.m.get(REMINDER_KEY)).toBe('1');
    expect([...s.m.keys()]).toEqual([REMINDER_KEY]);
    resetReminderMemory();
    expect(reminderDue(s)).toBe(false);
  });

  it('falls back to memory when storage is missing or blocked', () => {
    expect(reminderDue(null)).toBe(true);
    markReminderShown(null);
    expect(reminderDue(null)).toBe(false);
    resetReminderMemory();
    const blocked = {
      getItem: () => {
        throw new Error('blocked');
      },
      setItem: () => {
        throw new Error('blocked');
      },
    };
    expect(reminderDue(blocked)).toBe(true);
    expect(() => markReminderShown(blocked)).not.toThrow();
    expect(reminderDue(blocked)).toBe(false);
  });
});

describe('caption', () => {
  it('trims, cuts at 200 and makes empty none', () => {
    expect(cleanCaption('  Pump seal  ')).toBe('Pump seal');
    expect(cleanCaption('   ')).toBeNull();
    expect(cleanCaption('')).toBeNull();
    expect(cleanCaption('x'.repeat(250))).toHaveLength(200);
    expect(cleanCaption(`${'y'.repeat(199)}   z`)).toBe('y'.repeat(199));
  });

  it('counter turns warning at 200 and is announced from 180', () => {
    expect(captionCounter(0)).toEqual({ text: '0 / 200', full: false, announce: false });
    expect(captionCounter(179).announce).toBe(false);
    expect(captionCounter(180)).toEqual({ text: '180 / 200', full: false, announce: true });
    expect(captionCounter(200)).toEqual({ text: '200 / 200', full: true, announce: true });
  });
});

describe('geometry', () => {
  it('makes a box from corners in any order', () => {
    expect(boxFromCorners({ x: 10, y: 20 }, { x: 4, y: 2 })).toEqual({ x: 4, y: 2, width: 6, height: 18 });
  });

  it('clamps a box inside the photo, keeping its size where it can', () => {
    expect(clampBox({ x: -5, y: -5, width: 10, height: 10 }, 100, 50)).toEqual({ x: 0, y: 0, width: 10, height: 10 });
    expect(clampBox({ x: 95, y: 45, width: 10, height: 10 }, 100, 50)).toEqual({ x: 90, y: 40, width: 10, height: 10 });
    expect(clampBox({ x: 0, y: 0, width: 500, height: 500 }, 100, 50)).toEqual({ x: 0, y: 0, width: 100, height: 50 });
    expect(clampBox({ x: 10.4, y: 10.6, width: 2, height: 2 }, 100, 50, 64)).toEqual({ x: 10, y: 0, width: 64, height: 50 });
    expect(clampBox({ x: NaN, y: NaN, width: NaN, height: NaN }, 100, 50, 4)).toEqual({ x: 0, y: 0, width: 4, height: 4 });
  });

  it('maps a point and a distance from the screen to photo pixels', () => {
    const view: View = { area: { x: 100, y: 50, width: 1000, height: 500 }, shownWidth: 500, shownHeight: 250 };
    expect(toPhoto({ x: 0, y: 0 }, view)).toEqual({ x: 100, y: 50 });
    expect(toPhoto({ x: 250, y: 125 }, view)).toEqual({ x: 600, y: 300 });
    expect(toPhotoDelta(10, -4, view)).toEqual({ x: 20, y: -8 });
    const hidden = toPhoto({ x: 5, y: 5 }, { ...view, shownWidth: 0, shownHeight: 0 });
    expect(Number.isFinite(hidden.x) && Number.isFinite(hidden.y)).toBe(true);
  });

  it('turns a drag into a box in photo pixels, inside the shown area', () => {
    const view: View = { area: { x: 0, y: 0, width: 2000, height: 1000 }, shownWidth: 400, shownHeight: 200 };
    expect(dragToBox({ x: 10, y: 10 }, { x: 60, y: 40 }, view)).toEqual({ x: 50, y: 50, width: 250, height: 150 });
    // Dragged up and left, and past the edge.
    expect(dragToBox({ x: 390, y: 190 }, { x: 450, y: 250 }, view)).toEqual({ x: 1950, y: 950, width: 50, height: 50 });
    expect(dragToBox({ x: 60, y: 40 }, { x: 10, y: 10 }, view)).toEqual({ x: 50, y: 50, width: 250, height: 150 });
  });

  it('ignores a tap (smaller than 12 x 12 CSS px) but keeps a thin strip', () => {
    const view: View = { area: { x: 0, y: 0, width: 400, height: 200 }, shownWidth: 400, shownHeight: 200 };
    expect(dragToBox({ x: 10, y: 10 }, { x: 21, y: 21 }, view)).toBeNull();
    expect(dragToBox({ x: 10, y: 10 }, { x: 120, y: 12 }, view)).toEqual({ x: 10, y: 10, width: 110, height: 4 });
  });

  it('a drag wholly outside the shown area gives nothing', () => {
    const view: View = { area: { x: 0, y: 0, width: 400, height: 200 }, shownWidth: 400, shownHeight: 200 };
    expect(dragToBox({ x: 500, y: 10 }, { x: 600, y: 60 }, view)).toBeNull();
  });

  it('maps a drag on a cropped view back into the whole photo', () => {
    const view: View = { area: { x: 1000, y: 500, width: 500, height: 250 }, shownWidth: 250, shownHeight: 125 };
    expect(dragToBox({ x: 0, y: 0 }, { x: 50, y: 25 }, view)).toEqual({ x: 1000, y: 500, width: 100, height: 50 });
  });

  it('places a box in percent of the shown area, cut to it', () => {
    const area = { x: 100, y: 100, width: 200, height: 100 };
    expect(boxToPercent({ x: 150, y: 120, width: 50, height: 20 }, area)).toEqual({ left: 25, top: 20, width: 25, height: 20 });
    expect(boxToPercent({ x: 50, y: 50, width: 100, height: 100 }, area)).toEqual({ left: 0, top: 0, width: 25, height: 50 });
    expect(boxToPercent({ x: 0, y: 0, width: 50, height: 50 }, area)).toBeNull();
    expect(boxToPercent({ x: 0, y: 0, width: 50, height: 50 }, { x: 0, y: 0, width: 0, height: 0 })).toBeNull();
  });

  it('Add a blur box covers the middle quarter of the shown area', () => {
    expect(middleQuarter({ x: 0, y: 0, width: 2000, height: 1000 })).toEqual({ x: 500, y: 250, width: 1000, height: 500 });
    expect(middleQuarter({ x: 100, y: 100, width: 200, height: 100 })).toEqual({ x: 150, y: 125, width: 100, height: 50 });
    expect(middleQuarter({ x: 0, y: 0, width: 2, height: 2 }).width).toBe(4);
  });

  it('recognises arrow keys only', () => {
    expect(isArrowKey('ArrowLeft')).toBe(true);
    expect(isArrowKey('ArrowDown')).toBe(true);
    expect(isArrowKey('Enter')).toBe(false);
  });

  it('moves a box by 2% with arrows, inside the area', () => {
    const area = { x: 0, y: 0, width: 1000, height: 500 };
    const box = { x: 100, y: 100, width: 100, height: 100 };
    expect(nudgeBox(box, 'ArrowRight', false, area)).toEqual({ x: 120, y: 100, width: 100, height: 100 });
    expect(nudgeBox(box, 'ArrowLeft', false, area)).toEqual({ x: 80, y: 100, width: 100, height: 100 });
    expect(nudgeBox(box, 'ArrowDown', false, area)).toEqual({ x: 100, y: 110, width: 100, height: 100 });
    expect(nudgeBox(box, 'ArrowUp', false, area)).toEqual({ x: 100, y: 90, width: 100, height: 100 });
    expect(nudgeBox({ x: 5, y: 5, width: 100, height: 100 }, 'ArrowLeft', false, area)).toEqual({ x: 0, y: 5, width: 100, height: 100 });
    expect(nudgeBox({ x: 900, y: 0, width: 100, height: 100 }, 'ArrowRight', false, area).x).toBe(900);
  });

  it('resizes from the bottom right with Shift and arrows, never below the minimum or past the edge', () => {
    const area = { x: 0, y: 0, width: 1000, height: 500 };
    const box = { x: 100, y: 100, width: 100, height: 100 };
    expect(nudgeBox(box, 'ArrowRight', true, area)).toEqual({ x: 100, y: 100, width: 120, height: 100 });
    expect(nudgeBox(box, 'ArrowUp', true, area)).toEqual({ x: 100, y: 100, width: 100, height: 90 });
    expect(nudgeBox({ ...box, width: 10 }, 'ArrowLeft', true, area, 4).width).toBe(4);
    expect(nudgeBox({ x: 950, y: 100, width: 40, height: 40 }, 'ArrowRight', true, area).width).toBe(50);
  });

  it('nudges inside a cropped area, not the whole photo', () => {
    const area = { x: 500, y: 500, width: 200, height: 100 };
    expect(nudgeBox({ x: 500, y: 500, width: 50, height: 50 }, 'ArrowLeft', false, area)).toEqual({ x: 500, y: 500, width: 50, height: 50 });
    expect(nudgeBox({ x: 600, y: 520, width: 50, height: 50 }, 'ArrowRight', false, area)).toEqual({ x: 604, y: 520, width: 50, height: 50 });
  });

  it('drags each crop corner, inside the photo and at least 64 x 64', () => {
    const crop = { x: 100, y: 100, width: 400, height: 300 };
    expect(dragCorner(crop, 'se', 50, 20, 1000, 800)).toEqual({ x: 100, y: 100, width: 450, height: 320 });
    expect(dragCorner(crop, 'nw', -200, -200, 1000, 800)).toEqual({ x: 0, y: 0, width: 500, height: 400 });
    expect(dragCorner(crop, 'ne', 1000, 0, 1000, 800)).toEqual({ x: 100, y: 100, width: 900, height: 300 });
    expect(dragCorner(crop, 'sw', 1000, 1000, 1000, 800)).toEqual({ x: 436, y: 100, width: 64, height: 700 });
    expect(dragCorner(crop, 'se', -1000, -1000, 1000, 800)).toEqual({ x: 100, y: 100, width: 64, height: 64 });
  });

  it('keeps the minimum crop on a photo smaller than 64 px', () => {
    expect(dragCorner({ x: 0, y: 0, width: 40, height: 30 }, 'se', -100, -100, 40, 30)).toEqual({ x: 0, y: 0, width: 40, height: 30 });
  });

  it('moves the crop frame inside the photo', () => {
    expect(moveBox({ x: 100, y: 100, width: 400, height: 300 }, 1000, -500, 1000, 800)).toEqual({ x: 600, y: 0, width: 400, height: 300 });
  });

  it('fits the photo into the stage keeping its shape', () => {
    expect(fitContain(2000, 1000, 400, 400)).toEqual({ width: 400, height: 200 });
    expect(fitContain(1000, 2000, 400, 400)).toEqual({ width: 200, height: 400 });
    expect(fitContain(100, 100, 400, 300)).toEqual({ width: 300, height: 300 });
    expect(fitContain(0, 100, 400, 300)).toEqual({ width: 1, height: 1 });
    expect(fitContain(100, 100, 0, 300)).toEqual({ width: 1, height: 1 });
  });

  it('finds the topmost drawn box at a point', () => {
    const boxes = [
      { x: 0, y: 0, width: 100, height: 100 },
      { x: 50, y: 50, width: 100, height: 100 },
    ];
    expect(boxAt(boxes, { x: 60, y: 60 })).toBe(1);
    expect(boxAt(boxes, { x: 10, y: 10 })).toBe(0);
    expect(boxAt(boxes, { x: 500, y: 500 })).toBe(-1);
  });

  it('compares boxes', () => {
    expect(sameBox({ x: 1, y: 2, width: 3, height: 4 }, { x: 1, y: 2, width: 3, height: 4 })).toBe(true);
    expect(sameBox({ x: 1, y: 2, width: 3, height: 4 }, { x: 1, y: 2, width: 3, height: 5 })).toBe(false);
  });
});

describe('edits and undo', () => {
  it('starts with no boxes and the whole photo', () => {
    const e = newEdits(2000, 1500);
    expect(e.boxes).toEqual([]);
    expect(e.crop).toEqual(fullCrop(2000, 1500));
    expect(isCropped(e)).toBe(false);
    expect(canUndo(e)).toBe(false);
    expect(undo(e)).toBe(e);
  });

  it('adds boxes (clamped) and undoes them in order', () => {
    let e = newEdits(1000, 500);
    e = addBox(e, { x: 10, y: 10, width: 50, height: 50 });
    e = addBox(e, { x: 990, y: 490, width: 50, height: 50 });
    expect(e.boxes).toEqual([
      { x: 10, y: 10, width: 50, height: 50 },
      { x: 950, y: 450, width: 50, height: 50 },
    ]);
    e = undo(e);
    expect(e.boxes).toEqual([{ x: 10, y: 10, width: 50, height: 50 }]);
    e = undo(e);
    expect(e.boxes).toEqual([]);
    expect(canUndo(e)).toBe(false);
  });

  it('removes a box and Undo puts it back in its place', () => {
    let e = newEdits(1000, 500);
    const a = { x: 0, y: 0, width: 10, height: 10 };
    const b = { x: 20, y: 0, width: 10, height: 10 };
    const c = { x: 40, y: 0, width: 10, height: 10 };
    e = addBox(addBox(addBox(e, a), b), c);
    e = removeBox(e, 1);
    expect(e.boxes).toEqual([a, c]);
    e = undo(e);
    expect(e.boxes).toEqual([a, b, c]);
    expect(removeBox(e, 7)).toBe(e);
    expect(removeBox(e, -1)).toBe(e);
  });

  it('undoing an added box removes the right one when two are equal', () => {
    let e = newEdits(100, 100);
    const a = { x: 0, y: 0, width: 10, height: 10 };
    e = addBox(addBox(e, a), a);
    e = undo(e);
    expect(e.boxes).toEqual([a]);
  });

  it('crops, resets and undoes the crop exactly', () => {
    let e = newEdits(1000, 800);
    const c1 = { x: 100, y: 100, width: 500, height: 400 };
    e = setCrop(e, c1);
    expect(isCropped(e)).toBe(true);
    expect(e.crop).toEqual(c1);
    e = setCrop(e, { x: 200, y: 200, width: 10, height: 10 });
    expect(e.crop).toEqual({ x: 200, y: 200, width: 64, height: 64 });
    e = resetCrop(e);
    expect(isCropped(e)).toBe(false);
    e = undo(e);
    expect(e.crop).toEqual({ x: 200, y: 200, width: 64, height: 64 });
    e = undo(e);
    expect(e.crop).toEqual(c1);
    e = undo(e);
    expect(e.crop).toEqual(fullCrop(1000, 800));
  });

  it('an unchanged crop is no step', () => {
    const e = newEdits(1000, 800);
    expect(setCrop(e, fullCrop(1000, 800))).toBe(e);
    expect(resetCrop(e)).toBe(e);
  });

  it('boxes and crop undo together in the order they were made', () => {
    let e = newEdits(1000, 800);
    e = addBox(e, { x: 0, y: 0, width: 10, height: 10 });
    e = setCrop(e, { x: 0, y: 0, width: 500, height: 500 });
    e = addBox(e, { x: 100, y: 100, width: 10, height: 10 });
    e = undo(e);
    expect(e.boxes).toHaveLength(1);
    expect(isCropped(e)).toBe(true);
    e = undo(e);
    expect(isCropped(e)).toBe(false);
    expect(e.boxes).toHaveLength(1);
  });
});

describe('batch', () => {
  it('knows which photos are done', () => {
    expect(isDone('saved')).toBe(true);
    expect(isDone('dropped')).toBe(true);
    expect(isDone('ready')).toBe(false);
    expect(isDone('error')).toBe(false);
  });

  it('moves to the next photo still to do, wrapping round', () => {
    expect(nextOpen(['saved', 'ready', 'checking'], 0)).toBe(1);
    expect(nextOpen(['ready', 'saved', 'dropped'], 2)).toBe(0);
    expect(nextOpen(['saved', 'dropped', 'saved'], 1)).toBe(-1);
    expect(nextOpen(['saved', 'error'], 1)).toBe(1);
  });

  it('counts what closing would lose', () => {
    expect(unsavedCount(['saved', 'dropped', 'ready', 'checking', 'error', 'waiting'])).toBe(4);
    expect(unsavedCount(['saved'])).toBe(0);
  });

  it('tray words and labels (S-24)', () => {
    expect(trayWord('checking')).toBe('Checking');
    expect(trayWord('waiting')).toBe('Checking');
    expect(trayWord('saving')).toBe('Checking');
    expect(trayWord('saved')).toBe('Saved');
    expect(trayWord('dropped')).toBe('Dropped');
    expect(trayWord('error')).toBe('Error');
    expect(trayWord('ready')).toBe('');
    expect(trayLabel(2, 4, 'saved')).toBe('Photo 2 of 4, saved');
    expect(trayLabel(1, 4, 'ready')).toBe('Photo 1 of 4');
    // A failed save shows Error on its tile (DESIGN.md 2.2).
    expect(trayWord('ready', true)).toBe('Error');
    expect(trayLabel(3, 4, 'ready', true)).toBe('Photo 3 of 4, error');
    expect(trayWord('saving', true)).toBe('Checking');
  });

  it('waits normally, then slowly after 10 s, then gives up after 60 s', () => {
    expect(waitStage(0)).toBe('normal');
    expect(waitStage(9_999)).toBe('normal');
    expect(waitStage(10_000)).toBe('slow');
    expect(waitStage(59_999)).toBe('slow');
    expect(waitStage(60_000)).toBe('timeout');
  });
});

describe('save errors (DESIGN.md 2.10)', () => {
  it('no answer: S-38, try again after checking the first try', () => {
    expect(saveFailure(0, 'Could not reach the backend')).toEqual({ message: S.noAnswer, next: 'retry-check' });
  });

  it('404: report gone or switch off, Close', () => {
    expect(saveFailure(404, 'Report not found')).toEqual({ message: `${S.reportGone}. ${S.reportGoneNext}`, next: 'close' });
    expect(saveFailure(404, 'Not found')).toEqual({ message: S.switchedOff, next: 'close' });
  });

  it('409: ten photos drops the rest; total size can be cropped; finalized closes', () => {
    expect(saveFailure(409, 'This report already has 10 photos.')).toEqual({ message: `${S.tooMany} ${S.restNotAdded}`, next: 'drop-all' });
    expect(saveFailure(409, 'This photo would take the report over 10 MB of photos.')).toEqual({
      message: 'This photo would take the report over 10 MB of photos.',
      next: 'crop-or-drop',
    });
    const fin = 'This report is finalized. Press Edit to reopen it before changing its photos.';
    expect(saveFailure(409, fin)).toEqual({ message: fin, next: 'close' });
    expect(saveFailure(409, '')).toEqual({ message: S.totalTooLarge, next: 'crop-or-drop' });
  });

  it('shows the server sentence for 413, 415, 422 and 500, with the design fallback', () => {
    expect(saveFailure(413, 'This photo is too large (over 5 MB).')).toEqual({ message: S.tooLarge, next: 'crop-or-drop' });
    expect(saveFailure(413, '')).toEqual({ message: S.tooLarge, next: 'crop-or-drop' });
    expect(saveFailure(415, '')).toEqual({ message: S.wrongType, next: 'drop' });
    expect(saveFailure(422, 'This image is too large to read.')).toEqual({ message: 'This image is too large to read.', next: 'drop' });
    expect(saveFailure(422, '')).toEqual({ message: S.unreadable, next: 'drop' });
    expect(saveFailure(500, '')).toEqual({ message: S.serverCheckFailed, next: 'retry' });
    expect(saveFailure(503, '')).toEqual({ message: S.noAnswer, next: 'retry' });
    expect(saveFailure(502, 'Bad gateway')).toEqual({ message: 'Bad gateway', next: 'retry' });
  });

  it('takes a photo as the first try only when it is the one new photo of the size sent', () => {
    const p = (id: string, width = 800, height = 600) => ({ id, width, height });
    const sent = { width: 800, height: 600 };
    expect(landedPhoto(['a', 'b'], [p('a'), p('b'), p('c')], sent)).toEqual(p('c'));
    expect(landedPhoto(['a', 'b'], [p('a'), p('b')], sent)).toBeNull();
    // Someone else's photo, another size: not this one, send again.
    expect(landedPhoto(['a'], [p('a'), p('x', 1200, 900)], sent)).toBeNull();
    // Two new photos of the same size: cannot tell which, so do not claim either.
    expect(landedPhoto(['a'], [p('a'), p('c'), p('d')], sent)).toBeNull();
    // Same count as before, but one photo was deleted and another added: decided by id, not count.
    expect(landedPhoto(['a', 'b'], [p('a'), p('c')], sent)).toEqual(p('c'));
    expect(landedPhoto([], [p('a', 600, 800)], sent)).toBeNull();
  });
});
