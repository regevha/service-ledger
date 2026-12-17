import { describe, expect, it } from 'vitest';
import { createScanTapTracker, getScanFitPageZoom } from './scanZoom';

describe('scan double tap', () => {
  const origin = { x: 50, y: 100 };

  it('recognizes two nearby taps and clears the pair', () => {
    const tracker = createScanTapTracker();
    tracker.start(origin, 0);
    expect(tracker.end(origin, 40)).toBe(false);
    tracker.start({ x: 60, y: 100 }, 100);
    expect(tracker.end({ x: 60, y: 100 }, 140)).toBe(true);
    tracker.start(origin, 190);
    expect(tracker.end(origin, 230)).toBe(false);
  });

  it('leaves quick consecutive swipes as pans', () => {
    const tracker = createScanTapTracker();
    tracker.start(origin, 0);
    tracker.move({ x: 110, y: 100 });
    expect(tracker.end(origin, 80)).toBe(false);
    tracker.start(origin, 100);
    expect(tracker.end({ x: 50, y: 180 }, 160)).toBe(false);
    tracker.start(origin, 200);
    expect(tracker.end(origin, 240)).toBe(false);
  });

  it('drops the tap sequence when touch is cancelled or becomes a pinch', () => {
    const tracker = createScanTapTracker();
    tracker.start(origin, 0);
    expect(tracker.end(origin, 40)).toBe(false);
    tracker.start(origin, 100);
    tracker.cancel();
    expect(tracker.end(origin, 140)).toBe(false);
    tracker.start(origin, 180);
    expect(tracker.end(origin, 200)).toBe(false);
  });

  it('requires nearby taps and excludes a held touch', () => {
    const tracker = createScanTapTracker();
    tracker.start(origin, 0);
    expect(tracker.end(origin, 40)).toBe(false);
    const far = { x: 150, y: 150 };
    tracker.start(far, 100);
    expect(tracker.end(far, 140)).toBe(false);
    tracker.start(far, 180);
    expect(tracker.end(far, 600)).toBe(false);
  });
});

describe('fit scan page', () => {
  it('shrinks a portrait page to the visible height', () => {
    expect(getScanFitPageZoom(400, 300, 600, 900)).toBe(0.5);
  });

  it('keeps a short page within the visible width', () => {
    expect(getScanFitPageZoom(400, 300, 1200, 600)).toBe(1);
  });

  it('waits for loaded dimensions and a visible viewer', () => {
    expect(getScanFitPageZoom(400, 300, 0, 0)).toBeUndefined();
    expect(getScanFitPageZoom(400, 0, 600, 900)).toBeUndefined();
  });
});
