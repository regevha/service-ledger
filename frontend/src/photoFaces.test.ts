import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  INPUT_SIZE,
  blockSize,
  blurBox,
  blurPixels,
  clipBox,
  createDetector,
  decodeOutputs,
  growBox,
  inputScale,
  iou,
  mergeDetections,
  nms,
  passRegions,
  toInputTensor,
  type Detection,
  type ModelOutputs,
  type Pixels,
  type Session,
} from './photoFaces'

// The runtime is mocked here: these tests never load WebAssembly or the model.
const ortMock = vi.hoisted(() => ({
  create: vi.fn(),
  env: { wasm: {} as Record<string, unknown> },
}))
vi.mock('onnxruntime-web/wasm', () => ({
  env: ortMock.env,
  InferenceSession: { create: ortMock.create },
  Tensor: class {
    type: string
    data: Float32Array
    dims: number[]
    constructor(type: string, data: Float32Array, dims: number[]) {
      this.type = type
      this.data = data
      this.dims = dims
    }
  },
}))

// --- small helpers ------------------------------------------------------------------------------

function noise(width: number, height: number, seed = 1): Pixels {
  const data = new Uint8ClampedArray(width * height * 4)
  let s = seed
  for (let i = 0; i < data.length; i++) {
    s = (s * 1103515245 + 12345) & 0x7fffffff
    data[i] = i % 4 === 3 ? 255 : s % 256
  }
  return { data, width, height }
}

function inside(b: { x: number; y: number; width: number; height: number }, x: number, y: number) {
  return x >= b.x && x < b.x + b.width && y >= b.y && y < b.y + b.height
}

/** Model outputs with nothing found, and one anchor set at stride 8 (row r, column c). */
function outputsWith(anchor?: { r: number; c: number; score: number; bbox: [number, number, number, number] }): ModelOutputs {
  const out: ModelOutputs = {}
  for (const stride of [8, 16, 32]) {
    const n = (INPUT_SIZE / stride) ** 2
    out[`cls_${stride}`] = new Float32Array(n)
    out[`obj_${stride}`] = new Float32Array(n)
    out[`bbox_${stride}`] = new Float32Array(n * 4)
  }
  if (anchor) {
    const i = anchor.r * (INPUT_SIZE / 8) + anchor.c
    out.cls_8[i] = anchor.score
    out.obj_8[i] = anchor.score // score = sqrt(cls * obj)
    out.bbox_8.set(anchor.bbox, i * 4)
  }
  return out
}

/** A canvas stand-in over RGBA pixels: the 2D calls this module makes, nothing more. */
class FakeCanvas {
  width: number
  height: number
  data: Uint8ClampedArray
  draws: number[][] = []
  pixelsOf = () => this
  constructor(width: number, height: number, data?: Uint8ClampedArray) {
    this.width = width
    this.height = height
    this.data = data ?? new Uint8ClampedArray(width * height * 4)
  }
  getContext() {
    const c = this.pixelsOf()
    return {
      fillStyle: '',
      imageSmoothingEnabled: false,
      imageSmoothingQuality: 'low',
      fillRect() {},
      drawImage(_src: unknown, ...args: number[]) {
        c.draws.push(args)
      },
      getImageData(x: number, y: number, w: number, h: number) {
        const d = new Uint8ClampedArray(w * h * 4)
        for (let j = 0; j < h; j++) d.set(c.data.subarray(((y + j) * c.width + x) * 4, ((y + j) * c.width + x + w) * 4), j * w * 4)
        return { data: d, width: w, height: h }
      },
      putImageData(img: Pixels, x: number, y: number) {
        for (let j = 0; j < img.height; j++) c.data.set(img.data.subarray(j * img.width * 4, (j + 1) * img.width * 4), ((y + j) * c.width + x) * 4)
      },
    }
  }
}

const asCanvas = (c: FakeCanvas) => c as unknown as HTMLCanvasElement

// --- geometry -----------------------------------------------------------------------------------

describe('clipBox and growBox', () => {
  it('rounds edges outwards and cuts the box to the photo', () => {
    expect(clipBox(10.6, 20.2, 5.1, 5.1, 100, 100)).toEqual({ x: 10, y: 20, width: 6, height: 6 })
    expect(clipBox(-10, -5, 30, 30, 15, 100)).toEqual({ x: 0, y: 0, width: 15, height: 25 })
    expect(clipBox(200, 200, 10, 10, 100, 100)).toEqual({ x: 100, y: 100, width: 0, height: 0 })
  })

  it('grows a face box by 40% of its size on every side (AC-12)', () => {
    expect(growBox({ x: 100, y: 200, width: 50, height: 100 }, 1000, 1000)).toEqual({ x: 80, y: 160, width: 90, height: 180 })
  })

  it('clips a grown box at the photo edges', () => {
    expect(growBox({ x: 5, y: 10, width: 100, height: 100 }, 120, 1000)).toEqual({ x: 0, y: 0, width: 120, height: 150 })
  })
})

describe('passRegions', () => {
  it('is the whole photo, then four overlapping tiles that cover it', () => {
    const [whole, ...tiles] = passRegions(2000, 1500)
    expect(whole).toEqual({ x: 0, y: 0, width: 2000, height: 1500 })
    expect(tiles).toHaveLength(4)
    expect(tiles[0]).toEqual({ x: 0, y: 0, width: 1100, height: 825 })
    expect(tiles[3]).toEqual({ x: 900, y: 675, width: 1100, height: 825 })
    // Every corner and the seams are inside at least one tile; the middle strip is in all four.
    for (const [x, y] of [[0, 0], [1999, 0], [0, 1499], [1999, 1499], [1000, 750], [950, 700], [1050, 800]])
      expect(tiles.some((t) => inside(t, x, y))).toBe(true)
    expect(tiles.every((t) => inside(t, 1000, 750))).toBe(true)
  })

  it('needs no tiles when a tile would be the whole photo', () => {
    expect(passRegions(1, 1)).toEqual([{ x: 0, y: 0, width: 1, height: 1 }])
  })

  it('scales a region to fit the model input', () => {
    expect(inputScale({ x: 0, y: 0, width: 2000, height: 1000 })).toBeCloseTo(0.32)
    expect(inputScale({ x: 0, y: 0, width: 300, height: 1280 })).toBeCloseTo(0.5)
  })
})

describe('overlap, nms and merging', () => {
  const det = (x: number, y: number, w: number, h: number, score = 0.9): Detection => ({ x, y, width: w, height: h, score })

  it('computes intersection over union', () => {
    expect(iou(det(0, 0, 10, 10), det(0, 0, 10, 10))).toBe(1)
    expect(iou(det(0, 0, 10, 10), det(5, 0, 10, 10))).toBeCloseTo(50 / 150)
    expect(iou(det(0, 0, 10, 10), det(10, 0, 10, 10))).toBe(0)
  })

  it('keeps the best box of each cluster in one pass', () => {
    const kept = nms([det(0, 0, 10, 10, 0.4), det(1, 1, 10, 10, 0.8), det(100, 100, 10, 10, 0.5)])
    expect(kept).toEqual([det(1, 1, 10, 10, 0.8), det(100, 100, 10, 10, 0.5)])
  })

  it('merges the same face from two passes into one box covering both', () => {
    expect(mergeDetections([det(100, 100, 50, 50, 0.6), det(110, 105, 50, 50, 0.9)])).toEqual([det(100, 100, 60, 55, 0.9)])
  })

  it('merges a face cut by a tile edge into the whole face', () => {
    // The tile saw only the left part: little IoU, but it lies inside the whole-photo box.
    expect(mergeDetections([det(100, 100, 100, 100, 0.8), det(100, 110, 30, 80, 0.4)])).toEqual([det(100, 100, 100, 100, 0.8)])
  })

  it('keeps separate faces separate, also faces that only touch', () => {
    const faces = [det(0, 0, 50, 50), det(50, 0, 50, 50), det(300, 300, 20, 20)]
    expect(mergeDetections(faces)).toEqual(faces)
  })

  it('keeps merging until nothing overlaps (a merge can create a new overlap)', () => {
    // The narrow box overlaps only the second face, which is merged into the first one after it.
    const merged = mergeDetections([det(0, 0, 100, 100), det(120, 0, 40, 100), det(50, 0, 100, 100)])
    expect(merged).toEqual([det(0, 0, 160, 100)])
  })
})

// --- model input and output ---------------------------------------------------------------------

describe('toInputTensor', () => {
  it('writes planes in B, G, R order, values 0..255, alpha dropped', () => {
    const rgba = new Uint8ClampedArray(4 * 4)
    rgba.set([10, 20, 30, 255, 40, 50, 60, 255, 70, 80, 90, 255, 1, 2, 3, 0])
    expect(Array.from(toInputTensor(rgba, 2))).toEqual([30, 60, 90, 3, 20, 50, 80, 2, 10, 40, 70, 1])
  })
})

describe('decodeOutputs', () => {
  const region = { x: 1000, y: 500, width: 1280, height: 1280 } // scale 0.5

  it('turns an anchor into a box in photo pixels', () => {
    const out = outputsWith({ r: 10, c: 20, score: 0.9, bbox: [0.5, 0.25, Math.log(4), Math.log(2)] })
    const [d] = decodeOutputs(out, region)
    // centre (20.5 * 8, 10.25 * 8) = (164, 82); size (32, 16) in input pixels; then / 0.5 and offset.
    expect(d.x).toBeCloseTo(1000 + (164 - 16) / 0.5)
    expect(d.y).toBeCloseTo(500 + (82 - 8) / 0.5)
    expect(d.width).toBeCloseTo(64)
    expect(d.height).toBeCloseTo(32)
    expect(d.score).toBeCloseTo(0.9)
  })

  it('counts an unsure face at 0.3 and drops one below it (AC-12)', () => {
    expect(decodeOutputs(outputsWith({ r: 1, c: 1, score: 0.3, bbox: [0, 0, 1, 1] }), region)).toHaveLength(1)
    expect(decodeOutputs(outputsWith({ r: 1, c: 1, score: 0.29, bbox: [0, 0, 1, 1] }), region)).toHaveLength(0)
    // A score exactly at the threshold counts (0.5 * 0.5 and its root are exact in float32).
    expect(decodeOutputs(outputsWith({ r: 1, c: 1, score: 0.5, bbox: [0, 0, 1, 1] }), region, 0.5)).toHaveLength(1)
  })

  it('clamps scores and skips boxes that are not numbers', () => {
    expect(decodeOutputs(outputsWith({ r: 1, c: 1, score: 1.7, bbox: [0, 0, 1, 1] }), region)[0].score).toBe(1)
    expect(decodeOutputs(outputsWith({ r: 1, c: 1, score: 0.9, bbox: [Number.NaN, 0, 1, 1] }), region)).toHaveLength(0)
  })

  it('fails loudly when an output is missing', () => {
    const out = outputsWith()
    delete out.bbox_32
    expect(() => decodeOutputs(out, region)).toThrow(/stride 32/)
  })
})

// --- the blur -----------------------------------------------------------------------------------

describe('blurPixels', () => {
  it('replaces the pixels inside the box and leaves every other pixel unchanged', () => {
    const img = noise(80, 60)
    const before = img.data.slice()
    const box = { x: 20, y: 10, width: 30, height: 25 }
    blurPixels(img, box)
    let changedInside = 0
    for (let y = 0; y < 60; y++) {
      for (let x = 0; x < 80; x++) {
        const p = (y * 80 + x) * 4
        const same = [0, 1, 2, 3].every((k) => img.data[p + k] === before[p + k])
        if (!inside(box, x, y)) expect(same, `pixel ${x},${y} outside the box changed`).toBe(true)
        else if (!same) changedInside++
      }
    }
    expect(changedInside).toBeGreaterThan(0.95 * 30 * 25)
  })

  it('leaves no detail: the box becomes smooth', () => {
    const img = noise(64, 64)
    blurPixels(img, { x: 0, y: 0, width: 64, height: 64 })
    let maxStep = 0
    for (let y = 0; y < 64; y++)
      for (let x = 1; x < 64; x++) maxStep = Math.max(maxStep, Math.abs(img.data[(y * 64 + x) * 4] - img.data[(y * 64 + x - 1) * 4]))
    expect(maxStep).toBeLessThan(8) // noise had steps up to 255
  })

  it('keeps nothing but block averages: two boxes with the same averages blur the same', () => {
    const a = noise(60, 60, 7)
    const b = { data: a.data.slice(), width: 60, height: 60 }
    // Swap two pixels inside the same pixelation block (block size 6 for a 60 px box).
    const p = (1 * 60 + 1) * 4
    const q = (4 * 60 + 3) * 4
    for (let k = 0; k < 3; k++) [b.data[p + k], b.data[q + k]] = [b.data[q + k], b.data[p + k]]
    expect(blockSize({ x: 0, y: 0, width: 60, height: 60 })).toBe(6)
    blurPixels(a, { x: 0, y: 0, width: 60, height: 60 })
    blurPixels(b, { x: 0, y: 0, width: 60, height: 60 })
    expect(b.data).toEqual(a.data)
  })

  it('leaves alpha as it is', () => {
    const img = noise(20, 20)
    for (let i = 3; i < img.data.length; i += 4) img.data[i] = 128
    blurPixels(img, { x: 0, y: 0, width: 20, height: 20 })
    for (let i = 3; i < img.data.length; i += 4) expect(img.data[i]).toBe(128)
  })

  it('clips a box that goes past the photo, and does nothing for an empty one', () => {
    const img = noise(30, 30)
    const before = img.data.slice()
    blurPixels(img, { x: 25, y: 25, width: 0, height: 10 })
    blurPixels(img, { x: 40, y: 40, width: 10, height: 10 })
    expect(img.data).toEqual(before)
    blurPixels(img, { x: 20, y: 20, width: 50, height: 50 })
    expect(img.data.subarray(0, 20 * 30 * 4)).toEqual(before.subarray(0, 20 * 30 * 4))
    expect(img.data).not.toEqual(before)
  })

  it('sizes blocks to about a tenth of the box, at least 6 px', () => {
    expect(blockSize({ x: 0, y: 0, width: 600, height: 300 })).toBe(60)
    expect(blockSize({ x: 0, y: 0, width: 20, height: 20 })).toBe(6)
  })
})

describe('blurBox', () => {
  it('blurs a box of a canvas in place, the rest unchanged', () => {
    const src = noise(50, 40)
    const canvas = new FakeCanvas(50, 40, src.data.slice())
    blurBox(asCanvas(canvas), { x: 10, y: 5, width: 20, height: 20 })
    const expected = { data: src.data.slice(), width: 50, height: 40 }
    blurPixels(expected, { x: 10, y: 5, width: 20, height: 20 })
    expect(canvas.data).toEqual(expected.data)
  })

  it('does nothing for a box outside the canvas', () => {
    const canvas = new FakeCanvas(10, 10, noise(10, 10).data)
    const before = canvas.data.slice()
    blurBox(asCanvas(canvas), { x: 20, y: 20, width: 5, height: 5 })
    expect(canvas.data).toEqual(before)
  })

  it('fails when the browser gives no 2D context', () => {
    const canvas = { width: 10, height: 10, getContext: () => null } as unknown as HTMLCanvasElement
    expect(() => blurBox(canvas, { x: 0, y: 0, width: 5, height: 5 })).toThrow(/cannot edit images/)
  })
})

// --- the detector -------------------------------------------------------------------------------

describe('createDetector', () => {
  beforeEach(() => vi.stubGlobal('OffscreenCanvas', FakeCanvas))
  afterEach(() => vi.unstubAllGlobals())

  it('runs the whole photo and four tiles, and returns grown, merged boxes in photo pixels', async () => {
    // Every pass reports the same face at input pixels (84..116, 84..116).
    const outputs = outputsWith({ r: 12, c: 12, score: 0.8, bbox: [0.5, 0.5, Math.log(4), Math.log(4)] })
    const feeds: unknown[] = []
    const session: Session = {
      run: vi.fn(async (f: Record<string, unknown>) => {
        feeds.push(f.input)
        return Object.fromEntries(Object.entries(outputs).map(([k, v]) => [k, { data: v }]))
      }),
    }
    const detector = createDetector(session, (data) => ({ data }))
    const photo = new FakeCanvas(1280, 1280)
    const boxes = await detector.detect(photo as unknown as OffscreenCanvas)
    expect(session.run).toHaveBeenCalledTimes(5)
    expect((feeds[0] as { data: Float32Array }).data).toHaveLength(3 * INPUT_SIZE * INPUT_SIZE)
    // Whole photo: scale 0.5, so the face is at 168..232 in the photo. Each tile (704 px, scale
    // 640/704) puts the same input box somewhere else; none overlap, so five boxes, each grown by 40%.
    expect(boxes).toHaveLength(5)
    expect(boxes).toContainEqual(growBox({ x: 168, y: 168, width: 64, height: 64 }, 1280, 1280))
    expect(boxes).toContainEqual(growBox({ x: 576 + 92.4, y: 92.4, width: 35.2, height: 35.2 }, 1280, 1280))
    for (const b of boxes) expect(b.x >= 0 && b.y >= 0 && b.x + b.width <= 1280 && b.y + b.height <= 1280).toBe(true)
  })

  it('finds nothing in an empty photo', async () => {
    const session: Session = { run: async () => Object.fromEntries(Object.entries(outputsWith()).map(([k, v]) => [k, { data: v }])) }
    expect(await createDetector(session, (d) => d).detect(new FakeCanvas(800, 600) as unknown as OffscreenCanvas)).toEqual([])
  })

  it('passes a failing run on to the caller', async () => {
    const session: Session = { run: async () => Promise.reject(new Error('wasm trap')) }
    await expect(createDetector(session, (d) => d).detect(new FakeCanvas(100, 100) as unknown as OffscreenCanvas)).rejects.toThrow('wasm trap')
  })
})

describe('loadFaceDetector and blurFaces', () => {
  const goodRun = vi.fn(async () => Object.fromEntries(Object.entries(outputsWith()).map(([k, v]) => [k, { data: v }])))
  const fresh = async () => {
    vi.resetModules()
    return import('./photoFaces')
  }

  beforeEach(() => {
    ortMock.create.mockReset()
    ortMock.create.mockResolvedValue({ run: goodRun })
    vi.stubGlobal('OffscreenCanvas', FakeCanvas)
    vi.stubGlobal('fetch', vi.fn(async () => new Response(new Uint8Array([1, 2, 3]), { status: 200 })))
  })
  afterEach(() => vi.unstubAllGlobals())

  it('loads the self-hosted model on one thread, test-runs it, and shares one detector', async () => {
    const m = await fresh()
    const first = m.loadFaceDetector()
    expect(m.loadFaceDetector()).toBe(first)
    await expect(first).resolves.toHaveProperty('detect')
    expect(fetch).toHaveBeenCalledWith('/face-detector/face_detection_yunet_2023mar.onnx')
    expect(ortMock.create).toHaveBeenCalledTimes(1)
    expect(ortMock.env.wasm).toMatchObject({ numThreads: 1, proxy: false })
    expect(String((ortMock.env.wasm.wasmPaths as { wasm: string }).wasm)).toMatch(/ort-wasm-simd-threaded\.wasm/)
    expect(goodRun).toHaveBeenCalled()
  })

  it('rejects when the browser has no WebAssembly (AC-11a)', async () => {
    const m = await fresh()
    vi.stubGlobal('WebAssembly', undefined)
    await expect(m.loadFaceDetector()).rejects.toBeInstanceOf(m.FaceDetectionUnavailable)
    expect(ortMock.create).not.toHaveBeenCalled()
  })

  it('rejects when the model does not load', async () => {
    const m = await fresh()
    vi.stubGlobal('fetch', vi.fn(async () => new Response('', { status: 404 })))
    const err = await m.loadFaceDetector().catch((e: unknown) => e)
    expect(err).toBeInstanceOf(m.FaceDetectionUnavailable)
    expect(String((err as Error).cause)).toMatch(/HTTP 404/)
  })

  it('rejects when the runtime cannot start, and tries again on the next call', async () => {
    const m = await fresh()
    ortMock.create.mockRejectedValueOnce(new Error('no wasm'))
    await expect(m.loadFaceDetector()).rejects.toBeInstanceOf(m.FaceDetectionUnavailable)
    await expect(m.loadFaceDetector()).resolves.toHaveProperty('detect')
    expect(ortMock.create).toHaveBeenCalledTimes(2)
  })

  it('rejects when the test run fails or gives an unexpected answer', async () => {
    const m = await fresh()
    ortMock.create.mockResolvedValueOnce({ run: async () => Promise.reject(new Error('trap')) })
    await expect(m.loadFaceDetector()).rejects.toBeInstanceOf(m.FaceDetectionUnavailable)
    ortMock.create.mockResolvedValueOnce({ run: async () => ({ something: { data: new Float32Array(1) } }) })
    await expect(m.loadFaceDetector()).rejects.toThrow(/cannot run in this browser/)
  })

  it('blurFaces rejects and leaves the photo untouched when detection cannot run', async () => {
    const m = await fresh()
    ortMock.create.mockRejectedValue(new Error('no wasm'))
    const canvas = new FakeCanvas(40, 40, noise(40, 40).data)
    const before = canvas.data.slice()
    await expect(m.blurFaces(asCanvas(canvas))).rejects.toBeInstanceOf(m.FaceDetectionUnavailable)
    expect(canvas.data).toEqual(before)
  })

  it('blurFaces blurs each face found and returns the boxes', async () => {
    const m = await fresh()
    const face = outputsWith({ r: 40, c: 40, score: 0.5, bbox: [0, 0, Math.log(4), Math.log(4)] })
    let calls = 0
    ortMock.create.mockResolvedValue({
      // The first run is the test run on a blank input; then the whole-photo pass sees one face.
      run: async () => {
        calls++
        const out = calls === 2 ? face : outputsWith()
        return Object.fromEntries(Object.entries(out).map(([k, v]) => [k, { data: v }]))
      },
    })
    const src = noise(640, 640)
    const canvas = new FakeCanvas(640, 640, src.data.slice())
    const boxes = await m.blurFaces(asCanvas(canvas))
    // Input (320 - 16, 320 - 16, 32, 32) at scale 1, grown by 40%: (291.2 .. 348.8) -> 291..349.
    expect(boxes).toEqual([{ x: 291, y: 291, width: 58, height: 58 }])
    const expected = { data: src.data.slice(), width: 640, height: 640 }
    blurPixels(expected, boxes[0])
    expect(canvas.data).toEqual(expected.data)
  })
})
