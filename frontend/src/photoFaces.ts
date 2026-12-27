// Face blurring in the browser, before a report photo is uploaded (report photos AC-11, AC-11a,
// AC-11b, AC-12). Works on a canvas, so a photo from the camera, the phone's library or a desktop
// file all take the same path.
//
// Detector: the YuNet model from the OpenCV model zoo (face_detection_yunet_2023mar.onnx, MIT), run
// with onnxruntime-web on WebAssembly. The server check (SL-161) uses the same model file. The
// model is served by the app from public/face-detector/, the WebAssembly file is bundled by Vite
// as a hashed asset of the app: nothing is fetched from outside the app. The runtime is imported
// on first use only, so the main bundle does not grow.
//
// Rules from the report-photos plan ("Conventions"): a low score threshold on purpose (0.3), so an
// unsure face is still blurred; the blurred box is the detected box grown by 40% on every side
// (the whole head, with a margin); detection runs on the whole photo and again on four overlapping
// tiles, so small faces in the background are found; overlapping boxes are merged; the pixels in a
// box are replaced (a coarse pixelation, then a strong blur), not covered by an overlay.

/** An area of the photo in pixels: whole numbers, inside the photo. */
export type Box = { x: number; y: number; width: number; height: number };

/** A detection in photo pixels, before it is grown; `score` is the detector's confidence (0..1). */
export type Detection = { x: number; y: number; width: number; height: number; score: number };

/** The part of the photo one detector pass looks at, in photo pixels. */
export type Region = { x: number; y: number; width: number; height: number };

/** RGBA pixels, laid out like the browser's ImageData. */
export type Pixels = { data: Uint8ClampedArray; width: number; height: number };

export const SCORE_THRESHOLD = 0.3;
export const GROW = 0.4;
/** Each tile covers this share of the photo's width and height; the four tiles overlap in the middle. */
export const TILE_SHARE = 0.55;
/** The model's fixed input size (1 x 3 x 640 x 640). */
export const INPUT_SIZE = 640;
const STRIDES = [8, 16, 32] as const;
const NMS_IOU = 0.3;

export const MODEL_URL = `${import.meta.env.BASE_URL}face-detector/face_detection_yunet_2023mar.onnx`;

/** The reason a photo can't be checked here; the caller refuses to upload (AC-11a). */
export class FaceDetectionUnavailable extends Error {
  constructor(cause?: unknown) {
    super('Face detection cannot run in this browser.', { cause });
    this.name = 'FaceDetectionUnavailable';
  }
}

// ---------------------------------------------------------------------------------------------
// Geometry

/** A box with whole-pixel edges (growing outwards), cut to the photo; width or height may be 0. */
export function clipBox(x: number, y: number, width: number, height: number, imgW: number, imgH: number): Box {
  const x0 = Math.max(0, Math.min(imgW, Math.floor(x)));
  const y0 = Math.max(0, Math.min(imgH, Math.floor(y)));
  const x1 = Math.max(0, Math.min(imgW, Math.ceil(x + width)));
  const y1 = Math.max(0, Math.min(imgH, Math.ceil(y + height)));
  return { x: x0, y: y0, width: Math.max(0, x1 - x0), height: Math.max(0, y1 - y0) };
}

/** The area to blur for a detected face: grown by `grow` of its width and height on every side, clipped. */
export function growBox(box: { x: number; y: number; width: number; height: number }, imgW: number, imgH: number, grow = GROW): Box {
  const dx = box.width * grow;
  const dy = box.height * grow;
  return clipBox(box.x - dx, box.y - dy, box.width + 2 * dx, box.height + 2 * dy, imgW, imgH);
}

/** The whole photo, then four overlapping tiles (top left, top right, bottom left, bottom right). */
export function passRegions(width: number, height: number, share = TILE_SHARE): Region[] {
  const whole = { x: 0, y: 0, width, height };
  const tw = Math.round(width * share);
  const th = Math.round(height * share);
  if (tw >= width && th >= height) return [whole];
  return [
    whole,
    { x: 0, y: 0, width: tw, height: th },
    { x: width - tw, y: 0, width: tw, height: th },
    { x: 0, y: height - th, width: tw, height: th },
    { x: width - tw, y: height - th, width: tw, height: th },
  ];
}

/** How a region is drawn into the model's square input: scaled to fit, at the top left. */
export function inputScale(region: Region, size = INPUT_SIZE): number {
  return Math.min(size / region.width, size / region.height);
}

type Rect = { x: number; y: number; width: number; height: number };

function intersection(a: Rect, b: Rect): number {
  const w = Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x);
  const h = Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y);
  return w > 0 && h > 0 ? w * h : 0;
}

export function iou(a: Rect, b: Rect): number {
  const inter = intersection(a, b);
  if (!inter) return 0;
  return inter / (a.width * a.height + b.width * b.height - inter);
}

/** Non-maximum suppression within one pass: the best-scoring box of each cluster. */
export function nms(dets: Detection[], threshold = NMS_IOU): Detection[] {
  const sorted = [...dets].sort((a, b) => b.score - a.score);
  const kept: Detection[] = [];
  for (const d of sorted) if (kept.every((k) => iou(k, d) <= threshold)) kept.push(d);
  return kept;
}

/** Two detections of the same face: they overlap a lot, or one lies mostly inside the other (a face cut by a tile edge). */
function sameFace(a: Rect, b: Rect): boolean {
  const inter = intersection(a, b);
  if (!inter) return false;
  const smaller = Math.min(a.width * a.height, b.width * b.height);
  return iou(a, b) >= NMS_IOU || inter >= 0.5 * smaller;
}

/**
 * Detections from all passes, merged: boxes of the same face become one box covering both (so the
 * blur only ever grows), keeping the higher score. Runs until nothing more merges.
 */
export function mergeDetections(dets: Detection[]): Detection[] {
  let boxes = dets.map((d) => ({ ...d }));
  let merged = true;
  while (merged) {
    merged = false;
    const out: Detection[] = [];
    for (const d of boxes) {
      const hit = out.find((o) => sameFace(o, d));
      if (!hit) {
        out.push(d);
        continue;
      }
      const x1 = Math.max(hit.x + hit.width, d.x + d.width);
      const y1 = Math.max(hit.y + hit.height, d.y + d.height);
      hit.x = Math.min(hit.x, d.x);
      hit.y = Math.min(hit.y, d.y);
      hit.width = x1 - hit.x;
      hit.height = y1 - hit.y;
      hit.score = Math.max(hit.score, d.score);
      merged = true;
    }
    boxes = out;
  }
  return boxes;
}

// ---------------------------------------------------------------------------------------------
// Model input and output (YuNet 2023mar, as OpenCV's FaceDetectorYN feeds and decodes it)

/** RGBA input pixels (INPUT_SIZE square) to the model's tensor: 1 x 3 x H x W, BGR, values 0..255. */
export function toInputTensor(rgba: Uint8ClampedArray, size = INPUT_SIZE): Float32Array {
  const plane = size * size;
  const out = new Float32Array(3 * plane);
  for (let i = 0; i < plane; i++) {
    out[i] = rgba[i * 4 + 2]; // B
    out[plane + i] = rgba[i * 4 + 1]; // G
    out[2 * plane + i] = rgba[i * 4]; // R
  }
  return out;
}

/** The model's outputs by name: cls_8, obj_8, bbox_8, and the same for strides 16 and 32. */
export type ModelOutputs = Record<string, Float32Array>;

const clamp01 = (v: number) => Math.min(1, Math.max(0, v));

/** Faces from one pass, in photo pixels, at or above the threshold, after NMS. */
export function decodeOutputs(out: ModelOutputs, region: Region, threshold = SCORE_THRESHOLD, size = INPUT_SIZE): Detection[] {
  const scale = inputScale(region, size);
  const dets: Detection[] = [];
  for (const stride of STRIDES) {
    const cls = out[`cls_${stride}`];
    const obj = out[`obj_${stride}`];
    const bbox = out[`bbox_${stride}`];
    if (!cls || !obj || !bbox) throw new Error(`Face model output for stride ${stride} is missing.`);
    const cols = size / stride;
    for (let i = 0; i < cls.length; i++) {
      const score = Math.sqrt(clamp01(cls[i]) * clamp01(obj[i]));
      if (!(score >= threshold)) continue;
      const r = Math.floor(i / cols);
      const c = i % cols;
      const cx = (c + bbox[i * 4]) * stride;
      const cy = (r + bbox[i * 4 + 1]) * stride;
      const w = Math.exp(bbox[i * 4 + 2]) * stride;
      const h = Math.exp(bbox[i * 4 + 3]) * stride;
      if (!Number.isFinite(cx + cy + w + h)) continue;
      dets.push({ x: region.x + (cx - w / 2) / scale, y: region.y + (cy - h / 2) / scale, width: w / scale, height: h / scale, score });
    }
  }
  return nms(dets);
}

// ---------------------------------------------------------------------------------------------
// The blur

/** Pixelation block size for a box: about ten blocks across its long side, at least 6 px. */
export function blockSize(box: Box): number {
  return Math.max(6, Math.round(Math.max(box.width, box.height) / 10));
}

function boxBlurPass(buf: Float32Array, w: number, h: number, radius: number, horizontal: boolean): void {
  const lines = horizontal ? h : w;
  const len = horizontal ? w : h;
  const step = horizontal ? 4 : w * 4;
  const line = new Float32Array(len);
  for (let l = 0; l < lines; l++) {
    const base = horizontal ? l * w * 4 : l * 4;
    for (let ch = 0; ch < 3; ch++) {
      for (let i = 0; i < len; i++) line[i] = buf[base + i * step + ch];
      // Running sum over [i - radius, i + radius], edges repeated (reads only inside the box).
      let sum = 0;
      for (let k = -radius; k <= radius; k++) sum += line[Math.min(len - 1, Math.max(0, k))];
      const n = 2 * radius + 1;
      for (let i = 0; i < len; i++) {
        buf[base + i * step + ch] = sum / n;
        sum += line[Math.min(len - 1, i + radius + 1)] - line[Math.max(0, i - radius)];
      }
    }
  }
}

/**
 * Replaces the pixels inside `box` in place: a coarse pixelation (each block becomes its average),
 * then three box-blur passes each way. Only pixels inside the box are read or written, so the rest
 * of the photo is unchanged and nothing of the original box survives beyond the block averages.
 * Colour channels only: alpha is left as it is (a photo is opaque).
 */
export function blurPixels(img: Pixels, box: Box): void {
  const b = clipBox(box.x, box.y, box.width, box.height, img.width, img.height);
  if (!b.width || !b.height) return;
  const { width: w, height: h } = b;
  const buf = new Float32Array(w * h * 4);
  const block = blockSize(b);
  for (let by = 0; by < h; by += block) {
    for (let bx = 0; bx < w; bx += block) {
      const bw = Math.min(block, w - bx);
      const bh = Math.min(block, h - by);
      const sum = [0, 0, 0];
      for (let y = 0; y < bh; y++) {
        for (let x = 0; x < bw; x++) {
          const p = ((b.y + by + y) * img.width + b.x + bx + x) * 4;
          for (let ch = 0; ch < 3; ch++) sum[ch] += img.data[p + ch];
        }
      }
      const n = bw * bh;
      for (let y = 0; y < bh; y++) {
        for (let x = 0; x < bw; x++) {
          const q = ((by + y) * w + bx + x) * 4;
          for (let ch = 0; ch < 3; ch++) buf[q + ch] = sum[ch] / n;
        }
      }
    }
  }
  const radius = Math.max(1, Math.min(block, Math.floor(Math.max(w, h) / 2)));
  for (let pass = 0; pass < 3; pass++) {
    boxBlurPass(buf, w, h, radius, true);
    boxBlurPass(buf, w, h, radius, false);
  }
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const p = ((b.y + y) * img.width + b.x + x) * 4;
      const q = (y * w + x) * 4;
      for (let ch = 0; ch < 3; ch++) img.data[p + ch] = Math.round(buf[q + ch]);
    }
  }
}

/** Blurs one box of a canvas in place, the same way as a detected face (also for a box the person draws, AC-17). */
export function blurBox(canvas: HTMLCanvasElement | OffscreenCanvas, box: Box): void {
  const b = clipBox(box.x, box.y, box.width, box.height, canvas.width, canvas.height);
  if (!b.width || !b.height) return;
  const ctx = canvas.getContext('2d') as CanvasRenderingContext2D | OffscreenCanvasRenderingContext2D | null;
  if (!ctx) throw new Error('This browser cannot edit images.');
  const img = ctx.getImageData(b.x, b.y, b.width, b.height);
  blurPixels(img, { x: 0, y: 0, width: b.width, height: b.height });
  ctx.putImageData(img, b.x, b.y);
}

// ---------------------------------------------------------------------------------------------
// The detector

/** The parts of an onnxruntime session this module uses. */
export type Session = { run(feeds: Record<string, unknown>): Promise<Record<string, { data: unknown }>> };

export type FaceDetector = {
  /** Faces in the canvas, as the areas to blur (grown, clipped, merged). */
  detect(canvas: HTMLCanvasElement | OffscreenCanvas): Promise<Box[]>;
};

type Canvas2D = { canvas: HTMLCanvasElement | OffscreenCanvas; ctx: CanvasRenderingContext2D | OffscreenCanvasRenderingContext2D };

function workCanvas(size: number): Canvas2D {
  const canvas: HTMLCanvasElement | OffscreenCanvas =
    typeof OffscreenCanvas !== 'undefined' ? new OffscreenCanvas(size, size) : Object.assign(document.createElement('canvas'), { width: size, height: size });
  const ctx = canvas.getContext('2d', { willReadFrequently: true }) as Canvas2D['ctx'] | null;
  if (!ctx) throw new Error('This browser cannot read image pixels.');
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = 'high'; // averages when shrinking, so small faces keep their shape
  return { canvas, ctx };
}

/** A detector around a loaded session; `makeTensor` builds the model's input tensor. */
export function createDetector(session: Session, makeTensor: (data: Float32Array) => unknown): FaceDetector {
  let work: Canvas2D | null = null;
  return {
    async detect(source) {
      work ??= workCanvas(INPUT_SIZE);
      const { ctx } = work;
      const all: Detection[] = [];
      for (const region of passRegions(source.width, source.height)) {
        const s = inputScale(region);
        ctx.fillStyle = '#000';
        ctx.fillRect(0, 0, INPUT_SIZE, INPUT_SIZE);
        ctx.drawImage(source, region.x, region.y, region.width, region.height, 0, 0, region.width * s, region.height * s);
        const pixels = ctx.getImageData(0, 0, INPUT_SIZE, INPUT_SIZE).data;
        const result = await session.run({ input: makeTensor(toInputTensor(pixels)) });
        const out: ModelOutputs = {};
        for (const [name, tensor] of Object.entries(result)) out[name] = tensor.data as Float32Array;
        all.push(...decodeOutputs(out, region));
      }
      return mergeDetections(all).map((d) => growBox(d, source.width, source.height));
    },
  };
}

let loading: Promise<FaceDetector> | null = null;

async function load(): Promise<FaceDetector> {
  if (typeof WebAssembly === 'undefined') throw new Error('This browser has no WebAssembly.');
  // Loaded here, on first use, so screens without photos do not download the runtime.
  const [ort, wasm] = await Promise.all([import('onnxruntime-web/wasm'), import('onnxruntime-web/ort-wasm-simd-threaded.wasm?url')]);
  ort.env.wasm.wasmPaths = { wasm: wasm.default };
  ort.env.wasm.numThreads = 1; // threads need cross-origin isolation, which the app does not set
  ort.env.wasm.proxy = false;
  const response = await fetch(MODEL_URL);
  if (!response.ok) throw new Error(`The face model did not load (HTTP ${response.status}).`);
  const model = new Uint8Array(await response.arrayBuffer());
  const session = await ort.InferenceSession.create(model, { executionProviders: ['wasm'], graphOptimizationLevel: 'all' });
  const makeTensor = (data: Float32Array) => new ort.Tensor('float32', data, [1, 3, INPUT_SIZE, INPUT_SIZE]);
  // One run on a blank input, so a runtime that loads but cannot run fails here, not on the first photo.
  const check = await session.run({ input: makeTensor(new Float32Array(3 * INPUT_SIZE * INPUT_SIZE)) });
  if (!check.cls_8 || !check.obj_8 || !check.bbox_8) throw new Error('The face model gave an unexpected answer.');
  return createDetector(session as unknown as Session, makeTensor);
}

/**
 * Loads the face detector once (later calls share it). Rejects with FaceDetectionUnavailable when
 * detection cannot run in this browser: no WebAssembly, the runtime or the model fails to load, or
 * a test run fails. The caller must then refuse to upload the photo (AC-11a). A failure is not
 * kept, so a later call tries again.
 */
export function loadFaceDetector(): Promise<FaceDetector> {
  loading ??= load().catch((err: unknown) => {
    loading = null;
    throw new FaceDetectionUnavailable(err);
  });
  return loading;
}

/**
 * Finds faces in the canvas and blurs each one in place (AC-11, AC-12). Returns the boxes it
 * blurred, for the preview's markers (AC-13). Rejects when detection cannot run (AC-11a) or fails
 * on this photo: the caller must not upload the photo then.
 */
export async function blurFaces(canvas: HTMLCanvasElement | OffscreenCanvas): Promise<Box[]> {
  const detector = await loadFaceDetector();
  const boxes = await detector.detect(canvas);
  for (const box of boxes) blurBox(canvas, box);
  return boxes;
}
