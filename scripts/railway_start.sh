#!/bin/sh
set -eu

export VERISIGHT_BUNDLE="${VERISIGHT_BUNDLE:-/data/golden_bundle}"
export VERISIGHT_LIVE_DIR="${VERISIGHT_LIVE_DIR:-/data/live}"

if [ ! -f "$VERISIGHT_BUNDLE/manifest.json" ]; then
    mkdir -p "$VERISIGHT_BUNDLE"
    cp -a /app/data/golden_bundle/. "$VERISIGHT_BUNDLE/"
fi

mkdir -p "$VERISIGHT_LIVE_DIR"
exec uvicorn verisight.api.server:app --host 0.0.0.0 --port "${PORT:-8000}"
