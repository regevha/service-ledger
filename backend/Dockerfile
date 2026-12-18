# Backend image for ServiceLedger: one image, two commands.
#   API:     the default command (uvicorn app.main:app on port 8000)
#   Worker:  python -m app.worker
#   Migrate: alembic upgrade head   (run once against a new or old database)
# The image also carries the built frontend (frontend/dist, from `npm run build`
# with VITE_API_BASE_URL set to an empty string) and the API serves it, so the
# page and the API share one address and one password prompt.
# Everything is configured by environment variables (DATABASE_URL,
# ATTACHMENT_STORAGE_DIR, SHARED_PASSWORD, USE_LIVE_CLAUDE, ANTHROPIC_API_KEY,
# ...); none is baked in. Build from the repository root:
#   (cd frontend && VITE_API_BASE_URL= npm run build)
#   docker build -f backend/Dockerfile -t service-ledger .
ARG BASE_IMAGE=python:3.11-slim
FROM ${BASE_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    ATTACHMENT_STORAGE_DIR=/data/attachments \
    FRONTEND_DIST_DIR=/app/web

WORKDIR /app

# Dependencies first, so a code change does not reinstall them.
COPY backend/requirements.txt .
RUN python -m pip install -r requirements.txt

# Headless Chromium (with the system libraries and fonts it needs, Hebrew included) renders a PDF copy of an
# HTML report for the review screen. Installed to a shared path so the non-root user below can run it.
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
# libatomic1 first: Playwright's own Node driver needs it, and the slim image does not have it (the driver
# runs before --with-deps installs anything).
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
 && python -m playwright install --with-deps chromium \
 && apt-get install -y --no-install-recommends fonts-noto-core fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/* \
 && chmod -R a+rX /ms-playwright

# alembic.ini and alembic/ must sit in the working directory: the migration
# command is run from here.
COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY backend/app ./app
COPY frontend/dist ./web

# The server face check of report photos (app/services/photo_faces.py) needs the YuNet model, which ships
# inside app/assets/face-detector/, and opencv-python-headless, whose bundled libraries need only libc,
# libstdc++, libgcc_s and zlib (all in the slim image). Load it once here, so an image in which the
# detector cannot load fails to build instead of refusing every photo upload at run time.
RUN python -c "import cv2; cv2.FaceDetectorYN.create('app/assets/face-detector/face_detection_yunet_2023mar.onnx', '', (320, 320))"

# Run as a normal user, with a place for uploaded files that it owns. In
# deployment the attachments folder is a mounted share at /data.
RUN useradd --system --uid 10001 --home-dir /app app \
 && mkdir -p /data/attachments \
 && chown -R app /data /app
USER app

EXPOSE 8000

# Probe /health with the standard library (the slim image has no curl). The worker runs from the
# same image but serves nothing, so when PID 1 is `python -m app.worker` the probe passes at once.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import sys, urllib.request as u; sys.exit(0 if b'app.worker' in open('/proc/1/cmdline', 'rb').read() else u.urlopen('http://127.0.0.1:8000/health', timeout=3).status != 200)"]
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
