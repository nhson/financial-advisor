# Bot image: web server + job worker + hourly reconciliation in one process.
FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8000 \
    DATABASE_PATH=/data/financial-advisor.db \
    TEST_DATABASE_PATH=/data/test-mode.db \
    LINKED_ACCOUNTS_FILE=/config/linked_accounts.toml

WORKDIR /app

# Dependencies first, so code changes do not reinstall them.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project

COPY src ./src
RUN uv sync --locked --no-dev \
    && useradd --system --uid 10001 --home /app bot \
    && mkdir -p /data /config \
    && chown bot /data

USER bot
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["/app/.venv/bin/python", "-c", "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/healthz', timeout=4)"]

CMD ["/app/.venv/bin/financial-advisor", "serve"]
