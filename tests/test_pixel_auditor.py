import numpy as np
import pytest

from verisight.core import geometry as g
from verisight.core.schema import RealismConfig
from verisight.domains import registry
from verisight.factory import compile_pair
from verisight.render.canvas import Scene
from verisight.verification import pixel_auditor as pa


def good_scene():
    sc = Scene(400, 300)
    sc.label("t1", 20, 20, "Revenue", size=16, color="#111827")
    sc.label("t2", 20, 60, "Margin", size=16, color="#111827")
    a = sc.cv.rect(60, 120, 50, 150, fill="#2563eb")
    b = sc.cv.rect(160, 180, 50, 90, fill="#2563eb")
    sc.add("bar.a", "distractor", "mark", a, fg="#2563eb")
    sc.add("bar.b", "distractor", "mark", b, fg="#2563eb")
    sc.need_delta("top", "bar.a", "bar.b")
    return sc


def run(sc, target="bar.a"):
    d = sc.finish()
    return pa.audit_image(d.image, d.image, d.entities, d.discrim, target)


def test_wcag_formula_reference_values():
    assert pa.contrast_of_colors((0, 0, 0), (255, 255, 255)) == pytest.approx(21.0)
    assert pa.contrast_of_colors((255, 255, 255), (255, 255, 255)) == pytest.approx(1.0)
    assert pa.contrast_of_colors((119, 119, 119), (255, 255, 255)) == pytest.approx(4.48, abs=0.01)  # #777 just fails AA
    assert pa.contrast_of_colors((0xC0, 0xC0, 0xC0), (255, 255, 255)) < 2.0


def test_clean_scene_passes():
    res = run(good_scene())
    assert res.passed, res.reasons
    assert res.measurements["max_label_iou"] == 0 and res.measurements["min_text_contrast"] >= 4.5
    assert res.measurements["min_compared_delta_px"] == pytest.approx(60)


def test_tc06_overlapping_labels_rejected():
    sc = good_scene()
    sc.label("clash", 30, 26, "Revenue", size=16, color="#111827")
    res = run(sc)
    assert not res.passed and "label_overlap" in res.reasons
    assert res.measurements["max_label_iou"] > 0.1
    # the exact blueprint case: two boxes with IoU 0.22
    a, b = [0, 0, 100, 40], [64, 0, 164, 40]
    assert g.bbox_iou(a, b) == pytest.approx(0.2195, abs=1e-3)


def test_tc07_low_contrast_text_rejected():
    sc = good_scene()
    sc.label("faint", 200, 20, "Footnote text", size=16, color="#C0C0C0")
    res = run(sc)
    assert not res.passed and res.reasons == ["low_wcag_contrast"]
    assert res.measurements["min_text_contrast"] < 2.0


def test_low_contrast_mark_rejected():
    sc = good_scene()
    sc.add("ghost", "distractor", "mark", sc.cv.rect(260, 150, 60, 100, fill="#e5e7eb"), fg="#e5e7eb")
    res = run(sc)
    assert "low_wcag_contrast" in res.reasons and not res.checks["wcag_mark_contrast"]


def test_geometry_that_drifted_off_its_pixels_is_rejected():
    """A label box that does not sit on its glyphs has no ink in it -> contrast ~1 -> rejected."""
    sc = good_scene()
    sc.add("phantom", "label", "text", g.rect_polygon(250, 250, 80, 20), label_text="not here", fg="#111827")
    res = run(sc)
    assert "low_wcag_contrast" in res.reasons


def test_tc08_out_of_canvas_rejected():
    sc = good_scene()
    sc.add("clipped", "distractor", "mark", sc.cv.rect(370, 120, 60, 100, fill="#2563eb"), fg="#2563eb")
    res = run(sc)
    assert not res.passed and "out_of_canvas_bounds" in res.reasons and not res.checks["canvas_contained"]


def test_tc09_insufficient_discriminability_rejected():
    sc = Scene(400, 300)
    sc.add("bar.a", "distractor", "mark", sc.cv.rect(60, 120, 50, 150, fill="#2563eb"), fg="#2563eb")
    sc.add("bar.b", "distractor", "mark", sc.cv.rect(160, 122.5, 50, 147.5, fill="#2563eb"), fg="#2563eb")
    sc.need_delta("top", "bar.a", "bar.b")
    res = run(sc)
    assert not res.passed and res.reasons == ["insufficient_discriminability"]
    assert res.measurements["min_compared_delta_px"] == pytest.approx(2.5)


def test_tiny_or_missing_target_rejected():
    sc = good_scene()
    sc.add("dot", "distractor", "mark", sc.cv.rect(300, 40, 5, 5, fill="#111827"), fg="#111827")
    assert "target_too_small" in run(sc, "dot").reasons
    assert "target_missing" in run(good_scene(), "nope").reasons


def test_post_realism_illegibility_rejected():
    d = good_scene().finish()
    washed = np.full_like(d.image, 235)  # e.g. glare that wiped the page out
    res = pa.audit_image(d.image, washed, d.entities, d.discrim, "bar.a")
    assert "post_realism_illegible" in res.reasons and res.checks["wcag_text_contrast"]


def test_twin_audit_invisible_edit_and_collateral_change():
    d = good_scene().finish()
    same = pa.audit_twins(d.image, d.image, d.entities, d.entities)
    assert "twin_edit_invisible" in same.reasons
    # legitimate single edit: bar.b grows by 40px
    sc = Scene(400, 300)
    sc.label("t1", 20, 20, "Revenue", size=16, color="#111827")
    sc.label("t2", 20, 60, "Margin", size=16, color="#111827")
    sc.add("bar.a", "distractor", "mark", sc.cv.rect(60, 120, 50, 150, fill="#2563eb"), fg="#2563eb")
    sc.add("bar.b", "distractor", "mark", sc.cv.rect(160, 140, 50, 130, fill="#2563eb"), fg="#2563eb")
    d2 = sc.finish()
    ok = pa.audit_twins(d.image, d2.image, d.entities, d2.entities)
    assert ok.passed and ok.measurements["twin_delta_px"] >= 40 and ok.measurements["twin_changed_entities"] == 1
    # collateral damage: an entity that claims to be unchanged was repainted
    hacked = d2.image.copy()
    hacked[120:270, 60:110] = (220, 38, 38)
    bad = pa.audit_twins(d.image, hacked, d.entities, d2.entities)
    assert "twin_collateral_change" in bad.reasons


def test_tc10_hard_tasks_resample_and_log(tmp_path):
    """Hard/adversarial tasks under heavy realism: every accepted pair passed, every rejection is logged with a reason."""
    from verisight.factory import GenerationError

    accepted, audit_rejections, exhausted = 0, 0, 0
    for st in (registry.get("charts", "stacked_waterfall"), registry.get("charts", "dual_axis_mismatch")):
        for i in range(5):
            try:
                cp = compile_pair(st, f"t-{i}", 1000 + i, "adversarial", RealismConfig(preset="phone_capture", strength=1.3), None)
                rej = cp.rejections
                accepted += 1
                assert cp.pair.original.audit_receipt.passed and cp.pair.counterfactual.audit_receipt.passed
                assert cp.pair.original.audit_receipt.attempt < 5
            except GenerationError as ex:  # the auditor refusing all 5 attempts is a legitimate, logged outcome
                rej = ex.rejections
                exhausted += 1
                assert sum(r["stage"] == "audit" for r in rej) == 5
            for r in rej:
                assert r["reasons"] and r["detail"] and r["stage"] in ("sample", "audit")
            audit_rejections += sum(r["stage"] == "audit" for r in rej)
    assert accepted >= 1, "nothing was ever admitted"
    assert audit_rejections >= 1, "the auditor never rejected anything under heavy realism"
