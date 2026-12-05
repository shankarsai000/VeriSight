"""Live interrupt-and-resume check against a real model (QA case TC-29).

    python scripts/live_resume_check.py --input data/golden_bundle --model ollama:qwen3.8:27b-q4_K_M [--limit 6]

1. starts `verisight benchmark --limit N` on a fresh, temporary ledger;
2. kills it (SIGINT, as Ctrl+C would) once at least two real answers are committed;
3. re-runs the same command and checks that every committed answer was served from the ledger and only the
   missing tasks were sent to the model (no duplicate calls).
The result, with the measured counts, is written to <input>/resume_check.json. The temporary ledger is deleted,
so nothing is added to the benchmark ledger.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def ok_rows(db: Path) -> int:
    if not db.exists():
        return 0
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=1)
        n = con.execute("SELECT COUNT(*) FROM responses WHERE status='OK'").fetchone()[0]
        con.close()
        return n
    except sqlite3.Error:
        return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--limit", type=int, default=6)
    a = ap.parse_args()
    exe = [sys.executable, "-m", "verisight.cli", "benchmark", "--input", a.input, "--models", a.model, "--limit", str(a.limit)]
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "resume_ledger.db"
        cmd = exe + ["--cache", str(db)]
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             start_new_session=True)
        t0 = time.time()
        while time.time() - t0 < 1800 and p.poll() is None and ok_rows(db) < 2:
            time.sleep(0.5)
        if p.poll() is not None:
            print("benchmark finished before it could be interrupted; raise --limit")
            return 2
        os.killpg(p.pid, signal.SIGINT)
        try:
            p.wait(timeout=60)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
        kept = ok_rows(db)
        r = subprocess.run(cmd + ["--resume"], capture_output=True, text=True, timeout=3600)
        m = re.search(r"calls: (\d+) api, (\d+) cache hits, (\d+) ok, (\d+) errors, (\d+) pending quota, (\d+) retries", r.stdout)
        if not m:
            print(r.stdout[-2000:], r.stderr[-2000:])
            return 2
        api, hits, ok, errors, pending, retries = map(int, m.groups())
        final = ok_rows(db)
    passed = hits == kept and api - retries == a.limit - kept and final == a.limit and errors == 0
    res = {"model": a.model, "limit": a.limit, "answers_kept_after_interrupt": kept, "resume_cache_hits": hits,
           "resume_api_calls": api, "resume_retries": retries, "resume_errors": errors, "final_answers": final,
           "passed": passed, "check": "after SIGINT every committed answer is served from the ledger and only missing tasks are re-asked",
           "run_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    (Path(a.input) / "resume_check.json").write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(res, indent=1))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
