# Maga backend. Build from the repo root: docker build -f server/Dockerfile .
FROM python:3.12-slim

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    PATH=/app/server/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    LATENCY_LOG=/app/server/data/latency.jsonl
WORKDIR /app/server

# Deps first (cached until uv.lock changes). uv is mounted for this step only, so it stays out of the image.
COPY server/pyproject.toml server/uv.lock ./
RUN --mount=from=ghcr.io/astral-sh/uv:0.11,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

COPY server/ ./
# The experts read their corpora and demo data from bench/experts at runtime.
COPY bench/experts/ /app/bench/experts/

# Non-root. server/data holds SQLite, the context engine and the Hugging Face model cache: mount a volume there.
RUN useradd --create-home --uid 1000 maga && mkdir -p data && chown maga:maga data
USER maga
VOLUME /app/server/data

EXPOSE 8700
HEALTHCHECK --interval=10s --timeout=5s --start-period=180s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8700/healthz', timeout=4)"
CMD ["uvicorn", "api.app:app", "--host", "0.0.0.0", "--port", "8700"]
