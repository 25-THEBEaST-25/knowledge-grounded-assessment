# SNAPTIX API. Build from the repository root:
#   docker build --platform linux/amd64 -f deploy/backend.Dockerfile -t snaptix-backend .
# linux/amd64 because PaddlePaddle 3.3.1 has no Linux ARM wheel (on an ARM Mac this builds under emulation).
# Runs as an unprivileged user, one Uvicorn worker (login limits and background work are per process). It never
# migrates the database by itself: back up, then run `alembic upgrade head` (docs/deployment.md).
FROM python:3.12-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
# libgl1/libglib2.0-0/libgomp1: PaddleOCR and OpenCV. postgresql-client (17): pg_dump/pg_restore for backups.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 postgresql-client curl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend/requirements.txt backend/requirements.lock backend/
RUN pip install -r backend/requirements.txt -c backend/requirements.lock
COPY backend backend
COPY pytest.ini ./

RUN useradd --system --uid 10001 --home-dir /app snaptix \
 && mkdir -p /data/storage /data/backups /app/.paddlex && chown -R snaptix /data /app/.paddlex
USER snaptix
ENV STORAGE_DIR=/data/storage BACKUP_DIR=/data/backups HOME=/app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8000/health/ready || exit 1
# FORWARDED_ALLOW_IPS: the proxy's address, so login limits see real client addresses.
CMD ["sh", "-c", "python -m backend.scripts.preflight && exec uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips \"${FORWARDED_ALLOW_IPS:-127.0.0.1}\""]
