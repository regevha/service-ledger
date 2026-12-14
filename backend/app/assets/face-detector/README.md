# Server face detector model

`face_detection_yunet_2023mar.onnx` is the YuNet face detection model from the OpenCV model zoo,
unchanged (SHA-256 `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`, 232,589 bytes).

- Source: https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet
  (originally from https://github.com/ShiqiYu/libfacedetection.train).
- Licence: MIT, full text in `LICENSE` next to this file. The upstream copyright line also carries a
  contact address; it is left out here because this repository keeps no personal e-mail addresses.
- Used by `app/services/photo_faces.py` through `cv2.FaceDetectorYN` (package `opencv-python-headless`).
  The browser detector (`frontend/public/face-detector/`) is meant to use the same file, so both checks agree.
