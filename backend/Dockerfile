# syntax=docker/dockerfile:1.7
# API + worker image. TORCH_VARIANT=cpu (default) or cu121 for NVIDIA GPU workers.
FROM python:3.11-slim AS base

ARG TORCH_VARIANT=cpu
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    YOLO_CONFIG_DIR=/tmp/ultralytics \
    DLA_MODELS_DIR=/app/models/weights

RUN apt-get update && apt-get install -y --no-install-recommends \
        libglib2.0-0 libgomp1 libgl1 fonts-dejavu-core curl poppler-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN pip install --index-url https://download.pytorch.org/whl/${TORCH_VARIANT} torch torchvision
COPY backend/requirements.txt /app/requirements.txt
RUN pip install -r requirements.txt \
    # ultralytics pulls the GUI build of OpenCV; keep only the headless one
    && pip uninstall -y opencv-python || true \
    && pip install --force-reinstall --no-deps "opencv-python-headless>=4.9"

# Pre-fetch the RapidOCR ONNX models at build time so containers start offline.
RUN python -c "from rapidocr import RapidOCR; import numpy as np; RapidOCR()(np.full((64,256,3),255,np.uint8))" || true

COPY backend/app /app/app
COPY backend/migrations /app/migrations
COPY backend/alembic.ini /app/alembic.ini
COPY scripts/make_samples.py /app/scripts/make_samples.py

RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin dla \
    && mkdir -p /app/data /app/models/weights /tmp/ultralytics \
    && chown -R dla:dla /app /tmp/ultralytics \
    && chmod -R a+rX /usr/local/lib/python3.11/site-packages/rapidocr
USER 10001

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD curl -fsS http://localhost:8000/api/v1/health || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
