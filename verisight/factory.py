"""The task factory: spec -> twins -> pixels -> realism -> audit -> sealed TaskInstances.

Pipeline for one counterfactual pair (deterministic in (seed, domain, subtype, tier, index)):

    sample S, mutate to S'  (resample on unsatisfiable constraints)
    assert edit_distance(S, S') == 1, A != A', identical prompt
    render both -> clean rasters + exact entity geometry
    resolve ONE realism parameter set, apply it to both twins
    audit each image + the pair; on failure log the reason and try the next attempt (max 5)
    normalise geometry to [0, 1000], hash, seal receipts
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import numpy as np
from PIL import Image

from verisight.core import geometry as g
from verisight.core import provenance as prov
from verisight.core.rng import Rng, derive_seed
from verisight.core.schema import (DOMAINS, TIERS, AuditReceipt, BBoxNorm, CounterfactualPair, QuestionSpec, RealismConfig,
                                   SceneGraph, TaskInstance, VisualEntity)
from verisight.domains import registry
from verisight.domains.base import RenderContext, Resample, Solution, Subtype, edit_distance
from verisight.realism import photometric
from verisight.render.canvas import Draft, EntityPx
from verisight.verification import pixel_auditor as pa

MAX_ATTEMPTS = 5
MAX_SAMPLE_TRIES = 40
FACTORY_VERSION = "1.0.0"


class GenerationError(RuntimeError):
    pass


@dataclass
class CompiledPair:
    pair: CounterfactualPair
    images: dict[str, np.ndarray]  # task_id -> final RGB
    rejections: list[dict] = field(default_factory=list)


def png_bytes(rgb: np.ndarray) -> bytes:
    import io

    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, format="PNG", optimize=False, compress_level=6)
    return buf.getvalue()


def _norm_poly(poly, w: int, h: int) -> list[list[int]]:
    return g.polygon_px_to_norm(poly, w, h)


def _entity(e: EntityPx, params: dict, w: int, h: int, role: Optional[str] = None) -> VisualEntity:
    pn = _norm_poly(photometric.project(e.polygon, params), w, h)
    xs, ys = [p[0] for p in pn], [p[1] for p in pn]
    val = e.value if isinstance(e.value, (str, int, float, bool)) or e.value is None else json.dumps(e.value)
    return VisualEntity(entity_id=e.entity_id, role=role or e.role, label_text=e.label_text,
                        bbox_norm=BBoxNorm(x1=min(xs), y1=min(ys), x2=max(xs), y2=max(ys)), polygon_norm=pn,
                        foreground_rgb=e.fg, background_rgb=e.bg, semantic_value=val, kind=e.kind)


def _sample(st: Subtype, rng: Rng, tier: str, log: Callable[[dict], None]):
    for i in range(MAX_SAMPLE_TRIES):
        r = rng.child("sample", i)
        try:
            spec = st.build(r.child("build"), tier)
            spec2, desc = st.mutate(spec, r.child("mutate"))
            s1, s2 = st.solve(spec), st.solve(spec2)
        except Resample as ex:
            log({"stage": "sample", "try": i, "reasons": ["unsatisfiable_constraint"], "detail": str(ex)})
            continue
        ed = edit_distance(spec, spec2)
        if ed != 1 or s1.expected == s2.expected or spec["question"] != spec2["question"]:
            log({"stage": "sample", "try": i, "reasons": ["twin_contract_violation"],
                 "detail": f"edit_distance={ed} A={s1.expected!r} A'={s2.expected!r}"})
            continue
        return spec, spec2, desc, s1, s2
    raise GenerationError("no valid twin specification found")


def _tolerance(sol: Solution, draft: Draft) -> tuple[Optional[float], Optional[str]]:
    if sol.answer_type != "numeric_tolerance":
        return None, None
    if sol.tol_key:
        tol, basis = draft.tolerances[sol.tol_key]
        return round(float(tol), 6), basis
    return sol.abs_tol, "exact symbolic value (formatting slack only)"


def _task(st: Subtype, pair_id: str, role: str, seed: int, tier: str, spec: dict, sol: Solution, draft: Draft, params: dict,
          final: np.ndarray, audit: pa.AuditResult, twin: pa.AuditResult, attempt: int) -> tuple[TaskInstance, bytes]:
    w, h = draft.width, draft.height
    task_id = f"{pair_id}.{'o' if role == 'original' else 'c'}"
    ents = [_entity(e, params, w, h, "target" if e.entity_id == sol.target_entity_id else None) for e in draft.entities]
    graph = SceneGraph(
        graph_id=task_id, domain=st.domain, subtype=st.name, canvas_width=w, canvas_height=h, seed=seed, difficulty_tier=tier,
        difficulty_knobs=spec.get("knobs", {}), entities=ents, structural_edges=draft.edges,
        metadata={"spec": spec, "discriminability": draft.discrim, "factory_version": FACTORY_VERSION},
    )
    tgt = draft.entity(sol.target_entity_id)
    ev = _norm_poly(photometric.project(tgt.evidence or tgt.polygon, params), w, h)
    tol, basis = _tolerance(sol, draft)
    question = QuestionSpec(
        question_id=f"{task_id}.q", prompt_text=spec["question"]["text"], answer_type=sol.answer_type, expected_answer=sol.expected,
        acceptable_aliases=sol.aliases, numeric_value=sol.numeric_value, numeric_tolerance=tol, unit=sol.unit,
        target_entity_id=sol.target_entity_id, target_polygon_norm=ev, reasoning_hops=max(1, sol.hops), tolerance_basis=basis,
        chance_grounding=round(g.polygon_area(ev) / 1_000_000, 6), answer_space=sol.answer_space,
    )
    png = png_bytes(final)
    checks = {**audit.checks, **twin.checks}
    meas = {**audit.measurements, **twin.measurements}
    deltas = [v for v in (meas.get("min_compared_delta_px"), meas.get("twin_delta_px")) if v is not None]
    receipt = prov.seal(dict(
        passed=all(checks.values()), checks=checks, min_label_iou=meas["min_label_iou"], max_label_iou=meas["max_label_iou"],
        min_wcag_contrast=meas["min_text_contrast"], min_target_delta_px=min(deltas) if deltas else 0.0,
        canvas_contained=checks["canvas_contained"], rejection_reasons=audit.reasons + [r for r in twin.reasons if r not in audit.reasons],
        image_sha256=prov.sha256_bytes(png), graph_sha256=prov.sha256_json(graph.model_dump(mode="json")),
        pixel_sha256=prov.sha256_pixels(final), auditor_version=pa.AUDITOR_VERSION, attempt=attempt, measurements=meas,
    ))
    task = TaskInstance(task_id=task_id, pair_id=pair_id, twin_role=role, image_path=f"images/{task_id}.png", scene_graph=graph,
                        question=question, audit_receipt=AuditReceipt(**receipt), realism_applied=params)
    return task, png


def compile_pair(st: Subtype, pair_id: str, seed: int, tier: str, realism: RealismConfig, ctx: RenderContext) -> CompiledPair:
    rejections: list[dict] = []

    def log(entry: dict) -> None:
        rejections.append({"pair_id": pair_id, "subtype": st.name, "tier": tier, **entry})

    for attempt in range(MAX_ATTEMPTS):
        rng = Rng(seed, "attempt", attempt)
        cur = {"attempt": attempt}
        spec, spec2, desc, s1, s2 = _sample(st, rng, tier, lambda e: log({**cur, **e}))
        d1, d2 = st.render(spec, ctx), st.render(spec2, ctx)
        params = photometric.resolve(realism, rng.child("realism"), d1.width, d1.height)
        Hm = photometric.homography(params)
        clean_only = photometric.is_identity(params) and not any(params.get(k) for k in ("glare", "downscale", "noise_sigma", "jpeg_quality"))
        f1, f2 = (d1.image, d2.image) if clean_only else (photometric.apply(d1.image, params), photometric.apply(d2.image, params))
        a1 = pa.audit_image(d1.image, f1, d1.entities, d1.discrim, s1.target_entity_id, Hm)
        a2 = pa.audit_image(d2.image, f2, d2.entities, d2.discrim, s2.target_entity_id, Hm)
        tw = pa.audit_twins(d1.image, d2.image, d1.entities, d2.entities)
        if not (a1.passed and a2.passed and tw.passed):
            reasons = sorted(set(a1.reasons + a2.reasons + tw.reasons))
            fails = (a1.measurements.get("failures", []) + a2.measurements.get("failures", []) + tw.measurements.get("failures", []))
            log({"attempt": attempt, "stage": "audit", "reasons": reasons, "detail": "; ".join(fails[:4]), "realism": params["preset"]})
            continue
        t1, p1 = _task(st, pair_id, "original", seed, tier, spec, s1, d1, params, f1, a1, tw, attempt)
        t2, p2 = _task(st, pair_id, "counterfactual", seed, tier, spec2, s2, d2, params, f2, a2, tw, attempt)
        pair = CounterfactualPair(pair_id=pair_id, domain=st.domain, subtype=st.name, edit_description=desc, edit_distance=1,
                                  original=t1, counterfactual=t2)
        return CompiledPair(pair, {t1.task_id: f1, t2.task_id: f2}, rejections)
    err = GenerationError(f"{pair_id}: rejected by the auditor {MAX_ATTEMPTS} times")
    err.rejections = rejections
    raise err


# --------------------------------------------------------------------------- datasets
def plan(seed: int, count_per_domain: int, domains: Optional[list[str]] = None, tiers: Optional[list[str]] = None,
         subtypes: Optional[list[str]] = None) -> list[dict]:
    """Stratified, deterministic work list: subtypes round-robin, tiers rotated against them."""
    tiers = list(tiers or TIERS)
    out = []
    for d in (domains or DOMAINS):
        subs = [s for s in registry.subtypes(d) if not subtypes or s.name in subtypes]
        if not subs:
            continue
        for i in range(count_per_domain):
            st = subs[i % len(subs)]
            tier = tiers[(i // len(subs) + i % len(subs)) % len(tiers)]
            pseed = derive_seed(seed, d, st.name, tier, i) % (2 ** 53)
            out.append({"pair_id": f"s{seed}-{d}-{i:03d}-{st.name}-{tier}", "domain": d, "subtype": st.name, "tier": tier,
                        "index": i, "seed": pseed})
    return out


def generate_dataset(out_dir: str | Path, seed: int, count_per_domain: int, realism: RealismConfig,
                     domains: Optional[list[str]] = None, tiers: Optional[list[str]] = None, subtypes: Optional[list[str]] = None,
                     progress: Optional[Callable[[str], None]] = None) -> dict:
    work = plan(seed, count_per_domain, domains, tiers, subtypes)
    return generate_work(out_dir, work, realism, {"seed": seed, "count_per_domain": count_per_domain}, progress)


def generate_work(out_dir: str | Path, work: list[dict], realism: RealismConfig, meta: dict,
                  progress: Optional[Callable[[str], None]] = None) -> dict:
    """Compile an explicit work list. Items: pair_id, domain, subtype, tier, seed and optionally
    `realism_cfg` (per-item RealismConfig) and `extra` (dict copied into the manifest entry, e.g. a sweep level)."""
    out = Path(out_dir)
    (out / "images").mkdir(parents=True, exist_ok=True)
    (out / "pairs").mkdir(parents=True, exist_ok=True)
    entries, failed, all_rej = [], [], []
    with RenderContext() as ctx:
        for item in work:
            st = registry.get(item["domain"], item["subtype"])
            try:
                cp = compile_pair(st, item["pair_id"], item["seed"], item["tier"], item.get("realism_cfg") or realism, ctx)
            except GenerationError as ex:
                failed.append({"pair_id": item["pair_id"], "error": str(ex), **item.get("extra", {})})
                all_rej += getattr(ex, "rejections", [])
                if progress:
                    progress(f"FAILED  {item['pair_id']}: {ex}")
                continue
            all_rej += cp.rejections
            for t in (cp.pair.original, cp.pair.counterfactual):
                (out / t.image_path).write_bytes(png_bytes(cp.images[t.task_id]))
            body = prov.canonical_json(cp.pair.model_dump(mode="json"))
            (out / "pairs" / f"{cp.pair.pair_id}.json").write_text(body, encoding="utf-8", newline="\n")
            entries.append({
                "pair_id": cp.pair.pair_id, "domain": cp.pair.domain, "subtype": cp.pair.subtype, "tier": item["tier"],
                "file": f"pairs/{cp.pair.pair_id}.json", "pair_sha256": prov.sha256_bytes(body.encode("utf-8")),
                "realism": cp.pair.original.realism_applied["preset"], "edit": cp.pair.edit_description,
                "tasks": [{"task_id": t.task_id, "image": t.image_path, "image_sha256": t.audit_receipt.image_sha256,
                           "graph_sha256": t.audit_receipt.graph_sha256, "receipt_sha256": t.audit_receipt.receipt_sha256,
                           "answer": t.question.expected_answer} for t in (cp.pair.original, cp.pair.counterfactual)],
                **item.get("extra", {}),
            })
            if progress:
                n_rej = sum(1 for r in cp.rejections if r.get("stage") == "audit")
                progress(f"ok      {cp.pair.pair_id}  A={cp.pair.original.question.expected_answer!r} -> "
                         f"A'={cp.pair.counterfactual.question.expected_answer!r}  audit_rejections={n_rej}")
    reason_counts: dict[str, int] = {}
    for r in all_rej:
        for reason in r["reasons"]:
            reason_counts[reason] = reason_counts.get(reason, 0) + 1
    manifest = {
        "factory_version": FACTORY_VERSION, "auditor_version": pa.AUDITOR_VERSION, **meta,
        "realism": realism.model_dump(mode="json"), "n_pairs": len(entries), "n_tasks": 2 * len(entries), "pairs": entries,
        "failed": failed, "rejection_counts": dict(sorted(reason_counts.items())),
        "audit_rejections": sum(1 for r in all_rej if r.get("stage") == "audit"),
        "merkle_root": prov.merkle_root([e["pair_sha256"] for e in entries]),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8", newline="\n")
    with open(out / "rejections.jsonl", "w", encoding="utf-8", newline="\n") as f:
        for r in all_rej:
            f.write(prov.canonical_json(r) + "\n")
    return manifest


def load_manifest(data_dir: str | Path) -> dict:
    return json.loads((Path(data_dir) / "manifest.json").read_text(encoding="utf-8"))


def load_pairs(data_dir: str | Path) -> list[CounterfactualPair]:
    d = Path(data_dir)
    return [CounterfactualPair.model_validate_json((d / e["file"]).read_text(encoding="utf-8")) for e in load_manifest(d)["pairs"]]


def verify_dataset(data_dir: str | Path) -> dict:
    """Independent re-verification from the files alone: hashes, seals, Merkle root, and - crucially -
    every ground-truth answer re-derived from the stored symbolic spec by the solver."""
    d = Path(data_dir)
    man = load_manifest(d)
    problems: list[str] = []
    n_tasks = 0
    hashes = []
    for e in man["pairs"]:
        raw = (d / e["file"]).read_bytes()
        hashes.append(prov.sha256_bytes(raw))
        if hashes[-1] != e["pair_sha256"]:
            problems.append(f"{e['pair_id']}: pair file hash mismatch")
        pair = CounterfactualPair.model_validate_json(raw)
        st = registry.get(pair.domain, pair.subtype)
        specs = []
        for t in (pair.original, pair.counterfactual):
            n_tasks += 1
            r = t.audit_receipt
            if not r.passed:
                problems.append(f"{t.task_id}: receipt not passed")
            if not prov.verify_seal(r.model_dump(mode="json")):
                problems.append(f"{t.task_id}: receipt seal broken")
            img = d / t.image_path
            if not img.exists() or prov.sha256_file(img) != r.image_sha256:
                problems.append(f"{t.task_id}: image hash mismatch")
            elif prov.sha256_pixels(np.asarray(Image.open(img).convert("RGB"))) != r.pixel_sha256:
                problems.append(f"{t.task_id}: pixel hash mismatch")
            if prov.sha256_json(t.scene_graph.model_dump(mode="json")) != r.graph_sha256:
                problems.append(f"{t.task_id}: scene graph hash mismatch")
            spec = t.scene_graph.metadata["spec"]
            specs.append(spec)
            sol = st.solve(spec)
            if sol.expected != t.question.expected_answer or sol.target_entity_id != t.question.target_entity_id:
                problems.append(f"{t.task_id}: stored answer {t.question.expected_answer!r} != re-derived {sol.expected!r}")
            tgt = [x for x in t.scene_graph.entities if x.role == "target"]
            if len(tgt) != 1 or tgt[0].entity_id != t.question.target_entity_id:
                problems.append(f"{t.task_id}: target entity inconsistent")
        if edit_distance(specs[0], specs[1]) != 1:
            problems.append(f"{pair.pair_id}: edit distance {edit_distance(specs[0], specs[1])} != 1")
        if pair.original.question.expected_answer == pair.counterfactual.question.expected_answer:
            problems.append(f"{pair.pair_id}: twins share an answer")
        if pair.original.question.prompt_text != pair.counterfactual.question.prompt_text:
            problems.append(f"{pair.pair_id}: twin prompts differ")
    if prov.merkle_root(hashes) != man["merkle_root"]:
        problems.append("manifest Merkle root mismatch")
    return {"ok": not problems, "n_pairs": len(man["pairs"]), "n_tasks": n_tasks, "problems": problems, "merkle_root": man["merkle_root"]}
