"""Content-addressed provenance: canonical JSON, SHA-256 digests, sealed receipts.

"Signed" here means *tamper-evident by content address*: every receipt carries
the digest of its own canonical body, and a bundle manifest carries a Merkle
root over all of its tasks. If VERISIGHT_SIGNING_KEY is set, an HMAC-SHA256 tag
is added on top so a party holding the key can also authenticate the origin.
No secret is ever baked into the repo.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
from typing import Any

import numpy as np


def canonical_json(obj: Any) -> str:
    """Stable serialization: sorted keys, no whitespace, UTF-8, no NaN."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_json(obj: Any) -> str:
    return sha256_bytes(canonical_json(obj).encode("utf-8"))


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_pixels(rgb: np.ndarray) -> str:
    """Digest of the decoded pixels (shape-prefixed), independent of PNG encoder settings."""
    arr = np.ascontiguousarray(rgb, dtype=np.uint8)
    return sha256_bytes(f"{arr.shape}".encode() + arr.tobytes())


def seal(body: dict) -> dict:
    """Return body + receipt_sha256 (+ hmac_sha256 when a signing key is configured)."""
    clean = {k: v for k, v in body.items() if k not in ("receipt_sha256", "hmac_sha256")}
    digest = sha256_json(clean)
    out = dict(clean, receipt_sha256=digest)
    key = os.environ.get("VERISIGHT_SIGNING_KEY")
    out["hmac_sha256"] = hmac.new(key.encode(), digest.encode(), hashlib.sha256).hexdigest() if key else None
    return out


def verify_seal(sealed: dict) -> bool:
    clean = {k: v for k, v in sealed.items() if k not in ("receipt_sha256", "hmac_sha256")}
    if sha256_json(clean) != sealed.get("receipt_sha256"):
        return False
    key = os.environ.get("VERISIGHT_SIGNING_KEY")
    if key and sealed.get("hmac_sha256"):
        want = hmac.new(key.encode(), sealed["receipt_sha256"].encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(want, sealed["hmac_sha256"])
    return True


def merkle_root(leaf_hashes: list[str]) -> str:
    """Binary Merkle root over hex digests (order-sensitive; odd nodes are promoted)."""
    if not leaf_hashes:
        return sha256_bytes(b"")
    level = [bytes.fromhex(h) for h in leaf_hashes]
    while len(level) > 1:
        nxt = [hashlib.sha256(level[i] + level[i + 1]).digest() for i in range(0, len(level) - 1, 2)]
        if len(level) % 2:
            nxt.append(level[-1])
        level = nxt
    return level[0].hex()
