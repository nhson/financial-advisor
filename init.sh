#!/bin/bash
set -e

echo "=== Harness Initialization ==="

echo "=== install dependencies ==="
uv sync --locked

echo "=== Lint: uv run ruff check . ==="
uv run ruff check .

echo "=== Format: uv run ruff format --check . ==="
uv run ruff format --check .

echo "=== Typecheck: uv run mypy src tests ==="
uv run mypy src tests

echo "=== Tests: uv run pytest -q ==="
uv run pytest -q

echo "=== Verification Complete ==="
echo ""
echo "Next steps:"
echo "1. Read feature_list.json to see current feature state"
echo "2. Pick ONE unfinished feature to work on"
echo "3. Implement only that feature"
echo "4. Re-run verification before claiming done"
