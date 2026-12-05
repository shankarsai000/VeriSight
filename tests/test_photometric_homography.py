import cv2
import numpy as np
import pytest

from verisight.core import geometry as g
from verisight.core.rng import Rng
from verisight.core.schema import RealismConfig
from verisight.domains import registry
from verisight.factory import compile_pair
from verisight.realism import photometric as ph
from verisight.render.canvas import Scene
from verisight.verification import pixel_auditor as pa

W, H = 1280, 800


def page_with_bar(x=500, y=250, w=90, h=300, colour="#dc2626"):
    sc = Scene(W, H)
    poly = sc.cv.rect(x, y, w, h, fill=colour)
    sc.add("bar", "target", "mark", poly, fg=colour)
    return sc.finish(), poly


def pixel_mask_of_red(img):
    r, gg, b = img[..., 0].astype(int), img[..., 1].astype(int), img[..., 2].astype(int)
    return (r - np.maximum(gg, b)) > 60


def poly_mask(poly):
    m = np.zeros((H, W), np.uint8)
    cv2.fillPoly(m, [np.rint(np.asarray(poly)).astype(np.int32)], 1)
    return m.astype(bool)


def test_clean_preset_is_identity():
    p = ph.resolve(RealismConfig(), Rng(1), W, H)
    assert ph.is_identity(p) and p["preset"] == "clean"
    d, poly = page_with_bar()
    assert np.array_equal(ph.apply(d.image, p), d.image)
    assert np.allclose(ph.project(poly, p), poly)


def test_resolve_is_deterministic_and_json_safe():
    cfg = RealismConfig(preset="enterprise_mix")
    a, b = ph.resolve(cfg, Rng(5, "r"), W, H), ph.resolve(cfg, Rng(5, "r"), W, H)
    assert a == b
    import json

    assert json.loads(json.dumps(a)) == a
    presets = {ph.resolve(cfg, Rng(s, "r"), W, H)["preset"] for s in range(40)}
    assert presets == {"clean", "phone_capture", "scan_print", "glare_jpeg"}


@pytest.mark.parametrize("tx,ty", [(18, 18), (-18, 12), (15, -20)])
def test_tc12_projected_polygon_hugs_warped_pixels(tx, ty):
    """The polygon pushed through H must coincide with where warpPerspective put the pixels."""
    d, poly = page_with_bar()
    p = ph.resolve(RealismConfig(tilt_x_deg=tx, tilt_y_deg=ty), Rng(1), W, H)
    assert not ph.is_identity(p)
    img = ph.apply(d.image, p)
    proj = ph.project(poly, p)
    px, gm = pixel_mask_of_red(img), poly_mask(proj)
    iou = (px & gm).sum() / (px | gm).sum()
    assert iou > 0.97, iou
    for (x, y) in proj:  # every warped corner sits on the edge of the red pixel blob (within 2px)
        ys, xs = np.nonzero(px)
        assert np.min(np.hypot(xs - x, ys - y)) < 2.0


def test_tc13_skew_glare_keeps_target_centre_inside_polygon():
    d, poly = page_with_bar(900, 500, 38, 20, "#2563eb")  # toggle-pill sized target
    p = ph.resolve(RealismConfig(skew_deg=4.5, glare=0.5), Rng(3), W, H)
    proj = ph.project(poly, p)
    (cx, cy), = ph.project([[919, 510]], p)
    assert g.point_in_polygon(cx, cy, proj)
    xn, yn = g.px_to_norm(cx, cy, W, H)
    assert g.point_in_polygon(xn, yn, g.polygon_px_to_norm(proj, W, H))
    img = ph.apply(d.image, p)
    assert img.shape == d.image.shape and not np.array_equal(img, d.image)


def test_tc14_jpeg_and_downscale_keep_mark_contrast():
    sc = Scene(W, H, "#f3f4f6")
    a, b = [640, 450], [640 + 230 * 0.6, 450 - 230 * 0.8]
    needle = g.thick_segment_polygon(a, b, 7)
    sc.cv.polygon(needle, fill="#1d4ed8")
    sc.add("needle", "target", "mark", needle, fg="#1d4ed8")
    d = sc.finish()
    p = ph.resolve(RealismConfig(jpeg_quality=25, downscale=0.65), Rng(2), W, H)
    img = ph.apply(d.image, p)
    assert not np.array_equal(img, d.image)
    assert pa.measure_mark_contrast(img, ph.project(needle, p)) >= 3.0
    res = pa.audit_image(d.image, img, d.entities, [], "needle", ph.homography(p))
    assert res.passed, res.reasons


def test_tc15_edge_targets_stay_in_normalized_range():
    p = ph.resolve(RealismConfig(tilt_x_deg=20, tilt_y_deg=-20, skew_deg=4), Rng(1), W, H)
    for corner in ([0, 0], [W - 40, 0], [0, H - 30], [W - 40, H - 30]):
        poly = g.rect_polygon(corner[0], corner[1], 40, 30)
        proj = ph.project(poly, p)
        x1, y1, x2, y2 = g.bbox_of(proj)
        assert x1 >= 0 and y1 >= 0 and x2 <= W and y2 <= H  # fit_h_to_canvas keeps the whole page visible
        for xn, yn in g.polygon_px_to_norm(proj, W, H):
            assert 0 <= xn <= 1000 and 0 <= yn <= 1000


def test_tc16_tilted_polygon_is_not_its_bounding_box():
    p = ph.resolve(RealismConfig(tilt_x_deg=22, tilt_y_deg=22, skew_deg=4.5), Rng(1), W, H)
    proj = ph.project(g.rect_polygon(200, 150, 500, 300), p)
    x1, y1, x2, y2 = g.bbox_of(proj)
    hits = [(x, y) for x, y in ((x1 + 1, y1 + 1), (x2 - 1, y1 + 1), (x1 + 1, y2 - 1), (x2 - 1, y2 - 1))
            if not g.point_in_polygon(x, y, proj)]
    assert hits, "at least one AABB corner must fall outside the exact warped quad"


def test_twins_share_one_homography_and_receipts_record_it():
    st = registry.get("charts", "broken_truncated_axis")
    cp = compile_pair(st, "p", 77, "medium", RealismConfig(preset="phone_capture"), None)
    o, c = cp.pair.original, cp.pair.counterfactual
    assert o.realism_applied == c.realism_applied and not ph.is_identity(o.realism_applied)
    assert o.realism_applied["preset"] == "phone_capture"
    for t in (o, c):
        tgt = next(e for e in t.scene_graph.entities if e.role == "target")
        cx, cy = g.centroid(tgt.polygon_norm)
        assert g.point_in_polygon(cx, cy, t.question.target_polygon_norm)
        # the stored polygon must cover the bar's real pixels in the final image
        img = cp.images[t.task_id]
        poly_px = g.polygon_norm_to_px(t.question.target_polygon_norm, W, H)
        m = poly_mask(poly_px)
        inside = img[m]
        fg = np.array(tgt.foreground_rgb)
        assert np.mean(np.abs(inside.astype(int) - fg).sum(axis=1) < 150) > 0.8


@pytest.mark.parametrize("preset", ["phone_capture", "scan_print", "glare_jpeg"])
def test_every_preset_yields_audited_pairs(preset):
    for st in (registry.get("spatial_gauges", "multi_needle_gauge"), registry.get("topologies", "crossed_bus_routing")):
        cp = compile_pair(st, "p", 5, "hard", RealismConfig(preset=preset), None)
        for t in (cp.pair.original, cp.pair.counterfactual):
            assert t.audit_receipt.passed and t.audit_receipt.checks["post_realism_legibility"]
            assert t.audit_receipt.measurements["min_post_realism_contrast"] >= pa.POST_TEXT_CR
            assert t.audit_receipt.measurements["post_realism_target_mark_contrast"] >= pa.POST_MARK_CR
