"""Tool-assisted remediation: 2-turn crop-on-zoom.

Turn 1  the model answers on the full image and points at its evidence.
Turn 2  we crop a window centred on *the model's own point* (no ground truth leaks into the
        crop choice), magnify it back to the canvas size and ask the same question again.

delta_zoom = JGA(turn 2) - JGA(turn 1) on the same tasks measures how much of the failure is a
resolution/attention problem that a zoom tool fixes, versus a reasoning problem it does not.

An "oracle" variant crops around the ground-truth target instead. It is an upper bound only
(it leaks where to look) and is always reported under that name.

Geometry: a crop is an axis-aligned window, so ground truth is re-expressed in crop space with
the same affine map that produced the pixels; the verifier then runs unchanged.
"""
from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Optional

import numpy as np
from PIL import Image

from verisight.core import geometry as g
from verisight.core.provenance import sha256_bytes
from verisight.core.schema import TaskInstance
from verisight.verification import reward_core as rc
from verisight.verification.answer_verifier import ground_truth, rate

ZOOM_NOTE = (" Note: this image is a magnified crop of the region you pointed at in the full image; "
             "give evidence_point in the coordinates of this cropped image.")
CROP_FRACTION = 0.45


@dataclass
class Crop:
    x0: float  # window in normalized full-image coordinates
    y0: float
    w: float
    h: float

    def to_crop(self, x: float, y: float) -> tuple[float, float]:
        return (x - self.x0) / self.w * 1000.0, (y - self.y0) / self.h * 1000.0

    def to_full(self, x: float, y: float) -> tuple[float, float]:
        return self.x0 + x * self.w / 1000.0, self.y0 + y * self.h / 1000.0


def crop_window(cx: float, cy: float, fraction: float = CROP_FRACTION) -> Crop:
    """Window of `fraction` of each side, centred on (cx, cy) in norm space, slid to stay inside the image."""
    side = 1000.0 * fraction
    x0 = min(max(cx - side / 2, 0.0), 1000.0 - side)
    y0 = min(max(cy - side / 2, 0.0), 1000.0 - side)
    return Crop(round(x0, 3), round(y0, 3), side, side)


def render_crop(image_rgb: np.ndarray, crop: Crop) -> bytes:
    h, w = image_rgb.shape[:2]
    box = (int(round(crop.x0 * w / 1000)), int(round(crop.y0 * h / 1000)),
           int(round((crop.x0 + crop.w) * w / 1000)), int(round((crop.y0 + crop.h) * h / 1000)))
    out = Image.fromarray(image_rgb).crop(box).resize((w, h), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=False, compress_level=6)
    return buf.getvalue()


def crop_ground_truth(task: TaskInstance, crop: Crop) -> dict:
    """Ground truth re-expressed in crop coordinates. The polygon is NOT clipped: if the model's crop missed the
    target, every in-range point is outside it and grounding fails, as it should."""
    gt = ground_truth(task.question)
    gt["target_polygon_norm"] = [list(crop.to_crop(x, y)) for x, y in task.question.target_polygon_norm]
    return gt


def target_visible_fraction(task: TaskInstance, crop: Crop) -> float:
    poly = task.question.target_polygon_norm
    window = g.rect_polygon(crop.x0, crop.y0, crop.w, crop.h)
    inter = g.convex_clip(poly, window)
    area = g.polygon_area(poly)
    return round(g.polygon_area(inter) / area, 4) if area > 0 and len(inter) >= 3 else 0.0


def plan_zoom(task: TaskInstance, turn1_raw: Optional[str], oracle: bool = False) -> Optional[Crop]:
    """Where to zoom. Model mode: its own (in-range) evidence point, else None (no usable pointer -> no zoom).
    Oracle mode: centroid of the ground-truth target."""
    if oracle:
        cx, cy = g.centroid(task.question.target_polygon_norm)
        return crop_window(cx, cy)
    obj = rc.extract_json(turn1_raw or "")
    pt = rc.parse_point(obj.get("evidence_point")) if obj else None
    if pt is None or not (0 <= pt[0] <= 1000 and 0 <= pt[1] <= 1000):
        return None
    return crop_window(pt[0], pt[1])


def zoom_prompt(task: TaskInstance) -> str:
    return task.question.prompt_text + ZOOM_NOTE


def crop_sha(png: bytes) -> str:
    return sha256_bytes(png)


def summarize_zoom(rows: list[dict]) -> dict:
    """rows: {turn1_jga, turn1_aa, zoom_jga, zoom_aa, zoomed(bool), target_visible}. Tasks with no usable pointer keep
    their turn-1 outcome in turn 2 (the tool could not be invoked), so both rates share one denominator."""
    n = len(rows)
    t1 = sum(r["turn1_jga"] for r in rows)
    t2 = sum(r["zoom_jga"] if r["zoomed"] else r["turn1_jga"] for r in rows)
    a1 = sum(r["turn1_aa"] for r in rows)
    a2 = sum(r["zoom_aa"] if r["zoomed"] else r["turn1_aa"] for r in rows)
    fixed = sum(1 for r in rows if r["zoomed"] and not r["turn1_jga"] and r["zoom_jga"])
    broken = sum(1 for r in rows if r["zoomed"] and r["turn1_jga"] and not r["zoom_jga"])
    return {"n": n, "zoomed": sum(r["zoomed"] for r in rows), "turn1_JGA": rate(t1, n), "turn2_JGA": rate(t2, n),
            "turn1_AA": rate(a1, n), "turn2_AA": rate(a2, n),
            "delta_zoom_JGA": round((t2 - t1) / n, 4) if n else None, "delta_zoom_AA": round((a2 - a1) / n, 4) if n else None,
            "recovered": fixed, "regressed": broken,
            "target_in_crop": rate(sum(1 for r in rows if r["zoomed"] and r["target_visible"] >= 0.5), max(1, sum(r["zoomed"] for r in rows)))}


def run_remediation(data_dir, pairs, model_id: str, cache_path, limit: int = 0, oracle: bool = False, only_failed: bool = True,
                    transport=None) -> dict:
    """Turn 1 (cached or live) -> crop -> turn 2, all through the ledgered client. Returns the summary plus per-task rows."""
    import asyncio
    from pathlib import Path

    from verisight.eval import cache as C
    from verisight.eval import providers as P
    from verisight.eval.runner import Job, VlmClient, run_jobs, task_job

    data_dir = Path(data_dir)
    tasks = [t for p in pairs for t in (p.original, p.counterfactual)]
    if limit:
        tasks = tasks[:limit]
    ledger = C.ResponseCache(cache_path)
    mode = "oracle" if oracle else "model"

    async def go():
        client = VlmClient(ledger, transport=transport)
        try:
            first = await run_jobs(client, [task_job(t, model_id, data_dir) for t in tasks])
            plan, rows = [], []
            for t, rec in zip(tasks, first):
                if rec.status != C.OK:
                    continue  # no real turn-1 answer -> the task is not part of the study
                v1 = rc.grade(rec.raw_text, ground_truth(t.question))
                if only_failed and v1["jga"]:
                    continue
                crop = plan_zoom(t, rec.raw_text, oracle)
                row = {"task_id": t.task_id, "subtype": t.scene_graph.subtype, "turn1_jga": v1["jga"], "turn1_aa": v1["aa"],
                       "zoomed": crop is not None, "zoom_jga": False, "zoom_aa": False, "target_visible": 0.0, "crop": None}
                rows.append(row)
                if crop is None:
                    continue
                png = render_crop(np.asarray(Image.open(data_dir / t.image_path).convert("RGB")), crop)
                row["crop"] = [crop.x0, crop.y0, crop.w, crop.h]
                row["target_visible"] = target_visible_fraction(t, crop)
                plan.append((row, t, crop, Job(model_id, zoom_prompt(t), crop_sha(png), lambda b=png: b, t.task_id, f"zoom:{mode}")))
            second = await run_jobs(client, [item[3] for item in plan])
            for (row, t, crop, _job), rec in zip(plan, second):
                if rec.status != C.OK:
                    row["zoomed"] = False  # the tool call did not complete: keep turn-1 outcome, never impute
                    continue
                v2 = rc.grade(rec.raw_text, crop_ground_truth(t, crop))
                row["zoom_jga"], row["zoom_aa"] = v2["jga"], v2["aa"]
        finally:
            await client.aclose()
        return rows, client.stats

    try:
        rows, stats = asyncio.run(go())
    finally:
        ledger.close()
    out = summarize_zoom(rows)
    out.update(model=model_id, mode=mode, only_failed=only_failed, prompt_version=P.PROMPT_VERSION, rows=rows, calls=stats.as_dict())
    return out
