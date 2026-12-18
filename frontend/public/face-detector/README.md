# Face detector files (report photos, SL-162)

Served by the app itself; nothing here is fetched from outside the app.

| File | What it is | Source | Licence |
|---|---|---|---|
| `face_detection_yunet_2023mar.onnx` | YuNet face detection model, fixed input 1 x 3 x 640 x 640 (232,589 bytes, SHA-256 `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`) | OpenCV model zoo, `models/face_detection_yunet/` | MIT (`LICENSE-yunet.txt`) |
| WebAssembly runtime | `ort-wasm-simd-threaded.wasm` from the npm package `onnxruntime-web` 1.31.1; Vite copies it into `assets/` with a hashed name when the app is built | npm | MIT (`LICENSE-onnxruntime.txt`); the runtime's own third-party notices are in `ThirdPartyNotices.txt` of the onnxruntime repository at tag `v1.31.1` |

The server check (SL-161) uses the same model file. Use `frontend/src/photoFaces.ts` to load it.
