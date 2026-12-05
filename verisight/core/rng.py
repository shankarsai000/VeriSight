"""Seeded deterministic randomness.

Every random decision in VeriSight flows through `Rng`, which is keyed by a
root seed plus a tuple of string labels. Sub-streams are derived with SHA-256,
so adding a new consumer never shifts the numbers another consumer sees, and
the same (seed, labels) pair yields the same stream on every OS.

Only integer draws from PCG64 are used as the primitive; floats are built from
integers and rounded, which avoids any dependence on platform libm.
"""
from __future__ import annotations

import hashlib
from typing import Sequence, TypeVar

import numpy as np

T = TypeVar("T")


def derive_seed(root: int, *labels: object) -> int:
    h = hashlib.sha256()
    h.update(str(int(root)).encode())
    for lab in labels:
        h.update(b"\x1f")
        h.update(str(lab).encode())
    return int.from_bytes(h.digest()[:8], "big")


class Rng:
    def __init__(self, root: int, *labels: object):
        self.root = int(root)
        self.labels = tuple(str(x) for x in labels)
        self._g = np.random.Generator(np.random.PCG64(derive_seed(root, *labels)))

    def child(self, *labels: object) -> "Rng":
        return Rng(self.root, *self.labels, *labels)

    def randint(self, lo: int, hi: int) -> int:
        """Uniform integer in [lo, hi] inclusive."""
        if hi < lo:
            raise ValueError(f"empty range [{lo}, {hi}]")
        return int(self._g.integers(lo, hi + 1))

    def uniform(self, lo: float, hi: float, ndigits: int = 4) -> float:
        steps = 1_000_000
        return round(lo + (hi - lo) * self.randint(0, steps) / steps, ndigits)

    def chance(self, p: float) -> bool:
        return self.randint(0, 999_999) < int(p * 1_000_000)

    def choice(self, seq: Sequence[T]) -> T:
        if not seq:
            raise ValueError("choice from empty sequence")
        return seq[self.randint(0, len(seq) - 1)]

    def shuffled(self, seq: Sequence[T]) -> list[T]:
        out = list(seq)
        for i in range(len(out) - 1, 0, -1):
            j = self.randint(0, i)
            out[i], out[j] = out[j], out[i]
        return out

    def sample(self, seq: Sequence[T], k: int) -> list[T]:
        if k > len(seq):
            raise ValueError("sample larger than population")
        return self.shuffled(seq)[:k]
