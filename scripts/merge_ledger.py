"""Merge one response ledger into another (e.g. calls made on two machines against the same bundle).

    python scripts/merge_ledger.py SOURCE.db TARGET.db
    python scripts/merge_ledger.py --snapshot LIVE.db COPY.db     # consistent copy of a ledger that is being written

Rows are keyed by content hash, so merging is idempotent. An OK row is never replaced; a non-OK row in the
target is replaced by an OK row from the source. Nothing is invented: only stored real responses move.
"""
from __future__ import annotations

import sqlite3
import sys


def snapshot(src: str, dst: str) -> None:
    a, b = sqlite3.connect(f"file:{src}?mode=ro", uri=True), sqlite3.connect(dst)
    with b:
        a.backup(b)
    a.close()
    b.close()
    print(f"snapshot {src} -> {dst}")


def merge(src: str, dst: str) -> None:
    from verisight.eval.cache import ResponseCache

    ResponseCache(dst).close()  # make sure the schema exists
    db = sqlite3.connect(dst)
    db.execute("ATTACH DATABASE ? AS src", (src,))
    before = db.execute("SELECT COUNT(*) FROM responses WHERE status='OK'").fetchone()[0]
    with db:
        db.execute("DELETE FROM responses WHERE status != 'OK' AND cache_key IN (SELECT cache_key FROM src.responses WHERE status = 'OK')")
        db.execute("INSERT OR IGNORE INTO responses SELECT * FROM src.responses")
    after = db.execute("SELECT COUNT(*) FROM responses WHERE status='OK'").fetchone()[0]
    print(f"merged {src} -> {dst}: OK rows {before} -> {after}")
    for row in db.execute("SELECT model_id, kind, status, COUNT(*) FROM responses GROUP BY 1, 2, 3 ORDER BY 1, 2, 3"):
        print("  ", row)
    db.close()


if __name__ == "__main__":
    if sys.argv[1] == "--snapshot":
        snapshot(sys.argv[2], sys.argv[3])
    else:
        merge(sys.argv[1], sys.argv[2])
