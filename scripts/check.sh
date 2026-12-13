#!/usr/bin/env bash
# Every check that does not run the code. CI runs this same script.
# Needs Python 3.11 or newer, because zizmor does.
set -euo pipefail
cd "$(dirname "$0")/.."

check() {
  echo "== $*"
  uv run --locked "$@"
}

check ruff format --check
check ruff check
check mypy
check typos
check actionlint
check zizmor --quiet .github
echo "ALL CHECKS PASSED"
