import { describe, expect, it } from 'vitest';
import {
  changeFailureText,
  indexAfterRemove,
  instrumentDeleteWhat,
  keyStep,
  photoCountPill,
  photosEnabled,
  reportDeleteText,
  serverBlurredText,
  skeletonCount,
  stepIndex,
  stripCountText,
  stripView,
  swipeStep,
  tileLabel,
  uploadFailure,
  viewerAlt,
  viewerControls,
  viewerPosition,
  W,
} from './photoStrip';

describe('the switch (AC-27a)', () => {
  it('is on unless /config says false', () => {
    expect(photosEnabled({ report_photos_enabled: true })).toBe(true);
    expect(photosEnabled({})).toBe(true);
    expect(photosEnabled({ report_photos_enabled: false })).toBe(false);
    expect(photosEnabled(null)).toBe(false);
  });
});

describe('what the report page shows', () => {
  it('shows nothing while the switch is off or not known', () => {
    for (const locked of [false, true]) {
      for (const count of [0, 3, null]) {
        expect(stripView(false, locked, count)).toBe('none');
        expect(stripView(null, locked, count)).toBe('none');
      }
    }
  });
  it('shows only Add photos on a report with no photos that is not finalized (AC-08)', () => {
    expect(stripView(true, false, 0)).toBe('button');
  });
  it('shows nothing on a finalized report with no photos (AC-02)', () => {
    expect(stripView(true, true, 0)).toBe('none');
  });
  it('shows the strip when there are photos, or when the count is not known yet', () => {
    expect(stripView(true, false, 3)).toBe('strip');
    expect(stripView(true, true, 3)).toBe('strip');
    expect(stripView(true, false, null)).toBe('strip');
  });
  it('counts "n of 10" while unlocked and "n photos" while locked (S-04, S-05)', () => {
    expect(stripCountText(3, false)).toBe('3 of 10 photos');
    expect(stripCountText(10, false)).toBe('10 of 10 photos');
    expect(stripCountText(1, true)).toBe('1 photo');
    expect(stripCountText(3, true)).toBe('3 photos');
  });
  it('draws at most 4 skeleton tiles', () => {
    expect(skeletonCount(2)).toBe(2);
    expect(skeletonCount(9)).toBe(4);
    expect(skeletonCount(null)).toBe(1);
    expect(skeletonCount(0)).toBe(0);
  });
});

describe('count pills (AC-10, S-67)', () => {
  it('names the photos only when there are some and the switch is on', () => {
    expect(photoCountPill(1, true)).toBe('1 photo');
    expect(photoCountPill(4, true)).toBe('4 photos');
    expect(photoCountPill(0, true)).toBeNull();
    expect(photoCountPill(undefined, true)).toBeNull();
    expect(photoCountPill(4, false)).toBeNull();
  });
});

describe('server blurred notice (S-52)', () => {
  it('says how many photos the server blurred', () => {
    expect(serverBlurredText(0)).toBeNull();
    expect(serverBlurredText(1)).toBe('1 photo had a face this browser missed. It was blurred when the photo was saved. Open it to check.');
    expect(serverBlurredText(2)).toMatch(/^2 photos had a face this browser missed\. /);
  });
});

describe('tiles and viewer words', () => {
  it('labels from 1', () => {
    expect(tileLabel(1, 5)).toBe('Open photo 2 of 5');
    expect(viewerPosition(0, 5)).toBe('Photo 1 of 5');
  });
  it('uses the caption as alt text, or S-55', () => {
    expect(viewerAlt('Pump seal', 1, 5)).toBe('Pump seal');
    expect(viewerAlt(null, 1, 5)).toBe('Photo 2 of 5, no caption');
    expect(viewerAlt('   ', 0, 1)).toBe('Photo 1 of 1, no caption');
  });
});

describe('viewer controls', () => {
  it('hides Previous and Next with one photo', () => {
    expect(viewerControls(0, 1, false).nav).toBe(false);
  });
  it('disables Previous on the first and Next on the last (no wrap-around)', () => {
    expect(viewerControls(0, 3, false)).toMatchObject({ nav: true, prevDisabled: true, nextDisabled: false });
    expect(viewerControls(1, 3, false)).toMatchObject({ prevDisabled: false, nextDisabled: false });
    expect(viewerControls(2, 3, false)).toMatchObject({ prevDisabled: false, nextDisabled: true });
  });
  it('offers Edit caption and Remove photo only while the report is not finalized (AC-02, AC-05)', () => {
    expect(viewerControls(0, 3, false).change).toBe(true);
    expect(viewerControls(0, 3, true).change).toBe(false);
  });
  it('steps without wrapping', () => {
    expect(stepIndex(0, -1, 3)).toBe(0);
    expect(stepIndex(0, 1, 3)).toBe(1);
    expect(stepIndex(2, 1, 3)).toBe(2);
    expect(stepIndex(0, 1, 0)).toBe(0);
  });
  it('moves with Left and Right only', () => {
    expect(keyStep('ArrowLeft')).toBe(-1);
    expect(keyStep('ArrowRight')).toBe(1);
    expect(keyStep('ArrowUp')).toBe(0);
    expect(keyStep('Enter')).toBe(0);
  });
  it('swipes at least 50 px, more sideways than up or down', () => {
    expect(swipeStep(-60, 10)).toBe(1);
    expect(swipeStep(60, 10)).toBe(-1);
    expect(swipeStep(-49, 0)).toBe(0);
    expect(swipeStep(-60, 70)).toBe(0);
    expect(swipeStep(-60, -60)).toBe(0);
  });
  it('shows the next photo after a remove, the previous one after the last, and closes when none is left', () => {
    expect(indexAfterRemove(0, 3)).toBe(0);
    expect(indexAfterRemove(1, 3)).toBe(1);
    expect(indexAfterRemove(2, 3)).toBe(1);
    expect(indexAfterRemove(0, 1)).toBeNull();
  });
});

describe('failures', () => {
  it('shows S-62 and S-66, or the server sentence for a report finalized meanwhile', () => {
    expect(changeFailureText('remove', 0, '')).toBe(W.removeFailed);
    expect(changeFailureText('remove', 500, 'boom')).toBe(W.removeFailed);
    expect(changeFailureText('caption', 404, 'Not found')).toBe(W.captionFailed);
    const finalized = 'This report is finalized. Press Edit to reopen it before changing its photos.';
    expect(changeFailureText('remove', 409, finalized)).toBe(finalized);
    expect(changeFailureText('caption', 409, finalized)).toBe(finalized);
    expect(changeFailureText('caption', 422, 'Caption is too long.')).toBe('Caption is too long.');
    expect(changeFailureText('remove', 422, 'x')).toBe(W.removeFailed);
  });
  it('maps the total-size 409 to S-45, crop or drop (API.md)', () => {
    expect(uploadFailure(409, 'This photo would take the report over 12 MB of photos.')).toEqual({
      message: 'This photo would take the report over 12 MB of photos.',
      next: 'crop-or-drop',
    });
    expect(uploadFailure(409, '')).toEqual({ message: 'This photo would take the report over 10 MB of photos.', next: 'crop-or-drop' });
    expect(uploadFailure(409, 'This report already has 10 photos.').next).toBe('drop-all');
  });
});

describe('delete confirms', () => {
  it('names the photos with the switch on (S-63, S-64)', () => {
    expect(reportDeleteText(true, 3, true)).toBe(
      'This report is finalized. Deleting it permanently removes it, its scan and its 3 photos from the service history. This cannot be undone.',
    );
    expect(reportDeleteText(false, 1, true)).toBe('Delete this report, its scan and its 1 photo permanently? This cannot be undone.');
  });
  it('keeps the old text with no photos or the switch off', () => {
    const finalizedOld = 'This report is finalized. Deleting it permanently removes it and its scan from the service history. This cannot be undone.';
    const otherOld = 'Delete this report and its scan permanently? This cannot be undone.';
    expect(reportDeleteText(true, 0, true)).toBe(finalizedOld);
    expect(reportDeleteText(true, 3, false)).toBe(finalizedOld);
    expect(reportDeleteText(false, undefined, true)).toBe(otherOld);
  });
  it('says photos in the instrument delete only with the switch on', () => {
    expect(instrumentDeleteWhat(true)).toBe('their scans and photos');
    expect(instrumentDeleteWhat(false)).toBe('their scans');
  });
});
