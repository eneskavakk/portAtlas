#!/bin/bash
set -e
cd "$(dirname "$0")"
if [[ ! -x .venv/bin/python ]]; then
  if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    echo 'Python 3.11 veya üstünü kurun. https://www.python.org/downloads/macos/'
    exit 1
  fi
  python3 -m venv .venv
fi
exec .venv/bin/python -m scripts.launch
