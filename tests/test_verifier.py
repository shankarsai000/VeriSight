import asyncio
import json
import time

import httpx
import pytest

from verisight.core import geometry as g
from verisight.core.rng import Rng
from verisight.core.schema import RealismConfig
from verisight.domains import registry
from verisight.eval import cache as C
from verisight.eval import providers as P
from verisight.eval.rate_limiter import TokenBucket, backoff_delay, parse_retry_after
from verisight.eval.runner import Job, VlmClient, collect_verdicts, run_benchmark, run_jobs
from verisight.factory import generate_dataset, load_pairs
from verisight.verification import blind_gate as bg
from verisight.verification import reward_core as rc
from verisight.verification.answer_verifier import mcnemar_exact, summarize, verify_pair, verify_response, wilson

SQUARE = [[400, 400], [500, 400], [500, 500], [400, 500]]


def gt(**kw):
    base = dict(answer_type="numeric_tolerance", expected_answer="14.2", acceptable_aliases=[], numeric_value=14.2,
                numeric_tolerance=0.5, unit="%", target_polygon_norm=SQUARE, answer_space=None)
    base.update(kw)
    return base


def resp(answer, point=(450, 450), **extra):
    return json.dumps({"answer": answer, "evidence_point": list(point) if point else None, "confidence": 0.8, **extra})


# ------------------------------------------------------------------ canonicalisation (Law 3)
@pytest.mark.parametrize("ans", ["14.2%", "14.2", " 14.20 % ", 14.2, "0.142", "about 14.2 percent", "14.2 %"])
def test_tc22_equivalent_numeric_formats_accepted(ans):
    assert rc.grade(resp(ans), gt(numeric_tolerance=0.01))["aa"] is True


@pytest.mark.parametrize("raw,want", [("1,420.50", 1420.5), ("(1,420.50)", -1420.5), ("-3.5", -3.5), ("−3.5", -3.5),
                                      ("$9,359.50", 9359.5), ("37 ms", 37.0), ("  12 ", 12.0), ("1e3", 1000.0), (7, 7.0)])
def test_parse_number(raw, want):
    assert rc.parse_number(raw) == pytest.approx(want)


@pytest.mark.parametrize("raw", ["between 30 and 40", "n/a", "", None, True, "twelve"])
def test_parse_number_rejects_ambiguous(raw):
    assert rc.parse_number(raw) is None


def test_fraction_reading_only_when_unambiguous():
    assert rc.grade(resp("0.142"), gt(unit=None, numeric_tolerance=0.01))["aa"] is False  # no % unit -> not rescaled
    assert rc.grade(resp("0.5"), gt(numeric_value=0.5, expected_answer="0.5", numeric_tolerance=0.01))["aa"] is True
    assert rc.grade(resp("50"), gt(numeric_value=0.5, expected_answer="0.5", numeric_tolerance=0.01))["aa"] is False


def test_tc23_tolerance_boundary():
    tol = 0.5
    assert rc.grade(resp(14.2 + 0.9 * tol), gt(numeric_tolerance=tol))["aa"] is True
    assert rc.grade(resp(14.2 + 1.0 * tol), gt(numeric_tolerance=tol))["aa"] is True
    assert rc.grade(resp(14.2 + 1.15 * tol), gt(numeric_tolerance=tol))["aa"] is False
    assert rc.grade(resp(14.2 - 1.15 * tol), gt(numeric_tolerance=tol))["aa"] is False


def test_exact_string_and_answer_space():
    q = gt(answer_type="exact_string", expected_answer="Volans", numeric_value=None, unit=None,
           answer_space=["Volans", "Carina", "Orion"])
    for ok in ["Volans", "volans", " 'Volans'. ", "The Volans panel", "**Volans**"]:
        assert rc.grade(resp(ok), q)["aa"] is True, ok
    for bad in ["Carina", "Volans or Carina", "", "Vol", "Volanss"]:
        assert rc.grade(resp(bad), q)["aa"] is False, bad
    series = gt(answer_type="exact_string", expected_answer="Series M", numeric_value=None, unit=None,
                answer_space=["Series M", "Series R"])
    assert rc.grade(resp("Series M (line, right axis)"), series)["aa"] is True
    assert rc.grade(resp("Series R"), series)["aa"] is False
    pins = gt(answer_type="exact_string", expected_answer="B1", numeric_value=None, unit=None, answer_space=["B1", "B10", "B11"])
    assert rc.grade(resp("B10"), pins)["aa"] is False and rc.grade(resp("terminal B1"), pins)["aa"] is True


def test_boolean_and_ordered_list():
    b = gt(answer_type="boolean", expected_answer="yes", numeric_value=None, unit=None, answer_space=["yes", "no"])
    for ok in ["yes", "Yes.", True, "ON", "true", "Yes, it is enabled"]:
        assert rc.grade(resp(ok), b)["aa"] is True, ok
    for bad in ["no", False, "off", "maybe"]:
        assert rc.grade(resp(bad), b)["aa"] is False, bad
    lst = gt(answer_type="ordered_list", expected_answer="Vega, Orion, Lyra", numeric_value=None, unit=None)
    assert rc.grade(resp("vega -> orion -> lyra"), lst)["aa"] is True
    assert rc.grade(resp(["Vega", "Orion", "Lyra"]), lst)["aa"] is True
    assert rc.grade(resp("Orion, Vega, Lyra"), lst)["aa"] is False


# ------------------------------------------------------------------ grounding
def test_tc24_correct_answer_wrong_location_is_ungrounded():
    v = rc.grade(resp("14.2", (100, 100)), gt())
    assert v["aa"] and not v["ga_strict"] and not v["jga"] and "ungrounded_guess" in v["flags"]
    assert rc.compute_reward(resp("14.2", (100, 100)), gt())["reward"] == 0.0
    assert rc.compute_reward(resp("14.2", (100, 100)), gt(), partial=0.5)["reward"] == 0.5


def test_grounding_margin_reported_separately():
    v = rc.grade(resp("14.2", (508, 450)), gt())
    assert not v["ga_strict"] and v["ga_margin"] and v["grounding_distance_norm"] == pytest.approx(8)
    assert not v["jga"]  # the grace margin never upgrades JGA
    v = rc.grade(resp("14.2", (520, 450)), gt())
    assert not v["ga_margin"]


def test_grounded_wrong_answer_flag():
    v = rc.grade(resp("99", (450, 450)), gt())
    assert v["ga_strict"] and not v["aa"] and "grounded_wrong_answer" in v["flags"] and not v["jga"]


@pytest.mark.parametrize("pt", [[1400, -50], [-1, 450], [450, 1000.5]])
def test_tc27_out_of_range_point_is_flagged_not_clamped(pt):
    v = rc.grade(resp("14.2", pt), gt(target_polygon_norm=[[900, 0], [1000, 0], [1000, 100], [900, 100]]))
    assert v["aa"] and not v["ga_strict"] and not v["ga_margin"] and "evidence_out_of_range" in v["flags"]


def test_reward_core_geometry_matches_core_geometry():
    r = Rng(3)
    poly = [[100, 100], [600, 150], [700, 500], [400, 420], [150, 600]]
    for _ in range(500):
        x, y = r.randint(0, 1000), r.randint(0, 1000)
        assert rc.point_in_polygon(x, y, poly) == g.point_in_polygon(x, y, poly)
        assert rc.point_polygon_distance(x, y, poly) == pytest.approx(g.point_polygon_distance(x, y, poly))


# ------------------------------------------------------------------ robust parsing
def test_tc25_fenced_json_with_commentary():
    raw = 'Sure! Here is my answer:\n```json\n{"answer": "14.2%", "evidence_point": [450, 450], "confidence": 0.9,}\n```\nHope that helps.'
    v = rc.grade(raw, gt())
    assert v["parse_ok"] and v["jga"]


@pytest.mark.parametrize("raw", [
    "{'answer': '14.2', 'evidence_point': [450, 450]}",
    'prefix {"answer": "14.2", "evidence_point": {"x": 450, "y": 450}} suffix {"other": 1}',
    '{"answer": "14.2", "evidence_point": "[450, 450]"}',
    'answer: 14.2, evidence_point: [450, 450]',
    '{"reasoning_brief": "the bar {tall one}", "answer": "14.2", "evidence_point": [450.0, 450.0]}',
])
def test_parser_fallbacks(raw):
    v = rc.grade(raw, gt())
    assert v["parse_ok"] and v["jga"], v


@pytest.mark.parametrize("raw", ["", "I cannot see the image.", "{", "[]", None, 42, '{"evidence_point": [450, 450]}',
                                 '{"answer": "14.2"}', '{"answer": "14.2", "evidence_point": [1, 2, 3]}',
                                 '{"answer": {"nested": 1}, "evidence_point": ["a", "b"]}', "{" * 5000])
def test_malformed_output_never_raises_and_never_scores_jga(raw):
    v = rc.grade(raw, gt())
    assert v["jga"] is False
    assert rc.compute_reward(raw, gt())["reward"] == 0.0


# ------------------------------------------------------------------ twins
def twin_gts():
    a = gt(answer_type="exact_string", expected_answer="green", numeric_value=None, unit=None, answer_space=["green", "amber", "red"])
    b = dict(a, expected_answer="amber")
    return a, b


def test_tc26_pair_consistency_and_prior_flip():
    a, b = twin_gts()
    vo, vstale = rc.grade(resp("green"), a), rc.grade(resp("green"), b)
    po = rc.pair_outcome(vo, vstale, a, b)
    assert vo["jga"] and po == {"cpc": False, "both_aa": False, "prior_flip": True, "answer_invariant": True}
    ok = rc.pair_outcome(vo, rc.grade(resp("amber"), b), a, b)
    assert ok["cpc"] and not ok["prior_flip"]
    wrong_other = rc.pair_outcome(vo, rc.grade(resp("red"), b), a, b)
    assert not wrong_other["cpc"] and not wrong_other["prior_flip"]  # wrong, but not anchored on the old answer
    ungrounded = rc.pair_outcome(vo, rc.grade(resp("amber", (10, 10)), b), a, b)
    assert not ungrounded["cpc"] and ungrounded["both_aa"]
    assert rc.compute_pair_reward(resp("green"), resp("amber"), a, b)["reward"] == 1.0
    assert rc.compute_pair_reward(resp("green"), resp("green"), a, b)["reward"] == 0.0


def test_statistics_helpers():
    lo, hi = wilson(50, 100)
    assert lo == pytest.approx(0.4038, abs=1e-3) and hi == pytest.approx(0.5962, abs=1e-3)
    assert wilson(0, 0) == (0.0, 0.0) and wilson(0, 20)[0] == 0.0 and wilson(20, 20)[1] == 1.0
    assert mcnemar_exact(0, 0) == 1.0 and mcnemar_exact(10, 0) == pytest.approx(2 / 1024)
    assert mcnemar_exact(5, 5) == 1.0


# ------------------------------------------------------------------ dataset-level: verifier + client + cache
@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    d = tmp_path_factory.mktemp("ds")
    generate_dataset(d, 7, 2, RealismConfig(), domains=["charts", "topologies", "spatial_gauges"])
    return d, load_pairs(d)


def oracle_text(task, wrong=False, point=None):
    q = task.question
    cx, cy = g.centroid(q.target_polygon_norm)
    return json.dumps({"answer": "definitely-wrong-000" if wrong else q.expected_answer,
                       "evidence_point": point or [round(cx), round(cy)], "confidence": 1.0})


def test_verify_response_on_real_tasks(dataset):
    _, pairs = dataset
    for p in pairs:
        for t in (p.original, p.counterfactual):
            assert verify_response(t, "m", oracle_text(t)).jga, t.task_id
            assert not verify_response(t, "m", oracle_text(t, wrong=True)).aa
            assert not verify_response(t, "m", None).parse_ok
        # the original's answer never satisfies the twin (Law 5) and vice versa
        stale = verify_response(p.counterfactual, "m", oracle_text(p.original))
        assert not stale.aa
        po = verify_pair(p, verify_response(p.original, "m", oracle_text(p.original)), stale)
        assert po["prior_flip"] and not po["cpc"]


def test_summarize_counts(dataset):
    _, pairs = dataset
    verdicts = {}
    for i, p in enumerate(pairs):
        verdicts[p.original.task_id] = verify_response(p.original, "m", oracle_text(p.original))
        if i % 2 == 0:
            verdicts[p.counterfactual.task_id] = verify_response(p.counterfactual, "m", oracle_text(p.counterfactual))
        else:
            verdicts[p.counterfactual.task_id] = verify_response(p.counterfactual, "m", oracle_text(p.original))
    s = summarize(pairs, verdicts)["scopes"]["overall"]
    n = len(pairs)
    assert s["n_pairs"] == n and s["CPC"]["k"] == (n + 1) // 2 and s["PFR"]["k"] == n // 2
    assert s["AA"]["k"] == n + (n + 1) // 2
    partial = summarize(pairs, {pairs[0].original.task_id: verdicts[pairs[0].original.task_id]})
    assert partial["pairs_missing"] == n and "overall" not in partial["scopes"]  # nothing imputed


def test_static_blind_bound(dataset):
    _, pairs = dataset
    rep = bg.static_bound(pairs)
    assert rep["ok"] and rep["blind_cpc_upper_bound"] == 0.0
    png = bg.blank_png(1280, 800)
    assert bg.blank_sha(png) == bg.blank_sha(bg.blank_png(1280, 800)) != bg.blank_sha(bg.blank_png(1280, 800, "noise", 1))
    tasks = [p.original for p in pairs]
    blind = bg.evaluate_blind(tasks, {t.task_id: oracle_text(t, wrong=True) for t in tasks})
    assert blind["passed"] and blind["blind_correct"] == 0
    leaky = bg.evaluate_blind(tasks, {t.task_id: oracle_text(t) for t in tasks})
    assert not leaky["passed"] and leaky["leaking_templates"]


# ---- transport-level behaviour is tested against a local fake HTTP transport. These are tests of the
# ---- client's plumbing only; no benchmark number is ever produced from a fake response (Law 7).
def openai_ok(text):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": 9, "completion_tokens": 3}})


@pytest.fixture
def keys(monkeypatch):
    for k in ("OPENROUTER_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY", "GITHUB_TOKEN"):
        monkeypatch.setenv(k, "test-key")


def run(coro):
    return asyncio.run(coro)


def make_client(tmp_path, handler, sleeps):
    async def fake_sleep(s):
        sleeps.append(s)

    return VlmClient(C.ResponseCache(tmp_path / "cache.db"), transport=httpx.MockTransport(handler), sleep=fake_sleep)


def job(i=0, model="groq:test-model"):
    return Job(model, f"question {i}", f"{i:064d}", lambda: b"png-bytes", f"task-{i}")


def test_cache_key_depends_on_every_component():
    base = dict(image_sha256="a" * 64, prompt_sha256="b" * 64, prompt_version="v1.0", model_id="m", temperature=0.0, max_tokens=400)
    k = C.make_key(**base)
    for field, val in [("image_sha256", "c" * 64), ("prompt_sha256", "d" * 64), ("prompt_version", "v1.1"), ("model_id", "m2"),
                       ("temperature", 0.2), ("max_tokens", 401)]:
        assert C.make_key(**{**base, field: val}) != k
    assert C.prompt_sha("s", "q1") != C.prompt_sha("s", "q2")


def test_tc28_429_retry_after_then_success(tmp_path, keys):
    calls, sleeps = [], []

    def handler(req):
        calls.append(req)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "1"}, json={"error": "rate limited"})
        return openai_ok('{"answer": "x", "evidence_point": [1, 2]}')

    client = make_client(tmp_path, handler, sleeps)
    rec = run(client.ask(job()))
    assert rec.status == C.OK and len(calls) == 2 and 1.0 in sleeps
    assert client.stats.retries == 1 and client.stats.ok == 1 and client.stats.errors == 0
    body = json.loads(calls[0].content)
    assert body["model"] == "test-model" and body["temperature"] == 0.0
    assert body["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert calls[0].headers["authorization"] == "Bearer test-key"
    # second ask: served from the ledger, zero network
    again = run(client.ask(job()))
    assert again.from_cache and len(calls) == 2 and client.stats.cache_hits == 1
    run(client.aclose())


def test_5xx_backoff_and_final_error_is_not_cached_as_ok(tmp_path, keys):
    sleeps, n = [], [0]

    def handler(req):
        n[0] += 1
        return httpx.Response(503, text="overloaded")

    client = make_client(tmp_path, handler, sleeps)
    client._sems["groq"] = asyncio.Semaphore(1)
    client._buckets["groq"] = TokenBucket(60000, burst=100, sleep=client.sleep)  # isolate backoff from RPM throttling
    rec = run(client.ask(job()))
    assert rec.status == C.ERROR and n[0] == 6 and len(sleeps) == 6
    assert all(2 ** i <= s <= 2 ** i + 1.5 for i, s in enumerate(sleeps))  # 2^attempt + U(0, 1.5)
    ok_client = VlmClient(client.cache, transport=httpx.MockTransport(lambda r: openai_ok('{"answer": 1}')), sleep=client.sleep)
    assert run(ok_client.ask(job())).status == C.OK  # an ERROR row is retried, never served as a result
    run(client.aclose()), run(ok_client.aclose())


def test_non_retryable_4xx(tmp_path, keys):
    n = [0]

    def handler(req):
        n[0] += 1
        return httpx.Response(404, json={"error": "model not found"})

    client = make_client(tmp_path, handler, [])
    rec = run(client.ask(job()))
    assert rec.status == C.ERROR and rec.http_status == 404 and n[0] == 1
    run(client.aclose())


def test_402_quota_checkpoints_and_resume_loses_nothing(tmp_path, keys):
    served = []

    def handler(req):
        if len(served) >= 3:
            return httpx.Response(402, json={"error": "insufficient credits"})
        served.append(1)
        return openai_ok('{"answer": "ok"}')

    client = make_client(tmp_path, handler, [])
    client._sems["groq"] = asyncio.Semaphore(1)
    client._buckets["groq"] = TokenBucket(6000, sleep=client.sleep)
    recs = run(run_jobs(client, [job(i) for i in range(6)]))
    assert [r.status for r in recs].count(C.OK) == 3 and [r.status for r in recs].count(C.PENDING_QUOTA) == 3
    assert client.stats.exhausted == ["groq:test-model"] and client.stats.pending_quota == 3
    run(client.aclose())
    # quota is back: resume completes only the pending three (TC-29)
    hits = []
    resumed = VlmClient(client.cache, transport=httpx.MockTransport(lambda r: (hits.append(1), openai_ok('{"answer": "ok"}'))[1]),
                        sleep=client.sleep)
    t0 = time.perf_counter()
    recs = run(run_jobs(resumed, [job(i) for i in range(6)]))
    assert all(r.status == C.OK for r in recs) and len(hits) == 3 and resumed.stats.cache_hits == 3
    assert time.perf_counter() - t0 < 2.0
    run(resumed.aclose())


def test_daily_limit_429_is_treated_as_quota(tmp_path, keys):
    client = make_client(tmp_path, lambda r: httpx.Response(429, json={"error": {"message": "Rate limit exceeded: free-models-per-day"}}), [])
    rec = run(client.ask(job(model="openrouter:some/model:free")))
    assert rec.status == C.PENDING_QUOTA and client.stats.api_calls == 1
    run(client.aclose())


def test_missing_key_is_an_error_not_a_call(tmp_path, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    n = [0]
    client = make_client(tmp_path, lambda r: (n.__setitem__(0, n[0] + 1), openai_ok("{}"))[1], [])
    rec = run(client.ask(job()))
    assert rec.status == C.ERROR and "GROQ_API_KEY" in rec.error and n[0] == 0
    run(client.aclose())


def test_token_bucket_spacing():
    now, sleeps = [0.0], []

    async def fake_sleep(s):
        sleeps.append(s)
        now[0] += s

    async def go():
        tb = TokenBucket(60, burst=2, clock=lambda: now[0], sleep=fake_sleep)
        for _ in range(5):
            await tb.acquire()

    run(go())
    assert len(sleeps) == 3 and all(s == pytest.approx(1.0) for s in sleeps)  # burst of 2, then 1 request/second
    assert parse_retry_after("7") == 7.0 and parse_retry_after("9999") == 120.0 and parse_retry_after("Wed, 21 Oct") is None
    assert backoff_delay(3, 1.0) == 1.0 and 8.0 <= backoff_delay(3) <= 9.5


def test_provider_wire_formats(keys):
    p, m = P.resolve("gemini-3.5-flash")
    url, headers, body = P.build_request(p, m, "q", "QUJD", 0.0, 400)
    assert url.endswith("/models/gemini-3.5-flash:generateContent") and headers["x-goog-api-key"] == "test-key"
    assert body["contents"][0]["parts"][1]["inline_data"]["data"] == "QUJD" and "systemInstruction" in body
    assert P.parse_response(p, {"candidates": [{"content": {"parts": [{"text": "hi"}]}}]})[0] == "hi"
    thinking = {"candidates": [{"content": {"parts": [{"text": "let me think", "thought": True}, {"text": "answer"}]}}]}
    assert P.parse_response(p, thinking)[0] == "answer"  # reasoning trace is not the reply
    with pytest.raises(ValueError):  # budget spent on thinking -> no answer text -> retried, never graded as a reply
        P.parse_response(p, {"candidates": [{"content": {"parts": [{"text": "only thoughts", "thought": True}]}, "finishReason": "MAX_TOKENS"}]})
    assert "systemInstruction" not in P.build_request(*P.resolve("gemma-4-31b-it"), "q", None, 0.0, 400)[2]
    p, m = P.resolve("ollama:minicpm-v")
    url, _, body = P.build_request(p, m, "q", "QUJD", 0.0, 400)
    assert url.endswith("/api/chat") and body["messages"][1]["images"] == ["QUJD"] and body["stream"] is False
    assert P.resolve("qwen/qwen2.5-vl-72b-instruct:free")[0].name == "openrouter"
    assert P.resolve("openrouter:x/y:free") == (P.PROVIDERS["openrouter"], "x/y:free")
    with pytest.raises(KeyError):
        P.resolve("totally-unknown-model")
    with pytest.raises(ValueError):
        P.parse_response(P.PROVIDERS["groq"], {"choices": []})
    assert "[0, 1000]" in P.SYSTEM_PROMPT and "evidence_point" in P.SYSTEM_PROMPT


def test_run_benchmark_end_to_end_with_cache_replay(dataset, tmp_path, keys):
    d, pairs = dataset
    by_prompt = {}
    for p in pairs:
        for t in (p.original, p.counterfactual):
            by_prompt.setdefault(t.question.prompt_text, []).append(t)
    seen = []

    def handler(req):
        body = json.loads(req.content)
        seen.append(body["messages"][1]["content"][0]["text"])
        return openai_ok("I refuse.")  # plumbing only: an unparseable reply

    cache_path = tmp_path / "c.db"
    s1 = run_benchmark(d, pairs, ["groq:test-model"], cache_path, limit=8, transport=httpx.MockTransport(handler))
    assert s1.api_calls == 8 and s1.ok == 8 and s1.cache_hits == 0
    t0 = time.perf_counter()
    s2 = run_benchmark(d, pairs, ["groq:test-model"], cache_path, limit=8, transport=httpx.MockTransport(handler))
    assert s2.api_calls == 0 and s2.cache_hits == 8 and time.perf_counter() - t0 < 0.5 and len(seen) == 8
    ledger = C.ResponseCache(cache_path)
    verdicts = collect_verdicts(pairs, ledger, "groq:test-model")
    ledger.close()
    assert len(verdicts) == 8 and not any(v.parse_ok for v in verdicts.values())


def test_per_minute_429_is_retried_but_zero_allowance_stops_only_that_model(tmp_path, keys):
    """Gemini words every 429 as 'exceeded your current quota'. A per-minute throttle must be waited out using the
    retry hint in the body; 'limit: 0' means the model has no free allowance and only that model is parked."""
    from verisight.eval.runner import body_retry_delay

    assert body_retry_delay("... Please retry in 23.4s. ...") == pytest.approx(23.9)
    assert body_retry_delay('"retryDelay": "7s"') == pytest.approx(7.5) and body_retry_delay("nothing here") is None
    sleeps, calls = [], []
    minute = {"error": {"code": 429, "message": "You exceeded your current quota. Quota exceeded for metric: free_tier_requests, "
                                               "limit: 10, model: m. Please retry in 12s."}}
    zero = {"error": {"code": 429, "message": "You exceeded your current quota. Quota exceeded for metric: free_tier_requests, limit: 0, model: big"}}

    def handler(req):
        calls.append(req.url.path)
        if "big-model" in req.url.path:
            return httpx.Response(429, json=zero)
        if len([c for c in calls if "small-model" in c]) == 1:
            return httpx.Response(429, json=minute)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": '{"answer": "ok"}'}]}}]})

    client = make_client(tmp_path, handler, sleeps)
    client._sems["gemini"] = asyncio.Semaphore(1)
    client._buckets["gemini"] = TokenBucket(60000, burst=100, sleep=client.sleep)
    small = run(client.ask(job(0, "gemini:small-model")))
    assert small.status == C.OK and sleeps == [12.5]
    big = run(client.ask(job(1, "gemini:big-model")))
    assert big.status == C.PENDING_QUOTA and client.stats.exhausted == ["gemini:big-model"]
    assert run(client.ask(job(2, "gemini:big-model"))).status == C.PENDING_QUOTA and len([c for c in calls if "big-model" in c]) == 1
    assert run(client.ask(job(3, "gemini:small-model"))).status == C.OK  # the provider's other model keeps working
    run(client.aclose())
