#!/usr/bin/env sh
# AssetLoom launcher for macOS / Linux
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv || exit 1
if ! cmp -s requirements.txt .venv/installed-requirements.txt; then
  .venv/bin/pip install -r requirements.txt && cp requirements.txt .venv/installed-requirements.txt ||
    [ -f .venv/installed-requirements.txt ] || exit 1   # offline during an update: start with what is there
fi
exec .venv/bin/python -m assetloom "$@"
