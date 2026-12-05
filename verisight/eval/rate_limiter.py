"""Async client-side throttling: token-bucket RPM, concurrency cap, Retry-After aware backoff.

Clock and sleep are injectable so the behaviour is unit-tested without real waiting.
"""
from __future__ import annotations

import asyncio
import random
import time
from typing import Awaitable, Callable, Optional

MAX_RETRY_AFTER_S = 120.0


class TokenBucket:
    """`rpm` tokens per minute, small burst. acquire() waits until a token is available."""

    def __init__(self, rpm: float, burst: int = 2, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep):
        self.rate = rpm / 60.0
        self.capacity = float(max(1, burst))
        self.tokens = self.capacity
        self.clock, self.sleep = clock, sleep
        self.t = clock()
        self.waited = 0.0
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            now = self.clock()
            self.tokens = min(self.capacity, self.tokens + (now - self.t) * self.rate)
            self.t = now
            if self.tokens < 1.0:
                wait = (1.0 - self.tokens) / self.rate
                self.waited += wait
                await self.sleep(wait)
                self.t = self.clock()
                self.tokens = 1.0
            self.tokens -= 1.0


def parse_retry_after(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    try:
        return max(0.0, min(float(value.strip()), MAX_RETRY_AFTER_S))
    except ValueError:
        return None  # HTTP-date form: fall back to exponential backoff


def backoff_delay(attempt: int, retry_after: Optional[float] = None, rng: Callable[[float, float], float] = random.uniform) -> float:
    """Server-directed wait when Retry-After is present, else 2^attempt + U(0, 1.5) seconds."""
    if retry_after is not None:
        return retry_after
    return float(2 ** attempt) + rng(0.0, 1.5)
