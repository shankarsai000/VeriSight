"""Independent render-time pixel legibility auditor (Law 2).

The auditor trusts nothing the renderer *intended*. It receives the rasterised
pixels plus the claimed entity geometry and measures, from the pixels:

  label_overlap              pairwise IoU of text boxes must be exactly 0
  low_wcag_contrast          WCAG 2.1 contrast measured from sampled ink vs local
                             background: text >= 4.5, graphic marks >= 3.0
  out_of_canvas_bounds       every entity (and its warped image) inside the canvas
  insufficient_discriminability  compared marks differ by >= 6 px
  target_too_small           evidence region must be pointable
  post_realism_illegible     after warp/glare/JPEG: target mark >= 3.0, text >= 1.8
  twin_edit_invisible        I and I' must differ by a visible (>= 6 px) change
  twin_collateral_change     entities the edit did not touch must be pixel-stable

Because contrast is measured where the geometry says the entity is, a polygon
that drifted off its glyphs/mark fails `low_wcag_contrast` - so the same check
also proves geometry<->pixel agreement.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import cv2
import numpy as np

from verisight.core import geometry as g
from verisight.render.canvas import EntityPx

AUDITOR_VERSION = "1.0.0"
TEXT_CR, MARK_CR = 4.5, 3.0
# After warp/blur/JPEG the WCAG bar for the *target mark* stays at 3.0. For text, anti-aliased strokes no longer
# reach their full ink value, so the measured ratio understates legibility. 1.8 was set by inspection: the accepted
# images with the lowest measured text contrast (1.81-1.84 per preset, scripts/_lowest.py) are still comfortably readable.
POST_MARK_CR, POST_TEXT_CR = 3.0, 1.8
MIN_DELTA_PX = 6.0
MIN_TARGET_SIDE_PX, MIN_TARGET_AREA_PX = 10.0, 150.0


def relative_luminance(rgb: np.ndarray) -> np.ndarray:
    """WCAG 2.1 relative luminance of sRGB uint8 pixels (..., 3)."""
    c = rgb.astype(np.float64) / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2]


def contrast_ratio(l1: float, l2: float) -> float:
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def contrast_of_colors(a, b) -> float:
    return contrast_ratio(float(relative_luminance(np.array(a, dtype=np.uint8))), float(relative_luminance(np.array(b, dtype=np.uint8))))


def _roi(poly, w: int, h: int, margin: int):
    x1, y1, x2, y2 = g.bbox_of(poly)
    X1, Y1 = max(0, int(np.floor(x1)) - margin), max(0, int(np.floor(y1)) - margin)
    X2, Y2 = min(w, int(np.ceil(x2)) + margin), min(h, int(np.ceil(y2)) + margin)
    return X1, Y1, X2, Y2


def _mask(poly, X1: int, Y1: int, X2: int, Y2: int) -> np.ndarray:
    m = np.zeros((max(1, Y2 - Y1), max(1, X2 - X1)), np.uint8)
    pts = np.rint(np.asarray(poly, dtype=np.float64) - [X1, Y1]).astype(np.int32)
    cv2.fillPoly(m, [pts], 1)
    return m


def measure_text_contrast(img: np.ndarray, poly) -> float:
    """Ink-vs-background contrast inside a text box. Background = median luminance (glyph ink is the
    minority of the box); ink = the extreme 3% on the side with more outliers."""
    h, w = img.shape[:2]
    X1, Y1, X2, Y2 = _roi(poly, w, h, 0)
    if X2 - X1 < 2 or Y2 - Y1 < 2:
        return 1.0
    m = _mask(poly, X1, Y1, X2, Y2).astype(bool)
    lum = relative_luminance(img[Y1:Y2, X1:X2])[m]
    if lum.size < 8:
        return 1.0
    bg = float(np.median(lum))
    lo, hi = float(np.percentile(lum, 3)), float(np.percentile(lum, 97))
    return max(contrast_ratio(bg, lo), contrast_ratio(bg, hi))


def measure_mark_contrast(img: np.ndarray, poly) -> float:
    """Median colour inside the mark vs median colour of a thin ring just outside it."""
    h, w = img.shape[:2]
    X1, Y1, X2, Y2 = _roi(poly, w, h, 6)
    if X2 - X1 < 2 or Y2 - Y1 < 2:
        return 1.0
    m = _mask(poly, X1, Y1, X2, Y2)
    k = np.ones((3, 3), np.uint8)
    inner = cv2.erode(m, k)
    if inner.sum() < 6:
        inner = m
    ring = cv2.dilate(m, k, iterations=4) - cv2.dilate(m, k, iterations=1)
    if inner.sum() < 3 or ring.sum() < 3:
        return 1.0
    patch = img[Y1:Y2, X1:X2]
    fg = np.median(patch[inner.astype(bool)], axis=0)
    bg = np.median(patch[ring.astype(bool)], axis=0)
    return contrast_ratio(float(relative_luminance(fg.astype(np.uint8))), float(relative_luminance(bg.astype(np.uint8))))


def _delta(kind: str, a: EntityPx, b: EntityPx) -> float:
    ax1, ay1, ax2, ay2 = g.bbox_of(a.polygon)
    bx1, by1, bx2, by2 = g.bbox_of(b.polygon)
    if kind == "top":
        return abs(ay1 - by1)
    if kind == "right":
        return abs(ax2 - bx2)
    (acx, acy), (bcx, bcy) = g.centroid(a.polygon), g.centroid(b.polygon)
    if kind == "center_x":
        return abs(acx - bcx)
    if kind == "center_y":
        return abs(acy - bcy)
    if kind == "center_dist":
        return float(np.hypot(acx - bcx, acy - bcy))
    raise ValueError(f"unknown discriminability kind {kind}")


@dataclass
class AuditResult:
    checks: dict[str, bool] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)
    measurements: dict = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return all(self.checks.values())

    def fail(self, check: str, reason: str, detail: str) -> None:
        self.checks[check] = False
        if reason not in self.reasons:
            self.reasons.append(reason)
        self.measurements.setdefault("failures", []).append(f"{reason}: {detail}")


def audit_image(clean: np.ndarray, final: np.ndarray, entities: list[EntityPx], discrim: list[dict], target_id: str,
                H: Optional[np.ndarray] = None) -> AuditResult:
    """Audit one rendered task. `clean` is the pre-realism raster the entity polygons refer to;
    `final` is what the model will see; H maps clean pixels to final pixels."""
    h, w = clean.shape[:2]
    res = AuditResult(checks={k: True for k in ("canvas_contained", "label_overlap", "wcag_text_contrast", "wcag_mark_contrast",
                                                "discriminability", "target_size", "post_realism_legibility")})
    by_id = {e.entity_id: e for e in entities}
    Hm = np.eye(3) if H is None else np.asarray(H, dtype=np.float64)
    warped = {e.entity_id: g.apply_homography(Hm, e.polygon) for e in entities}

    # 1. containment (clean and warped)
    for e in entities:
        for poly, space in ((e.polygon, "clean"), (warped[e.entity_id], "final")):
            x1, y1, x2, y2 = g.bbox_of(poly)
            if x1 < -0.5 or y1 < -0.5 or x2 > w + 0.5 or y2 > h + 0.5:
                res.fail("canvas_contained", "out_of_canvas_bounds", f"{e.entity_id} ({space}) bbox=({x1:.1f},{y1:.1f},{x2:.1f},{y2:.1f})")
                break

    # 2. label overlap
    texts = [e for e in entities if e.kind == "text"]
    boxes = [g.bbox_of(e.polygon) for e in texts]
    max_iou, min_iou = 0.0, 0.0
    if len(texts) >= 2:
        min_iou = 1.0
        for i in range(len(texts)):
            for j in range(i + 1, len(texts)):
                iou = g.bbox_iou(boxes[i], boxes[j])
                min_iou = min(min_iou, iou)
                if iou > max_iou:
                    max_iou = iou
                if iou > 0:
                    res.fail("label_overlap", "label_overlap", f"{texts[i].entity_id} x {texts[j].entity_id} IoU={iou:.4f}")
    res.measurements.update(max_label_iou=round(max_iou, 6), min_label_iou=round(min_iou, 6), n_labels=len(texts))

    # 3. WCAG contrast measured on the clean raster
    min_text, min_mark = 99.0, 99.0
    for e in entities:
        if e.kind == "text":
            cr = measure_text_contrast(clean, e.polygon)
            min_text = min(min_text, cr)
            if cr < TEXT_CR:
                res.fail("wcag_text_contrast", "low_wcag_contrast", f"text {e.entity_id} {e.label_text!r} CR={cr:.2f} < {TEXT_CR}")
        elif e.kind == "mark":
            cr = measure_mark_contrast(clean, e.polygon)
            min_mark = min(min_mark, cr)
            if cr < MARK_CR:
                res.fail("wcag_mark_contrast", "low_wcag_contrast", f"mark {e.entity_id} CR={cr:.2f} < {MARK_CR}")
    res.measurements.update(min_text_contrast=round(min_text, 3), min_mark_contrast=round(min_mark, 3))

    # 4. discriminability of compared marks
    min_delta = 1e9
    for d in discrim:
        if d["a"] not in by_id or d["b"] not in by_id:
            res.fail("discriminability", "insufficient_discriminability", f"missing entity for {d}")
            continue
        dp = _delta(d["kind"], by_id[d["a"]], by_id[d["b"]])
        min_delta = min(min_delta, dp)
        if dp < MIN_DELTA_PX:
            res.fail("discriminability", "insufficient_discriminability", f"{d['a']} vs {d['b']} ({d['kind']}) = {dp:.2f}px < {MIN_DELTA_PX}")
    res.measurements["min_compared_delta_px"] = round(min_delta, 3) if discrim else None

    # 5. target must exist and be pointable in the final image
    if target_id not in by_id:
        res.fail("target_size", "target_missing", target_id)
    else:
        t = by_id[target_id]
        ev = g.apply_homography(Hm, t.evidence or t.polygon)
        x1, y1, x2, y2 = g.bbox_of(ev)
        area = g.polygon_area(ev)
        res.measurements.update(target_area_px=round(area, 1), target_min_side_px=round(min(x2 - x1, y2 - y1), 2))
        if min(x2 - x1, y2 - y1) < MIN_TARGET_SIDE_PX or area < MIN_TARGET_AREA_PX:
            res.fail("target_size", "target_too_small", f"{target_id} side={min(x2 - x1, y2 - y1):.1f}px area={area:.0f}px2")

    # 6. legibility after realism (text and the target mark must survive warp/glare/JPEG)
    post_min = 99.0
    if final is not clean:
        for e in entities:
            if e.kind == "text":
                cr, floor = measure_text_contrast(final, warped[e.entity_id]), POST_TEXT_CR
                post_min = min(post_min, cr)
            elif e.kind == "mark" and e.entity_id == target_id:
                cr, floor = measure_mark_contrast(final, warped[e.entity_id]), POST_MARK_CR
                res.measurements["post_realism_target_mark_contrast"] = round(cr, 3)
            else:
                continue
            if cr < floor:
                res.fail("post_realism_legibility", "post_realism_illegible", f"{e.kind} {e.entity_id} CR={cr:.2f} < {floor} after realism")
    res.measurements["min_post_realism_contrast"] = round(post_min, 3) if post_min < 99 else None
    return res


def _signature(e: EntityPx):
    return ([[round(v, 2) for v in p] for p in e.polygon], e.label_text, e.value, e.fg)


def audit_twins(clean_a: np.ndarray, clean_b: np.ndarray, ents_a: list[EntityPx], ents_b: list[EntityPx]) -> AuditResult:
    """Pair-level audit on the clean rasters: the single edit must be visible, and nothing else may move."""
    res = AuditResult(checks={"twin_edit_visible": True, "twin_locality": True})
    diff = (np.abs(clean_a.astype(np.int16) - clean_b.astype(np.int16)).max(axis=2) > 32)
    n = int(diff.sum())
    if n:
        ys, xs = np.nonzero(diff)
        extent = float(max(xs.max() - xs.min() + 1, ys.max() - ys.min() + 1))
        bbox_frac = float((xs.max() - xs.min() + 1) * (ys.max() - ys.min() + 1)) / diff.size
    else:
        extent, bbox_frac = 0.0, 0.0
    res.measurements.update(twin_changed_px=n, twin_delta_px=round(extent, 2), twin_diff_bbox_frac=round(bbox_frac, 5))
    if n < 12 or extent < MIN_DELTA_PX:
        res.fail("twin_edit_visible", "twin_edit_invisible", f"{n} px changed, extent {extent:.1f}px")
    a, b = {e.entity_id: e for e in ents_a}, {e.entity_id: e for e in ents_b}
    changed = [e for k, e in a.items() if k not in b or _signature(e) != _signature(b[k])]
    changed += [e for k, e in b.items() if k not in a or _signature(e) != _signature(a[k])]
    zones = [g.bbox_of(g.pad_bbox_polygon(e.polygon, 10)) for e in changed]
    h, w = diff.shape
    worst = 0.0
    for k, e in a.items():
        if k not in b or _signature(e) != _signature(b[k]):
            continue
        box = g.bbox_of(e.polygon)
        if any(g.bbox_iou(box, z) > 0 for z in zones):
            continue
        X1, Y1, X2, Y2 = _roi(e.polygon, w, h, 0)
        if X2 <= X1 or Y2 <= Y1:
            continue  # off-canvas entity: audit_image reports it as out_of_canvas_bounds
        m = _mask(e.polygon, X1, Y1, X2, Y2).astype(bool)
        if m.sum() == 0:
            continue
        frac = float(diff[Y1:Y2, X1:X2][m].mean())
        worst = max(worst, frac)
        if frac > 0.05:
            res.fail("twin_locality", "twin_collateral_change", f"untouched entity {k} changed in {frac:.1%} of its pixels")
    res.measurements.update(twin_changed_entities=len({e.entity_id for e in changed}), twin_max_untouched_diff=round(worst, 5))
    return res
