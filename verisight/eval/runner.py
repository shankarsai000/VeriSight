"""Resumable multi-model benchmark runner.

- cache first: an OK row is returned without touching the network;
- per provider: token bucket (RPM), concurrency semaphore, persisted daily budget (RPD);
- 429 / 5xx: Retry-After or jittered exponential backoff, up to MAX_RETRIES;
- 402 or a daily-quota 429: stop that provider, mark what is left PENDING_QUOTA, keep everything
  already answered, and tell the user how to resume;
- every completed call is committed immediately, so Ctrl+C loses nothing.
"""
from __future__ import annotations

import asyncio
import os
import base64
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable, Optional

import httpx

from verisight.core.schema import CounterfactualPair, EvalVerdict, TaskInstance
from verisight.eval import cache as C
from verisight.eval import providers as P
from verisight.eval.rate_limiter import TokenBucket, backoff_delay, parse_retry_after
from verisight.verification import reward_core as rc
from verisight.verification.answer_verifier import verify_response

MAX_RETRIES = 5
# Per-request timeout. Large local models can take minutes per image; override with VERISIGHT_HTTP_TIMEOUT (seconds).
HTTP_TIMEOUT_S = float(os.environ.get("VERISIGHT_HTTP_TIMEOUT", "120"))
TEMPERATURE = 0.0
# Output budget. Current "thinking" models count their reasoning tokens against it, so 400 (enough for the JSON
# itself) truncated answers to nothing; 2048 leaves room. It is part of the cache key.
MAX_TOKENS = 2048
# Phrases that mean "no more requests today / no allowance for this model at all" as opposed to a per-minute throttle.
# Google words both cases as "exceeded your current quota", so that phrase alone decides nothing.
_DAILY_HINTS = ("per-day", "per day", "perday", "per_day", "daily", "free-models-per-day", "requests per day", "limit: 0")
_RETRY_IN = re.compile(r'retry in ([0-9.]+)\s*s|"retryDelay":\s*"([0-9.]+)s"', re.I)


def body_retry_delay(text: str) -> Optional[float]:
    """Retry hint carried in the error body (Gemini: 'Please retry in 23.4s' / retryDelay)."""
    m = _RETRY_IN.search(text or "")
    if not m:
        return None
    return max(0.0, min(float(m.group(1) or m.group(2)) + 0.5, 120.0))


class QuotaExhausted(Exception):
    pass


@dataclass
class RunStats:
    cache_hits: int = 0
    api_calls: int = 0
    ok: int = 0
    errors: int = 0
    pending_quota: int = 0
    retries: int = 0
    elapsed_s: float = 0.0
    exhausted: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class Job:
    model_id: str
    user_text: str
    image_sha256: str
    image_loader: Optional[Callable[[], bytes]]  # None = text-only call
    task_id: Optional[str] = None
    kind: str = "task"
    system: str = P.SYSTEM_PROMPT


class VlmClient:
    def __init__(self, cache: C.ResponseCache, transport: Optional[httpx.AsyncBaseTransport] = None,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep, temperature: float = TEMPERATURE,
                 max_tokens: int = MAX_TOKENS, timeout_s: float = HTTP_TIMEOUT_S, respect_rpd: bool = True):
        self.cache, self.sleep = cache, sleep
        self.temperature, self.max_tokens, self.respect_rpd = temperature, max_tokens, respect_rpd
        self.http = httpx.AsyncClient(transport=transport, timeout=timeout_s)
        self.stats = RunStats()
        self._buckets: dict[str, TokenBucket] = {}
        self._sems: dict[str, asyncio.Semaphore] = {}
        self._dead: set[str] = set()

    async def aclose(self) -> None:
        await self.http.aclose()

    def key_for(self, job: Job) -> tuple[str, str]:
        psha = C.prompt_sha(job.system, job.user_text)
        return C.make_key(job.image_sha256, psha, P.PROMPT_VERSION, job.model_id, self.temperature, self.max_tokens), psha

    def _limits(self, p: P.Provider) -> tuple[TokenBucket, asyncio.Semaphore]:
        if p.name not in self._buckets:
            self._buckets[p.name] = TokenBucket(p.rpm, sleep=self.sleep)
            self._sems[p.name] = asyncio.Semaphore(p.concurrency)
        return self._buckets[p.name], self._sems[p.name]

    async def ask(self, job: Job) -> C.Record:
        key, psha = self.key_for(job)
        hit = self.cache.get(key)
        if hit is not None and hit.status == C.OK:
            self.stats.cache_hits += 1
            return hit
        provider, model = P.resolve(job.model_id)
        meta = dict(image_sha256=job.image_sha256, prompt_sha256=psha, prompt_version=P.PROMPT_VERSION, model_id=job.model_id,
                    provider=provider.name, temperature=self.temperature, max_tokens=self.max_tokens, task_id=job.task_id, kind=job.kind)

        def pending(reason: str) -> C.Record:
            self.cache.put(key, status=C.PENDING_QUOTA, error=reason, **meta)
            self.stats.pending_quota += 1
            return C.Record(key, C.PENDING_QUOTA, error=reason)

        if job.model_id in self._dead:
            return pending("model quota exhausted earlier in this run")
        if not provider.available():
            self.cache.put(key, status=C.ERROR, error=f"missing {provider.env_key}", **meta)
            self.stats.errors += 1
            return C.Record(key, C.ERROR, error=f"missing {provider.env_key}")
        bucket, sem = self._limits(provider)
        async with sem:
            if job.model_id in self._dead:
                return pending("model quota exhausted earlier in this run")
            again = self.cache.get(key)  # an identical job (same image + prompt) may have completed while we queued
            if again is not None and again.status == C.OK:
                self.stats.cache_hits += 1
                return again
            try:
                rec = await self._call(provider, model, job, key, meta, bucket)
            except QuotaExhausted as ex:
                # quotas are per model: one model without allowance must not stop its provider's other models
                if job.model_id not in self._dead:
                    self._dead.add(job.model_id)
                    self.stats.exhausted.append(job.model_id)
                return pending(str(ex))
        return rec

    async def _call(self, provider: P.Provider, model: str, job: Job, key: str, meta: dict, bucket: TokenBucket) -> C.Record:
        img_b64 = base64.b64encode(job.image_loader()).decode("ascii") if job.image_loader else None
        url, headers, body = P.build_request(provider, model, job.user_text, img_b64, self.temperature, self.max_tokens, job.system)
        last_err, last_status = "no attempt made", None
        for attempt in range(MAX_RETRIES + 1):
            if self.respect_rpd and self.cache.rpd_used(provider.name) >= provider.rpd:
                raise QuotaExhausted(f"client-side daily budget reached for {provider.name} ({provider.rpd} requests)")
            await bucket.acquire()
            t0 = time.perf_counter()
            self.stats.api_calls += 1
            self.cache.rpd_add(provider.name)
            try:
                resp = await self.http.post(url, headers=headers, json=body)
            except httpx.HTTPError as ex:
                last_err, last_status = f"transport: {type(ex).__name__}: {ex}", None
                self.stats.retries += 1
                await self.sleep(backoff_delay(attempt))
                continue
            latency = (time.perf_counter() - t0) * 1000
            last_status = resp.status_code
            if resp.status_code == 200:
                try:
                    data = resp.json()
                    if isinstance(data, dict) and data.get("error"):  # some gateways return 200 + error body
                        raise ValueError(str(data["error"])[:300])
                    text, pt, ct = P.parse_response(provider, data)
                except ValueError as ex:
                    last_err = f"bad payload: {ex}"
                    if any(h in last_err.lower() for h in _DAILY_HINTS):
                        raise QuotaExhausted(last_err) from ex
                    self.stats.retries += 1
                    await self.sleep(backoff_delay(attempt))
                    continue
                self.cache.put(key, status=C.OK, http_status=200, raw_text=text, parsed=rc.extract_json(text), latency_ms=latency,
                               prompt_tokens=pt, completion_tokens=ct, **meta)
                self.stats.ok += 1
                return C.Record(key, C.OK, text, 200, None, latency, pt, ct)
            full = resp.text
            last_err = f"HTTP {resp.status_code}: {full[:600]}"
            if resp.status_code == 402 or (resp.status_code == 429 and any(h in full.lower() for h in _DAILY_HINTS)):
                raise QuotaExhausted(last_err)
            if resp.status_code == 429 or resp.status_code >= 500:
                self.stats.retries += 1
                hint = parse_retry_after(resp.headers.get("retry-after"))
                await self.sleep(backoff_delay(attempt, hint if hint is not None else body_retry_delay(full)))
                continue
            break  # other 4xx: not retryable (bad key, unknown model, rejected input)
        if last_status == 429:  # still throttled after every retry: checkpoint instead of recording a hard error
            raise QuotaExhausted(last_err)
        self.cache.put(key, status=C.ERROR, http_status=last_status, error=last_err, **meta)
        self.stats.errors += 1
        return C.Record(key, C.ERROR, http_status=last_status, error=last_err)


def task_job(task: TaskInstance, model_id: str, data_dir: Path) -> Job:
    return Job(model_id, task.question.prompt_text, task.audit_receipt.image_sha256,
               lambda p=data_dir / task.image_path: p.read_bytes(), task.task_id, "task")


async def run_jobs(client: VlmClient, jobs: list[Job], progress: Optional[Callable[[int, int, C.Record], None]] = None) -> list[C.Record]:
    t0 = time.perf_counter()
    done = 0

    async def one(j: Job) -> C.Record:
        nonlocal done
        rec = await client.ask(j)
        done += 1
        if progress:
            progress(done, len(jobs), rec)
        return rec

    out = await asyncio.gather(*(one(j) for j in jobs))
    client.stats.elapsed_s = round(time.perf_counter() - t0, 4)
    return list(out)


def run_benchmark(data_dir: str | Path, pairs: list[CounterfactualPair], models: list[str], cache_path: str | Path,
                  limit: int = 0, transport: Optional[httpx.AsyncBaseTransport] = None,
                  progress: Optional[Callable[[int, int, C.Record], None]] = None) -> RunStats:
    """Ask every model every task (first `limit` tasks if set). Returns call statistics; answers live in the cache."""
    data_dir = Path(data_dir)
    tasks = [t for p in pairs for t in (p.original, p.counterfactual)]
    if limit:
        tasks = tasks[:limit]
    cache = C.ResponseCache(cache_path)

    async def go() -> RunStats:
        client = VlmClient(cache, transport=transport)
        try:
            await run_jobs(client, [task_job(t, m, data_dir) for m in models for t in tasks], progress)
        finally:
            await client.aclose()
        return client.stats

    try:
        return asyncio.run(go())
    finally:
        cache.close()


def collect_verdicts(pairs: list[CounterfactualPair], cache: C.ResponseCache, model_id: str, temperature: float = TEMPERATURE,
                     max_tokens: int = MAX_TOKENS) -> dict[str, EvalVerdict]:
    """Grade whatever real responses the ledger holds for this model. Tasks without an OK row get no verdict."""
    out: dict[str, EvalVerdict] = {}
    for p in pairs:
        for t in (p.original, p.counterfactual):
            key = C.make_key(t.audit_receipt.image_sha256, C.prompt_sha(P.SYSTEM_PROMPT, t.question.prompt_text), P.PROMPT_VERSION,
                             model_id, temperature, max_tokens)
            rec = cache.get(key)
            if rec is not None and rec.status == C.OK:
                out[t.task_id] = verify_response(t, model_id, rec.raw_text)
    return out
