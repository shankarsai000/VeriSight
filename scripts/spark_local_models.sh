#!/usr/bin/env bash
# Pull open-weight vision models into a local Ollama and run the Core-200 benchmark on each, one at a time.
#   OLLAMA_HOST=http://127.0.0.1:11435 bash scripts/spark_local_models.sh model1 model2 ...
# Each model is unloaded after its run so only one is resident. A model that fails to pull or to answer the
# probe is skipped with the reason logged - it never gets a leaderboard row.
set -u
cd "$(dirname "$0")/.."
HOST="${OLLAMA_HOST:-http://localhost:11434}"
export OLLAMA_HOST="$HOST"
BUNDLE="${VS_BUNDLE:-data/golden_bundle}"
V=.venv/bin/verisight

for M in "$@"; do
  echo "=================== $M  $(date -u +%H:%M:%SZ)"
  if ! curl -s "$HOST/api/tags" | grep -q "\"name\":\"$M\""; then
    echo "pulling $M ..."
    OUT=$(curl -s -m 7200 "$HOST/api/pull" -d "{\"model\":\"$M\",\"stream\":false}")
    echo "pull result: ${OUT:0:300}"
    if ! echo "$OUT" | grep -q '"status":"success"'; then echo "SKIP $M: pull failed"; continue; fi
  fi
  CAPS=$(curl -s "$HOST/api/show" -d "{\"model\":\"$M\"}" | python3 -c "import sys,json; print(json.load(sys.stdin).get('capabilities'))")
  echo "capabilities: $CAPS"
  case "$CAPS" in *vision*) ;; *) echo "SKIP $M: no vision capability"; continue;; esac
  echo "--- 8-task smoke"
  $V benchmark --input "$BUNDLE" --models "ollama:$M" --limit 8 2>&1 | tail -3
  OKS=$(python3 - "$BUNDLE/cache.db" "ollama:$M" <<'PY'
import sqlite3, sys
db = sqlite3.connect(sys.argv[1])
print(db.execute("select count(*) from responses where model_id=? and status='OK' and kind='task'", (sys.argv[2],)).fetchone()[0])
PY
)
  if [ "$OKS" -lt 8 ]; then echo "SKIP $M: smoke produced only $OKS/8 answers"; else
    echo "--- full run"
    $V benchmark --input "$BUNDLE" --models "ollama:$M" --resume 2>&1 | tail -3
  fi
  curl -s "$HOST/api/generate" -d "{\"model\":\"$M\",\"keep_alive\":0}" > /dev/null   # unload
done
echo "=================== all done $(date -u +%H:%M:%SZ)"
