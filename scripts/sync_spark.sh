#!/usr/bin/env bash
# Dev helper: push the working tree to the build host (code only; never data/, .venv/ or .env).
set -euo pipefail
cd "$(dirname "$0")/.."
tar czf - --exclude=.venv --exclude=.git --exclude=./data --exclude=node_modules --exclude=__pycache__ --exclude=.env --exclude='*.pdf' --exclude=./submission --exclude=./brag-output . \
  | ssh "${VS_HOST:-spark}" 'mkdir -p ~/verisight && tar xzf - -C ~/verisight'
