"""Deterministic SQLite response ledger.

Every model call is keyed by content, so re-running a benchmark costs zero API calls and
every reported number can be traced to a stored raw response (Law 7: no mocked metrics).

Key = SHA256(image_sha256 : prompt_sha256 : prompt_version : model_id : temperature : max_tokens)

The blueprint's key omitted the question text. That collides as soon as one image is asked two
different questions (blind gate: one grey image, many questions; crop-on-zoom: second turn), so
the SHA-256 of the full prompt text is part of the key here.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

OK, ERROR, PENDING_QUOTA = "OK", "ERROR", "PENDING_QUOTA"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS responses (
  cache_key TEXT PRIMARY KEY, image_sha256 TEXT NOT NULL, prompt_sha256 TEXT NOT NULL, prompt_version TEXT NOT NULL,
  model_id TEXT NOT NULL, provider TEXT, temperature REAL NOT NULL, max_tokens INTEGER NOT NULL, status TEXT NOT NULL,
  http_status INTEGER, raw_text TEXT, parsed_json TEXT, error TEXT, latency_ms REAL, prompt_tokens INTEGER,
  completion_tokens INTEGER, task_id TEXT, kind TEXT, created_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_resp_model ON responses(model_id, status);
CREATE INDEX IF NOT EXISTS idx_resp_task ON responses(task_id, model_id);
CREATE TABLE IF NOT EXISTS rpd_usage (provider TEXT NOT NULL, day TEXT NOT NULL, calls INTEGER NOT NULL, PRIMARY KEY(provider, day));
"""


def prompt_sha(system: str, user: str) -> str:
    return hashlib.sha256((system + "\x1e" + user).encode("utf-8")).hexdigest()


def make_key(image_sha256: str, prompt_sha256: str, prompt_version: str, model_id: str, temperature: float, max_tokens: int) -> str:
    raw = f"{image_sha256}:{prompt_sha256}:{prompt_version}:{model_id}:{temperature}:{max_tokens}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass
class Record:
    cache_key: str
    status: str
    raw_text: Optional[str] = None
    http_status: Optional[int] = None
    error: Optional[str] = None
    latency_ms: Optional[float] = None
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    from_cache: bool = False


class ResponseCache:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path), isolation_level=None)  # autocommit: every call is durable at once
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.executescript(_SCHEMA)

    def close(self) -> None:
        self.db.close()

    def get(self, key: str) -> Optional[Record]:
        row = self.db.execute("SELECT status, raw_text, http_status, error, latency_ms, prompt_tokens, completion_tokens "
                              "FROM responses WHERE cache_key=?", (key,)).fetchone()
        if row is None:
            return None
        return Record(key, row[0], row[1], row[2], row[3], row[4], row[5], row[6], from_cache=True)

    def put(self, key: str, *, image_sha256: str, prompt_sha256: str, prompt_version: str, model_id: str, provider: str,
            temperature: float, max_tokens: int, status: str, http_status: Optional[int] = None, raw_text: Optional[str] = None,
            parsed: Optional[dict] = None, error: Optional[str] = None, latency_ms: Optional[float] = None,
            prompt_tokens: Optional[int] = None, completion_tokens: Optional[int] = None, task_id: Optional[str] = None,
            kind: str = "task") -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO responses VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (key, image_sha256, prompt_sha256, prompt_version, model_id, provider, temperature, max_tokens, status, http_status,
             raw_text, json.dumps(parsed) if parsed is not None else None, error, latency_ms, prompt_tokens, completion_tokens,
             task_id, kind, time.time()))

    # ---- per-provider daily budget (survives restarts)
    @staticmethod
    def today() -> str:
        return time.strftime("%Y-%m-%d", time.gmtime())

    def rpd_used(self, provider: str) -> int:
        row = self.db.execute("SELECT calls FROM rpd_usage WHERE provider=? AND day=?", (provider, self.today())).fetchone()
        return int(row[0]) if row else 0

    def rpd_add(self, provider: str, n: int = 1) -> None:
        self.db.execute("INSERT INTO rpd_usage VALUES (?,?,?) ON CONFLICT(provider, day) DO UPDATE SET calls = calls + ?",
                        (provider, self.today(), n, n))

    def counts(self) -> dict:
        rows = self.db.execute("SELECT model_id, status, COUNT(*) FROM responses GROUP BY model_id, status").fetchall()
        out: dict = {}
        for model, status, n in rows:
            out.setdefault(model, {})[status] = n
        return out
