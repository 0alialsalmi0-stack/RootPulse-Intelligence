FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    APP_ENV=production

WORKDIR /app

# Rasterio and h5py publish compatible Linux wheels for this Python version.
# Keep the image lean and install only the pinned backend Python requirements.
COPY backend/chirps/requirements.txt /tmp/requirements.txt
RUN python -m pip install --upgrade pip \
    && python -m pip install -r /tmp/requirements.txt \
    && rm -f /tmp/requirements.txt

COPY backend/chirps/ /app/

# Run as an unprivileged account. Persistent state must be mounted externally.
RUN groupadd --system rootpulse \
    && useradd --system --gid rootpulse --home-dir /nonexistent rootpulse \
    && chown -R rootpulse:rootpulse /app
USER rootpulse

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3).read()" || exit 1

CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
