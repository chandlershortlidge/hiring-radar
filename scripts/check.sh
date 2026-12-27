#!/usr/bin/env bash
# Single local pre-PR check command (HIR-1293).
# Runs the fast local subset of CI before opening a pull request.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo "==> ruff format --check"
uv run ruff format --check app scripts tests

echo "==> ruff check"
uv run ruff check app scripts tests

echo "==> guardrail_lint"
uv run python scripts/guardrail_lint.py

echo "==> web tests"
npm --prefix web test

echo "==> pytest (fast targeted subset)"
if [ "$#" -gt 0 ]; then
  uv run pytest "$@" -q
else
  uv run pytest tests/test_invariants.py tests/test_guardrail_lint.py tests/test_decisions.py tests/test_paperwork_check.py -q
fi

echo "==> all local checks passed"
