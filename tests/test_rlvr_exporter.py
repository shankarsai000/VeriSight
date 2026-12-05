import json
import subprocess
import sys

import numpy as np
import pytest
from PIL import Image

from verisight.core import geometry as g
from verisight.core.schema import RealismConfig
from verisight.exporters.report_generator import build_results, render_html, render_markdown, write_report
from verisight.exporters.rlvr_exporter import export_rlvr
from verisight.factory import generate_dataset, load_manifest, load_pairs, verify_dataset
from verisight.seeker import cliff_finder as cf
from verisight.seeker import remediation as rem
from verisight.seeker.diversity import dhash, diversity_report, hamming, spec_distance
from verisight.verification import reward_core
from verisight.verification.answer_verifier import verify_response


@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    d = tmp_path_factory.mktemp("ds")
    generate_dataset(d, 11, 4, RealismConfig(preset="enterprise_mix"), domains=["charts", "topologies", "spatial_gauges"])
    return d, load_pairs(d)


@pytest.fixture(scope="module")
def bundle(dataset, tmp_path_factory):
    d, pairs = dataset
    out = tmp_path_factory.mktemp("bundle")
    info = export_rlvr(d, pairs, out)
    return out, info, pairs


def oracle(task):
    cx, cy = g.centroid(task.question.target_polygon_norm)
    return json.dumps({"answer": task.question.expected_answer, "evidence_point": [round(cx), round(cy)]})


# ------------------------------------------------------------------ RLVR bundle
def test_bundle_layout_and_rows(bundle):
    out, info, pairs = bundle
    for name in ("train.jsonl", "pairs.jsonl", "compute_reward.py", "reward_adapters.py", "verify_bundle.py", "dataset_info.json", "README.md"):
        assert (out / name).exists(), name
    rows = [json.loads(line) for line in (out / "train.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 2 * len(pairs) == info["n_tasks"]
    for r in rows:
        assert (out / r["image"]).exists() and set(r["ground_truth"]) == set(reward_core.GROUND_TRUTH_KEYS)
        assert r["messages"][1]["content"][1]["text"] == r["prompt"] and "evidence_point" in r["system"]
    prs = [json.loads(line) for line in (out / "pairs.jsonl").read_text(encoding="utf-8").splitlines()]
    assert all(p["edit_distance"] == 1 for p in prs) and len(prs) == len(pairs)


def test_tc35_compute_reward_is_standalone_and_identical(bundle):
    out, _, _ = bundle
    src = (out / "compute_reward.py").read_text(encoding="utf-8")
    assert src == open(reward_core.__file__, encoding="utf-8").read()  # one verifier, not two
    for name in ("compute_reward.py", "reward_adapters.py", "verify_bundle.py"):
        code = (out / name).read_text(encoding="utf-8")
        assert "verisight" not in code.replace("VeriSight", "").replace('"verisight"', "").replace("verisight-rlvr", "") \
            or "import verisight" not in code
        assert "import verisight" not in code and "from verisight" not in code
    # imports are standard library only
    import ast

    mods = {n.names[0].name.split(".")[0] for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Import)}
    mods |= {n.module.split(".")[0] for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom) and n.module}
    assert mods <= {"ast", "json", "math", "re", "__future__"}, mods


def test_gate4_verify_bundle_runs_in_a_clean_interpreter(bundle):
    out, _, _ = bundle
    # -I: isolated mode, so the verisight package (and site-packages on PYTHONPATH) cannot be what makes it pass
    proc = subprocess.run([sys.executable, "-I", str(out / "verify_bundle.py")], capture_output=True, text=True, cwd=str(out))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "BUNDLE VERIFIED" in proc.stdout and "FAIL" not in proc.stdout
    n_cases = int(proc.stdout.split(" synthetic reward cases")[0].split()[-1])
    assert n_cases >= 20


def test_verify_bundle_detects_corruption(bundle, tmp_path):
    import shutil

    out, _, _ = bundle
    bad = tmp_path / "bad"
    shutil.copytree(out, bad)
    img = next((bad / "images").glob("*.png"))
    img.write_bytes(img.read_bytes() + b"x")
    proc = subprocess.run([sys.executable, "-I", str(bad / "verify_bundle.py")], capture_output=True, text=True, cwd=str(bad))
    assert proc.returncode == 1 and "HASH MISMATCH" in proc.stdout


def test_exported_reward_agrees_with_package_verifier(bundle):
    out, _, pairs = bundle
    rows = {json.loads(line)["id"]: json.loads(line) for line in (out / "train.jsonl").read_text(encoding="utf-8").splitlines()}
    for p in pairs:
        for t in (p.original, p.counterfactual):
            for text in (oracle(t), oracle(p.original), "garbage"):
                want = verify_response(t, "m", text).jga
                assert reward_core.compute_reward(text, rows[t.task_id]["ground_truth"])["reward"] == (1.0 if want else 0.0)


# ------------------------------------------------------------------ diversity
def test_diversity_report(dataset):
    d, pairs = dataset
    rep = diversity_report(d, pairs)
    assert rep["coverage"]["domains"] == 3 and rep["coverage"]["subtypes"] >= 9
    ph = rep["perceptual_dhash64"]
    assert ph["twin_hamming"]["mean"] < ph["stranger_hamming"]["mean"]  # twins are near-duplicates, strangers are not
    assert ph["cross_subtype_hamming"]["mean"] > 8
    for sub, s in rep["structural"].items():
        assert s["distinct_answers"] >= 2, sub
    a = pairs[0].original.scene_graph.metadata["spec"]
    b = pairs[0].counterfactual.scene_graph.metadata["spec"]
    assert 0 < spec_distance(a, b) < 0.2 and spec_distance(a, a) == 0
    img = np.asarray(Image.open(d / pairs[0].original.image_path).convert("RGB"))
    assert hamming(dhash(img), dhash(img)) == 0 and hamming(dhash(img), dhash(255 - img)) > 20


# ------------------------------------------------------------------ cliff seeker
def test_build_sweep_fills_levels_and_holds_scene_constant(tmp_path):
    man = cf.build_sweep("edge_crossings", tmp_path / "ec", per_level=2, seed=3, levels=[0, 2, 4])
    per = {}
    for e in man["pairs"]:
        per[e["level"]] = per.get(e["level"], 0) + 1
    assert per == {"0": 2, "2": 2, "4": 2} and verify_dataset(tmp_path / "ec")["ok"]
    for p in load_pairs(tmp_path / "ec"):
        lvl = int(next(e["level"] for e in man["pairs"] if e["pair_id"] == p.pair_id))
        assert p.original.scene_graph.difficulty_knobs["edge_crossings"] == lvl
    tilt = cf.build_sweep("perspective_tilt", tmp_path / "tilt", per_level=1, seed=3, levels=[0, 16])
    ps = load_pairs(tmp_path / "tilt")
    assert len(ps) == 2
    # same scene at both levels: only the camera differs
    assert ps[0].original.scene_graph.metadata["spec"] == ps[1].original.scene_graph.metadata["spec"]
    assert ps[0].original.realism_applied["H"] != ps[1].original.realism_applied["H"]
    assert ps[0].original.question.target_polygon_norm != ps[1].original.question.target_polygon_norm
    assert load_manifest(tmp_path / "tilt")["sweep"]["knob"] == "perspective_tilt"


def test_cliff_analysis_logic(tmp_path):
    """Unit test of the curve/cliff arithmetic with constructed verdicts (analysis code only - not a benchmark result)."""
    man = cf.build_sweep("edge_crossings", tmp_path / "ec", per_level=3, seed=5, levels=[0, 1, 3, 5])
    pairs = load_pairs(tmp_path / "ec")
    level_of = {e["pair_id"]: e["level"] for e in man["pairs"]}
    verdicts = {}
    for p in pairs:
        good = level_of[p.pair_id] in ("0", "1")
        for t in (p.original, p.counterfactual):
            verdicts[t.task_id] = verify_response(t, "m", oracle(t) if good else "no idea")
    res = cf.analyze(man, pairs, verdicts)
    assert [r["JGA"]["rate"] for r in res["curve"]] == [1.0, 1.0, 0.0, 0.0]
    assert res["cliff_level"] == "3" and res["monotone_non_increasing"] is True
    flat = cf.analyze(man, pairs, {t.task_id: verify_response(t, "m", oracle(t)) for p in pairs for t in (p.original, p.counterfactual)})
    assert flat["cliff_level"] is None
    assert cf.analyze(man, pairs, {})["evaluated_levels"] == 0  # no responses -> no curve, nothing invented


# ------------------------------------------------------------------ crop-on-zoom geometry
def test_crop_window_and_coordinate_roundtrip():
    c = rem.crop_window(500, 500)
    assert (c.x0, c.y0, c.w, c.h) == (275.0, 275.0, 450.0, 450.0)
    edge = rem.crop_window(10, 990)
    assert edge.x0 == 0 and edge.y0 == 550.0
    x, y = edge.to_crop(100, 800)
    assert edge.to_full(x, y) == pytest.approx((100, 800))


def test_crop_ground_truth_keeps_the_verifier_exact(dataset):
    d, pairs = dataset
    t = pairs[0].original
    cx, cy = g.centroid(t.question.target_polygon_norm)
    crop = rem.plan_zoom(t, None, oracle=True)
    gt = rem.crop_ground_truth(t, crop)
    px, py = crop.to_crop(cx, cy)
    good = json.dumps({"answer": t.question.expected_answer, "evidence_point": [px, py]})
    assert reward_core.grade(good, gt)["jga"] and rem.target_visible_fraction(t, crop) > 0.5
    # a crop that misses the target can never be grounded
    far = rem.crop_window(1000 - cx, 1000 - cy) if abs(cx - 500) > 260 or abs(cy - 500) > 260 else rem.crop_window(0, 0)
    if rem.target_visible_fraction(t, far) == 0:
        miss = rem.crop_ground_truth(t, far)
        assert not any(reward_core.grade(json.dumps({"answer": t.question.expected_answer, "evidence_point": [x, y]}), miss)["ga_strict"]
                       for x in range(0, 1001, 100) for y in range(0, 1001, 100))
    png = rem.render_crop(np.asarray(Image.open(d / t.image_path).convert("RGB")), crop)
    assert Image.open(__import__("io").BytesIO(png)).size == (1280, 800)
    assert rem.plan_zoom(t, '{"answer": 1, "evidence_point": [1400, 2]}') is None  # unusable pointer -> no zoom
    assert rem.plan_zoom(t, '{"answer": 1, "evidence_point": [300, 300]}').x0 == 75.0


def test_zoom_summary_arithmetic():
    rows = [dict(turn1_jga=False, turn1_aa=False, zoom_jga=True, zoom_aa=True, zoomed=True, target_visible=1.0),
            dict(turn1_jga=False, turn1_aa=True, zoom_jga=False, zoom_aa=True, zoomed=True, target_visible=0.2),
            dict(turn1_jga=True, turn1_aa=True, zoom_jga=False, zoom_aa=False, zoomed=True, target_visible=1.0),
            dict(turn1_jga=False, turn1_aa=False, zoom_jga=False, zoom_aa=False, zoomed=False, target_visible=0.0)]
    s = rem.summarize_zoom(rows)
    assert s["n"] == 4 and s["zoomed"] == 3 and s["recovered"] == 1 and s["regressed"] == 1 and s["delta_zoom_JGA"] == 0.0
    assert s["turn1_JGA"]["k"] == 1 and s["turn2_JGA"]["k"] == 1 and s["target_in_crop"]["k"] == 2


# ------------------------------------------------------------------ report
def test_report_without_model_data_fabricates_nothing(dataset, tmp_path):
    d, pairs = dataset
    res = build_results(d, pairs, tmp_path / "missing.db")
    assert res["models"] == {} and res["cliffs"] == [] and res["blind_gate"] is None
    md = render_markdown(res)
    assert "No cached model responses" in md and "Not run yet" in md and "No human quiz session" in md
    assert "%" not in md.split("## Model results")[1].split("## Blind-image")[0]  # no accuracy figures without data
    html_doc = render_html(md)
    assert html_doc.startswith("<!doctype html>") and "<table>" in html_doc
    write_report(d, pairs, tmp_path / "R.md", tmp_path / "missing.db")
    assert (tmp_path / "R.md").exists() and (tmp_path / "R.html").exists() and (tmp_path / "results.json").exists()
