# syntax=docker/dockerfile:1

FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS builder

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

# Copy workspace metadata first for better layer caching.
COPY pyproject.toml uv.lock ./
COPY packages/shared/pyproject.toml packages/shared/pyproject.toml
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/worker/pyproject.toml apps/worker/pyproject.toml

RUN uv sync --frozen --no-dev --package repopilot-worker --no-install-workspace

# Copy only the packages needed for the worker image and install them non-editably.
COPY packages/shared packages/shared
COPY apps/worker apps/worker

RUN uv sync --frozen --no-dev --package repopilot-worker --no-editable \
    && uv pip install --python /app/.venv/bin/python --no-cache "pytest>=8.3.0"


FROM python:3.12-slim-bookworm AS runtime

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME="/home/repopilot" \
    TMPDIR="/tmp" \
    UV_CACHE_DIR="/home/repopilot/.cache/uv" \
    WORKER_WORKSPACE_ROOT="/tmp/repopilot-workspaces"

RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 1000 repopilot \
    && useradd --system --uid 1000 --gid repopilot --create-home --home-dir /home/repopilot repopilot \
    && mkdir -p /tmp/repopilot-workspaces /home/repopilot/.cache/uv \
    && chown -R repopilot:repopilot /tmp/repopilot-workspaces /home/repopilot

WORKDIR /app

COPY --from=builder /usr/local/bin/uv /usr/local/bin/uv
COPY --from=builder /app/.venv /app/.venv

USER repopilot

CMD ["python", "-m", "repopilot_worker.main"]
