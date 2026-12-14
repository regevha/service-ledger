// Pure parts of the report page's photo strip and viewer (report photos SL-170: AC-02, AC-05, AC-07,
// AC-08, AC-09, AC-10, AC-27a; DESIGN.md sections 1 and 3 to 5). Plain data and arithmetic, so it
// runs in Vitest's node environment (no jsdom, issue #512).

import { MAX_PHOTOS, saveFailure, type SaveFailure } from './photoEdit';

/** A swipe must move at least this far sideways (CSS px) to change the photo (DESIGN.md 4). */
export const SWIPE_MIN = 50;
/** Skeleton tiles shown at most while the list loads (DESIGN.md 3.1). */
export const MAX_SKELETONS = 4;

// ---------------------------------------------------------------------------------------------
// Words (DESIGN.md section 9)

export const W = {
  heading: 'Photos',
  listFailed: 'Photos could not be loaded.', // S-50
  thumbMissing: 'Photo not available', // S-51
  photoFailed: 'This photo could not be loaded.', // S-53
  removeConfirm: 'Remove this photo from the report? The photo and its thumbnail are deleted for good. This cannot be undone.', // S-60
  removed: 'Photo removed', // S-61
  removeFailed: 'The photo could not be removed. Try again.', // S-62
  captionSaved: 'Caption saved', // S-65
  captionFailed: 'The caption could not be saved. Try again.', // S-66
  loading: 'Loading photos…',
} as const;

function photos(n: number): string {
  return n === 1 ? '1 photo' : `${n} photos`;
}

/** The switch (AC-27a): only an explicit false turns photos off; an older backend without the field reads as on. */
export function photosEnabled(config: { report_photos_enabled?: boolean } | null | undefined): boolean {
  return !!config && config.report_photos_enabled !== false;
}

/** The count beside the heading: S-04 while photos can change, S-05 while the report is finalized. */
export function stripCountText(n: number, locked: boolean): string {
  return locked ? photos(n) : `${n} of ${MAX_PHOTOS} photos`;
}

/** S-67, the pill on the report history and the reports list; null for no pill (no photos, or the switch off). */
export function photoCountPill(count: number | null | undefined, enabled: boolean): string | null {
  if (!enabled || !count || count <= 0) return null;
  return photos(count);
}

/** S-52, above the strip after a batch in which the server blurred a face this browser missed; null for none. */
export function serverBlurredText(n: number): string | null {
  if (n <= 0) return null;
  const head = n === 1 ? '1 photo had a face this browser missed.' : `${n} photos had a face this browser missed.`;
  return `${head} It was blurred when the photo was saved. Open it to check.`;
}

// ---------------------------------------------------------------------------------------------
// What the report page shows (DESIGN.md 1, the table "What shows, by state")

export type StripView =
  /** Nothing at all: the switch is off (or not known yet), or a finalized report has no photos. */
  | 'none'
  /** Only the Add photos button: no heading, no empty box (AC-08). */
  | 'button'
  /** Heading, count and strip (Add photos beside the heading only when not locked). */
  | 'strip';

/**
 * What the photo block shows. `count` is the number of photos known so far (from the report, or the
 * list once loaded); null when not known (an older backend sends no count), which shows the strip so
 * the list is asked for.
 */
export function stripView(enabled: boolean | null, locked: boolean, count: number | null): StripView {
  if (enabled !== true) return 'none';
  if (count === 0) return locked ? 'none' : 'button';
  return 'strip';
}

/** Skeleton tiles while the list loads: as many as the report says it has, at most 4 (DESIGN.md 3.1). */
export function skeletonCount(count: number | null): number {
  if (count === null) return 1;
  return Math.max(0, Math.min(MAX_SKELETONS, count));
}

// ---------------------------------------------------------------------------------------------
// Tiles and viewer

/** "Open photo 2 of 5" (index from 0). */
export function tileLabel(index: number, total: number): string {
  return `Open photo ${index + 1} of ${total}`;
}

/** "Photo 2 of 5": the viewer's top bar and its dialog label. */
export function viewerPosition(index: number, total: number): string {
  return `Photo ${index + 1} of ${total}`;
}

/** The full photo's alt text: the caption, or S-55. */
export function viewerAlt(caption: string | null | undefined, index: number, total: number): string {
  const c = caption?.trim();
  return c ? c : `${viewerPosition(index, total)}, no caption`;
}

export type ViewerControls = {
  /** Previous and Next are shown (more than one photo). */
  nav: boolean;
  prevDisabled: boolean;
  nextDisabled: boolean;
  /** Edit caption and Remove photo are shown (the report is not finalized, AC-02). */
  change: boolean;
};

/** Which viewer controls show: no wrap-around; with one photo no Previous or Next; nothing that changes a finalized report. */
export function viewerControls(index: number, total: number, locked: boolean): ViewerControls {
  return {
    nav: total > 1,
    prevDisabled: index <= 0,
    nextDisabled: index >= total - 1,
    change: !locked,
  };
}

/** One step from `index`, kept inside 0 .. total - 1 (no wrap-around). */
export function stepIndex(index: number, delta: number, total: number): number {
  if (total <= 0) return 0;
  return Math.max(0, Math.min(total - 1, index + delta));
}

/** Left and Right arrows step through the photos; any other key: 0. */
export function keyStep(key: string): -1 | 0 | 1 {
  if (key === 'ArrowLeft') return -1;
  if (key === 'ArrowRight') return 1;
  return 0;
}

/**
 * A finished swipe: +1 for the next photo (finger moved left), -1 for the previous one (moved right),
 * 0 when it was too short or more up and down than sideways (DESIGN.md 4).
 */
export function swipeStep(dx: number, dy: number): -1 | 0 | 1 {
  if (Math.abs(dx) < SWIPE_MIN || Math.abs(dx) <= Math.abs(dy)) return 0;
  return dx < 0 ? 1 : -1;
}

/**
 * The photo shown after the one at `index` was removed, out of `totalBefore`: the next one (now at the
 * same index), the previous one if it was the last, or null when none is left (the viewer closes).
 */
export function indexAfterRemove(index: number, totalBefore: number): number | null {
  const left = totalBefore - 1;
  if (left <= 0) return null;
  return Math.min(index, left - 1);
}

// ---------------------------------------------------------------------------------------------
// Failures

/**
 * Removing a photo or saving its caption failed (`status` 0: no answer). A 409 means the report was
 * finalized meanwhile: the server's sentence says to press Edit. A 422 on a caption is the server's
 * own reason (too long). Anything else: S-62 or S-66.
 */
export function changeFailureText(action: 'remove' | 'caption', status: number, detail: string): string {
  if (status === 409 && detail) return detail;
  if (action === 'caption' && status === 422 && detail) return detail;
  return action === 'remove' ? W.removeFailed : W.captionFailed;
}

/**
 * An upload refused by the server, as the editor started from this strip shows it (photoEdit.saveFailure).
 * The total-size 409 shows S-45 with the server's own sentence (it names the setting in MB), or the
 * 10 MB fallback when the detail is empty; the person crops the photo or drops it.
 */
export function uploadFailure(status: number, detail: string): SaveFailure {
  return saveFailure(status, detail);
}

// ---------------------------------------------------------------------------------------------
// Delete confirms that name the photos (DESIGN.md 3.3, decisions 3 and 4)

/** The report delete confirm: S-63 / S-64 with photos and the switch on, else the text as before. */
export function reportDeleteText(finalized: boolean, photoCount: number | null | undefined, enabled: boolean): string {
  const n = enabled && photoCount && photoCount > 0 ? photoCount : 0;
  const tail = 'This cannot be undone.';
  if (n > 0) {
    const what = n === 1 ? '1 photo' : `${n} photos`;
    return finalized
      ? `This report is finalized. Deleting it permanently removes it, its scan and its ${what} from the service history. ${tail}`
      : `Delete this report, its scan and its ${what} permanently? ${tail}`;
  }
  return finalized
    ? `This report is finalized. Deleting it permanently removes it and its scan from the service history. ${tail}`
    : `Delete this report and its scan permanently? ${tail}`;
}

/** The end of the instrument delete sentence: "their scans" or, with the switch on, "their scans and photos". */
export function instrumentDeleteWhat(enabled: boolean): string {
  return enabled ? 'their scans and photos' : 'their scans';
}
