const TAP_SLOP = 10;
const DOUBLE_TAP_SLOP = 32;
const DOUBLE_TAP_INTERVAL = 300;

type Point = { x: number; y: number };
type Tap = Point & { time: number };

export function createScanTapTracker() {
  let start: Tap | undefined;
  let previous: Tap | undefined;

  function cancel() {
    start = undefined;
    previous = undefined;
  }

  return {
    start(point: Point, time: number) {
      start = { ...point, time };
    },
    move(point: Point) {
      if (start && Math.hypot(start.x - point.x, start.y - point.y) > TAP_SLOP) cancel();
    },
    end(point: Point, time: number) {
      const down = start;
      start = undefined;
      if (!down || time - down.time > DOUBLE_TAP_INTERVAL || Math.hypot(down.x - point.x, down.y - point.y) > TAP_SLOP) {
        cancel();
        return false;
      }
      if (previous && time - previous.time < DOUBLE_TAP_INTERVAL
        && Math.hypot(previous.x - point.x, previous.y - point.y) <= DOUBLE_TAP_SLOP) {
        previous = undefined;
        return true;
      }
      previous = { ...point, time };
      return false;
    },
    cancel,
  };
}

export function getScanFitPageZoom(viewWidth: number, viewHeight: number, pageWidth: number, pageHeight: number) {
  if (viewWidth <= 0 || viewHeight <= 0 || pageWidth <= 0 || pageHeight <= 0) return undefined;
  return Math.min(1, viewHeight * pageWidth / (viewWidth * pageHeight));
}
