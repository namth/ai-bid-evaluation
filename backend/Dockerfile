# syntax=docker/dockerfile:1.7
# Image backend hai target (docs/05): `api` (không LibreOffice) và `worker` (+ LibreOffice).
# Build: docker build --target api|worker backend/

FROM python:3.11-slim AS python-base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH
RUN groupadd --system --gid 10001 dauthau \
    && useradd --system --uid 10001 --gid 10001 --create-home --home-dir /home/dauthau dauthau \
    && mkdir -p /data && chown dauthau:dauthau /data
WORKDIR /app

# Cài thư viện bằng uv theo uv.lock (không dev), tách lớp để cache khi chỉ đổi code
FROM python-base AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project

FROM python-base AS api
COPY --from=builder /opt/venv /opt/venv
# Migration chạy từ container api (docs/15): `alembic upgrade head` bằng MIGRATION_DATABASE_URL
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
USER dauthau
EXPOSE 8000
# Một tiến trình uvicorn (docs/05); chỉ Caddy trong mạng nội bộ gọi tới nên tin header forwarded
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000", \
     "--workers", "1", "--proxy-headers", "--forwarded-allow-ips", "*", "--no-server-header"]

FROM python-base AS worker
# LibreOffice headless cho docx/xlsx → PDF (docs/08); font để bản PDF không lỗi tiếng Việt
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libreoffice-writer-nogui libreoffice-calc-nogui fonts-dejavu-core fonts-liberation \
    && rm -rf /var/lib/apt/lists/*
COPY --from=builder /opt/venv /opt/venv
COPY app ./app
USER dauthau
CMD ["python", "-m", "app.workers.runner"]
