#!/usr/bin/env bash
# Clean-clone stress test: what a judge gets from a fresh checkout with NO keys.
#   bash scripts/clean_clone_test.sh [/tmp/vs_clean] [port]
# Copies only what the repository would contain (source, fonts, golden bundle - no venv, node_modules, .env or
# other data), builds everything from scratch and drives the Studio in a browser.
set -euo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
DST="${1:-/tmp/vs_clean}"
PORT="${2:-8766}"
NODE_BIN="${VS_NODE_BIN:-$SRC/.tools/node/bin}"
[ -d "$NODE_BIN" ] && export PATH="$NODE_BIN:$PATH"
rm -rf "$DST" && mkdir -p "$DST"
tar -C "$SRC" -cf - --exclude=.venv --exclude=.tools --exclude=.git --exclude=node_modules --exclude=ui/dist --exclude=.env \
    --exclude=__pycache__ --exclude='*.egg-info' --exclude='./data/[!g]*' --exclude='./data/golden_bundle/cache.db-journal' . | tar -C "$DST" -xf -
cd "$DST"
echo "== files: $(find . -type f | wc -l), data dirs: $(ls data)"
[ -f .env ] && { echo "FAIL: .env leaked into the clone"; exit 1; }
uv venv --python 3.12 .venv -q
uv pip install -q --python .venv/bin/python -e ".[dev]"
.venv/bin/python -m playwright install --only-shell chromium > /dev/null
echo "== fonts";   .venv/bin/python scripts/setup_fonts.py --offline | tail -1
echo "== tests";   .venv/bin/python -m pytest tests -q -o addopts="" 2>&1 | tail -1
echo "== verify";  .venv/bin/verisight verify --input data/golden_bundle | grep -E '"ok"|n_tasks'
echo "== bundle self-test"; .venv/bin/verisight export-rlvr --input data/golden_bundle --out data/rlvr_bundle > /dev/null && python3 -I data/rlvr_bundle/verify_bundle.py | tail -1
echo "== ui build"; (cd ui && npm install --no-audit --no-fund > /dev/null 2>&1 && npm run build 2>&1 | tail -1)
env -u GEMINI_API_KEY -u OPENROUTER_API_KEY -u GROQ_API_KEY -u GITHUB_TOKEN \
    setsid nohup .venv/bin/python -m uvicorn verisight.api.server:app --host 127.0.0.1 --port "$PORT" > uvicorn.log 2>&1 < /dev/null &
PID=$!
sleep 5
echo "== health"; curl -s "http://127.0.0.1:$PORT/api/health" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d['mode'], '| pairs', d['n_pairs'], '| models', len(d['models']))"
echo "== browser"; .venv/bin/python scripts/ui_check.py "http://127.0.0.1:$PORT" "$DST/shots" | tail -1 || true
kill "$PID"
echo "== clean-clone test finished"
