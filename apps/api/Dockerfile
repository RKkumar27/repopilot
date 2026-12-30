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

RUN uv sync --frozen --no-dev --package repopilot-api --no-install-workspace

# Copy only the packages needed for the API image and install them non-editably.
COPY packages/shared packages/shared
COPY apps/api apps/api

RUN uv sync --frozen --no-dev --package repopilot-api --no-editable


FROM python:3.12-slim-bookworm AS runtime

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN groupadd --system --gid 1000 repopilot \
    && useradd --system --uid 1000 --gid repopilot --create-home --home-dir /home/repopilot repopilot

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv

USER repopilot

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=3)"]

CMD ["uvicorn", "repopilot_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
