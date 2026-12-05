"""Diagnostic Studio backend.

Zero-Key Replay: with an empty .env the API serves the committed golden bundle (tasks, audit
receipts, cached real model responses) and everything in the UI works offline. Nothing here
ever calls a model; live generation is the deterministic factory, grading is the symbolic verifier.

    uvicorn verisight.api.server:app --port 8000
    VERISIGHT_BUNDLE=<dataset dir>   override the served bundle (default data/golden_bundle)
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from verisight.core.rng import Rng
from verisight.core.schema import DOMAINS, TIERS, CounterfactualPair, RealismConfig
from verisight.domains import registry
from verisight.eval import cache as C
from verisight.eval import providers as P
from verisight.exporters.report_generator import build_results
from verisight.exporters.rlvr_exporter import export_rlvr
from verisight.factory import GenerationError, compile_pair, load_manifest, load_pairs, png_bytes
from verisight.verification import reward_core as rc
from verisight.verification.answer_verifier import ground_truth, wilson

ROOT = Path(__file__).resolve().parents[2]
UI_DIST = ROOT / "ui" / "dist"


def bundle_dir() -> Path:
    return Path(os.environ.get("VERISIGHT_BUNDLE", ROOT / "data" / "golden_bundle")).resolve()


def live_dir() -> Path:
    return Path(os.environ.get("VERISIGHT_LIVE_DIR", ROOT / "data" / "live")).resolve()


class State:
    """Lazy, mtime-invalidated view of the bundle on disk."""

    def __init__(self) -> None:
        self.stamp: Optional[tuple] = None
        self.pairs: dict[str, CounterfactualPair] = {}
        self.manifest: dict = {}
        self.results: dict = {}
        self.live: dict[str, CounterfactualPair] = {}

    def _stamp(self) -> tuple:
        d = bundle_dir()
        files = [d / "manifest.json", d / "cache.db", d / "human_baseline.json", d / "blind_gate.json"]
        files += sorted(d.glob("cliff_*.json")) + sorted(d.glob("remediation_*.json"))
        return tuple((str(f), f.stat().st_mtime_ns) for f in files if f.exists())

    def load(self) -> "State":
        d = bundle_dir()
        if not (d / "manifest.json").exists():
            raise HTTPException(503, f"no bundle at {d}: run `verisight generate --out {d}` or set VERISIGHT_BUNDLE")
        stamp = self._stamp()
        if stamp != self.stamp:
            self.manifest = load_manifest(d)
            pairs = load_pairs(d)
            self.pairs = {p.pair_id: p for p in pairs}
            self.results = build_results(d, pairs)
            self.stamp = stamp
        return self

    def task(self, task_id: str):
        for store in (self.pairs, self.live):
            p = store.get(task_id.rsplit(".", 1)[0])
            if p:
                return p.original if task_id.endswith(".o") else p.counterfactual
        raise HTTPException(404, f"unknown task {task_id}")


state = State()
_render_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vs-render")  # Playwright objects are thread-bound
_render_ctx = None
app = FastAPI(title="VeriSight Diagnostic Studio", version="1.0.0")


def _raw_responses(task_ids: list[str]) -> dict:
    """task_id -> model -> raw cached text (real responses only)."""
    db = bundle_dir() / "cache.db"
    out: dict = {t: {} for t in task_ids}
    if not db.exists():
        return out
    ledger = C.ResponseCache(db)
    try:
        q = "SELECT task_id, model_id, raw_text, latency_ms FROM responses WHERE status='OK' AND kind='task' AND task_id IN (%s)" % ",".join("?" * len(task_ids))
        for tid, model, raw, lat in ledger.db.execute(q, task_ids).fetchall():
            out[tid][model] = {"raw": raw, "latency_ms": lat}
    finally:
        ledger.close()
    return out


@app.get("/api/health")
def health():
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    keys = {p.name: p.available() for p in P.PROVIDERS.values() if p.env_key}
    d = bundle_dir()
    ok = (d / "manifest.json").exists()
    st = state.load() if ok else None
    return {"mode": "live" if any(keys.values()) else "zero-key replay", "keys": keys, "bundle": d.name, "bundle_ready": ok,
            "n_pairs": len(st.pairs) if st else 0, "models": sorted(st.results["models"]) if st else [],
            "domains": {dom: [s.name for s in registry.subtypes(dom)] for dom in DOMAINS}, "tiers": list(TIERS),
            "prompt_version": P.PROMPT_VERSION, "reward_core_version": rc.REWARD_CORE_VERSION}


@app.get("/api/results")
def results():
    res = state.load().results
    return {k: v for k, v in res.items() if k != "verdicts"}


@app.get("/api/pairs")
def pairs():
    st = state.load()
    out = []
    for e in st.manifest["pairs"]:
        row = {k: e[k] for k in ("pair_id", "domain", "subtype", "tier", "realism", "edit")}
        row["answers"] = [t["answer"] for t in e["tasks"]]
        row["models"] = {}
        for m, verdicts in st.results["verdicts"].items():
            vo, vc = verdicts.get(e["tasks"][0]["task_id"]), verdicts.get(e["tasks"][1]["task_id"])
            if vo and vc:
                row["models"][m] = {"jga": [vo["jga"], vc["jga"]], "aa": [vo["aa"], vc["aa"]], "cpc": vo["jga"] and vc["jga"]}
        out.append(row)
    return out


def _pair_payload(p: CounterfactualPair, base: str, st: State, with_responses: bool) -> dict:
    raws = _raw_responses([p.original.task_id, p.counterfactual.task_id]) if with_responses else {}
    tasks = []
    for t in (p.original, p.counterfactual):
        responses = []
        for m, r in sorted(raws.get(t.task_id, {}).items()):
            v = st.results.get("verdicts", {}).get(m, {}).get(t.task_id) or rc.grade(r["raw"], ground_truth(t.question))
            responses.append({"model": m, "raw": r["raw"], "latency_ms": r["latency_ms"], "verdict": v})
        tasks.append({"task_id": t.task_id, "twin_role": t.twin_role, "image_url": f"{base}/{t.image_path}",
                      "width": t.scene_graph.canvas_width, "height": t.scene_graph.canvas_height, "question": t.question.model_dump(mode="json"),
                      "audit_receipt": t.audit_receipt.model_dump(mode="json"), "realism": {k: v for k, v in t.realism_applied.items() if k != "H"},
                      "homography": t.realism_applied.get("H"), "knobs": t.scene_graph.difficulty_knobs,
                      "labels": [e.polygon_norm for e in t.scene_graph.entities if e.kind == "text"],
                      "n_entities": len(t.scene_graph.entities), "responses": responses})
    return {"pair_id": p.pair_id, "domain": p.domain, "subtype": p.subtype, "tier": p.original.scene_graph.difficulty_tier,
            "edit_description": p.edit_description, "edit_distance": p.edit_distance, "tasks": tasks}


@app.get("/api/pairs/{pair_id}")
def pair(pair_id: str):
    st = state.load()
    if pair_id not in st.pairs:
        raise HTTPException(404, f"unknown pair {pair_id}")
    return _pair_payload(st.pairs[pair_id], "/bundle", st, True)


@app.get("/bundle/{path:path}")
def bundle_file(path: str):
    return _safe_file(bundle_dir(), path)


@app.get("/live/{path:path}")
def live_file(path: str):
    return _safe_file(live_dir(), path)


def _safe_file(root: Path, path: str) -> FileResponse:
    f = (root / path).resolve()
    if not f.is_relative_to(root) or not f.is_file() or f.suffix.lower() not in (".png", ".json", ".md", ".html"):
        raise HTTPException(404, "not found")
    return FileResponse(f)


# ----------------------------------------------------------------------------- live factory
class GenerateRequest(BaseModel):
    domain: str
    subtype: str
    tier: str = "medium"
    seed: int = Field(default=1, ge=0, le=2 ** 31)
    realism: str = "clean"
    strength: float = Field(default=1.0, ge=0, le=2)


def _generate_sync(req: GenerateRequest) -> tuple[CounterfactualPair, list[dict]]:
    global _render_ctx
    from verisight.domains.base import RenderContext

    if _render_ctx is None:
        _render_ctx = RenderContext()
    st = registry.get(req.domain, req.subtype)
    pair_id = f"live-{req.subtype}-{req.tier}-{req.realism}-{req.seed}"
    cp = compile_pair(st, pair_id, Rng(req.seed, req.domain, req.subtype, req.tier).randint(0, 2 ** 53 - 1), req.tier,
                      RealismConfig(preset=req.realism, strength=req.strength), _render_ctx)
    out = live_dir()
    (out / "images").mkdir(parents=True, exist_ok=True)
    for t in (cp.pair.original, cp.pair.counterfactual):
        (out / t.image_path).write_bytes(png_bytes(cp.images[t.task_id]))
    return cp.pair, cp.rejections


@app.post("/api/generate")
async def generate(req: GenerateRequest):
    if req.domain not in DOMAINS or req.tier not in TIERS:
        raise HTTPException(422, "unknown domain or tier")
    try:
        registry.get(req.domain, req.subtype)
        RealismConfig(preset=req.realism)
    except (KeyError, ValueError) as ex:
        raise HTTPException(422, f"unknown subtype or realism preset: {ex}") from ex
    t0 = time.perf_counter()
    try:
        p, rejections = await asyncio.get_running_loop().run_in_executor(_render_pool, _generate_sync, req)
    except GenerationError as ex:
        return {"ok": False, "error": str(ex), "rejections": getattr(ex, "rejections", [])}
    state.live[p.pair_id] = p
    out = _pair_payload(p, "/live", state, False)
    out.update(ok=True, elapsed_ms=round((time.perf_counter() - t0) * 1000), rejections=rejections, llm_calls=0)
    return out


# ----------------------------------------------------------------------------- verifier + quiz
class VerifyRequest(BaseModel):
    task_id: str
    response_text: str


@app.post("/api/verify")
def verify(req: VerifyRequest):
    st = state.load()
    t = st.task(req.task_id)
    out = rc.compute_reward(req.response_text, ground_truth(t.question))
    out["ground_truth"] = ground_truth(t.question)
    return out


@app.get("/api/quiz")
def quiz(n: int = 20, seed: int = 1):
    st = state.load()
    tasks = [t for p in st.pairs.values() for t in (p.original, p.counterfactual)]
    picked = Rng(seed, "quiz").sample(tasks, min(max(1, n), len(tasks)))
    # one twin per pair at most, so nobody can answer by diffing twins
    seen, out = set(), []
    for t in picked:
        if t.pair_id in seen:
            continue
        seen.add(t.pair_id)
        out.append({"task_id": t.task_id, "image_url": f"/bundle/{t.image_path}", "prompt": t.question.prompt_text,
                    "answer_type": t.question.answer_type, "answer_space": t.question.answer_space, "unit": t.question.unit,
                    "width": t.scene_graph.canvas_width, "height": t.scene_graph.canvas_height,
                    "domain": t.scene_graph.domain, "subtype": t.scene_graph.subtype, "tier": t.scene_graph.difficulty_tier})
    return {"seed": seed, "tasks": out}


class QuizAnswer(BaseModel):
    task_id: str
    answer: str
    point: Optional[list[float]] = None
    seconds: Optional[float] = None


class QuizSubmit(BaseModel):
    participant: str = Field(default="participant", max_length=60)
    seed: int = 1
    answers: list[QuizAnswer]


@app.post("/api/quiz/submit")
def quiz_submit(sub: QuizSubmit):
    st = state.load()
    rows = []
    for a in sub.answers:
        t = st.task(a.task_id)
        v = rc.grade({"answer": a.answer, "evidence_point": a.point}, ground_truth(t.question))
        rows.append({"task_id": a.task_id, "subtype": t.scene_graph.subtype, "tier": t.scene_graph.difficulty_tier, "answer": a.answer,
                     "point": a.point, "seconds": a.seconds, "aa": v["aa"], "ga": v["ga_strict"], "jga": v["jga"],
                     "expected": t.question.expected_answer, "target_polygon_norm": t.question.target_polygon_norm})
    n = len(rows)
    if n == 0:
        raise HTTPException(422, "no answers submitted")
    k = {m: sum(r[m] for r in rows) for m in ("aa", "ga", "jga")}
    lo, hi = wilson(k["jga"], n)
    session = {"participant": sub.participant, "seed": sub.seed, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "n": n,
               "aa": round(k["aa"] / n, 4), "ga": round(k["ga"] / n, 4), "jga": round(k["jga"] / n, 4),
               "jga_ci95": [round(lo, 4), round(hi, 4)], "rows": rows}
    f = bundle_dir() / "human_baseline.json"
    doc = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"sessions": []}
    doc["sessions"].append(session)
    f.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    return session


# ----------------------------------------------------------------------------- RLVR export
@app.get("/api/rlvr/preview")
def rlvr_preview(limit: int = 3):
    st = state.load()
    rows = []
    for p in list(st.pairs.values())[:limit]:
        t = p.original
        rows.append({"id": t.task_id, "pair_id": t.pair_id, "image": t.image_path, "prompt": t.question.prompt_text,
                     "ground_truth": ground_truth(t.question)})
    return {"n_tasks": 2 * len(st.pairs), "n_pairs": len(st.pairs), "rows": rows, "files": [
        "train.jsonl", "pairs.jsonl", "images/", "compute_reward.py", "reward_adapters.py", "verify_bundle.py", "dataset_info.json", "README.md"]}


@app.get("/api/rlvr/bundle.zip")
def rlvr_zip():
    import tempfile

    st = state.load()
    with tempfile.TemporaryDirectory() as tmp:
        export_rlvr(bundle_dir(), list(st.pairs.values()), tmp)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in sorted(Path(tmp).rglob("*")):
                if f.is_file():
                    zf.write(f, f"verisight_rlvr/{f.relative_to(tmp).as_posix()}")
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/zip", headers={"Content-Disposition": "attachment; filename=verisight_rlvr.zip"})


if UI_DIST.exists():
    app.mount("/", StaticFiles(directory=str(UI_DIST), html=True), name="ui")
