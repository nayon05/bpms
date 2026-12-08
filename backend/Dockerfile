# syntax=docker/dockerfile:1
# One image for the API, the worker, migrations and the grants tool (the command differs; see docker-compose.yml).
# Status: written, never built (no Docker in the authoring environment).
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

# libgomp1: the OpenMP runtime that xgboost and scikit-learn wheels need on slim images.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && pip install uv==0.13.7

WORKDIR /app

# Dependencies first (cached until pyproject.toml / uv.lock change). uv.lock is optional: `uv lock` creates it, and
# with it the build is reproducible; without it versions resolve at build time.
COPY pyproject.toml uv.lock* ./
RUN if [ -f uv.lock ]; then uv sync --frozen --no-dev --no-install-project; else uv sync --no-dev --no-install-project; fi

COPY alembic.ini ./
COPY app ./app
COPY workers ./workers
COPY scripts ./scripts
COPY migrations ./migrations

# Unprivileged user. The artifact directory is private to it (models are loaded only after a SHA-256 check).
RUN useradd --system --uid 10001 --home-dir /nonexistent --shell /usr/sbin/nologin bpms \
    && mkdir -p /var/bpms/artifacts \
    && chown bpms /var/bpms/artifacts \
    && chmod 700 /var/bpms/artifacts
USER bpms
ENV ARTIFACT_DIR=/var/bpms/artifacts

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
