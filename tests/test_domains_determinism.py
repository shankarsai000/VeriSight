import json
import shutil

import numpy as np
import pytest

from verisight.core import provenance as prov
from verisight.core.rng import Rng
from verisight.core.schema import DOMAINS, TIERS, RealismConfig
from verisight.domains import registry
from verisight.domains.base import RenderContext, Resample, edit_distance, spec_diff
from verisight.factory import generate_dataset, load_pairs, plan, verify_dataset

ALL = registry.all_subtypes()
CANVAS_ONLY = [s for s in ALL if s.domain != "enterprise_ui"]


def _sample(st, seed, tier):
    """First satisfiable draw, the way the factory does it."""
    for i in range(40):
        r = Rng(seed, st.name, tier, i)
        try:
            spec = st.build(r.child("b"), tier)
            spec2, desc = st.mutate(spec, r.child("m"))
            return spec, spec2, desc, st.solve(spec), st.solve(spec2)
        except Resample:
            continue
    pytest.fail(f"{st.name}/{tier}: no satisfiable sample in 40 draws")


def test_registry_covers_blueprint():
    assert {s.domain for s in ALL} == set(DOMAINS)
    assert len(ALL) >= 12 and len({s.name for s in ALL}) == len(ALL)  # TC-21
    for d in DOMAINS:
        assert len(registry.subtypes(d)) >= 3


@pytest.mark.parametrize("st", ALL, ids=lambda s: s.name)
@pytest.mark.parametrize("tier", TIERS)
def test_twin_contract(st, tier):
    for seed in range(6):
        spec, spec2, desc, s1, s2 = _sample(st, seed, tier)
        assert edit_distance(spec, spec2) == 1, spec_diff(spec, spec2)  # TC-17 / Law 5
        assert s1.expected != s2.expected  # TC-18
        assert spec["question"] == spec2["question"]  # TC-20: identical prompt, no leakage
        assert desc and s1.answer_type == s2.answer_type
        json.loads(prov.canonical_json(spec))  # spec is pure JSON
        if s1.answer_space:
            assert s1.expected in s1.answer_space and s2.expected in s1.answer_space


@pytest.mark.parametrize("st", ALL, ids=lambda s: s.name)
def test_spec_determinism_and_seed_sensitivity(st):
    a = _sample(st, 42, "hard")
    b = _sample(st, 42, "hard")
    assert prov.canonical_json(a[0]) == prov.canonical_json(b[0]) and prov.canonical_json(a[1]) == prov.canonical_json(b[1])
    others = [prov.canonical_json(_sample(st, s, "hard")[0]) for s in (99, 100, 101)]
    assert any(o != prov.canonical_json(a[0]) for o in others)  # TC-05


@pytest.mark.parametrize("st", CANVAS_ONLY, ids=lambda s: s.name)
def test_canvas_render_is_pixel_deterministic(st):
    spec, spec2, _, s1, s2 = _sample(st, 7, "medium")
    d1, d1b, d2 = st.render(spec, None), st.render(spec, None), st.render(spec2, None)
    assert d1.image.shape == (800, 1280, 3) and d1.image.dtype == np.uint8
    assert prov.sha256_pixels(d1.image) == prov.sha256_pixels(d1b.image)  # TC-02
    assert [e.polygon for e in d1.entities] == [e.polygon for e in d1b.entities]
    assert prov.sha256_pixels(d1.image) != prov.sha256_pixels(d2.image)
    assert {s1.target_entity_id} <= {e.entity_id for e in d1.entities}
    assert {s2.target_entity_id} <= {e.entity_id for e in d2.entities}


def test_solvers_do_not_depend_on_rendering():
    """Ground truth must be recomputable from the JSON round-tripped spec alone (Law 1)."""
    for st in ALL:
        spec, _, _, s1, _ = _sample(st, 3, "medium")
        again = st.solve(json.loads(prov.canonical_json(spec)))
        assert (again.expected, again.target_entity_id) == (s1.expected, s1.target_entity_id)


def test_plan_is_stratified():
    work = plan(42, 25)
    assert len(work) == 100 and len({w["pair_id"] for w in work}) == 100
    for d in DOMAINS:
        tiers = [w["tier"] for w in work if w["domain"] == d]
        assert all(tiers.count(t) >= 4 for t in TIERS)
        for st in registry.subtypes(d):
            assert len({w["tier"] for w in work if w["subtype"] == st.name}) >= 3


@pytest.fixture(scope="module")
def twin_runs(tmp_path_factory):
    pytest.importorskip("playwright")
    root = tmp_path_factory.mktemp("runs")
    try:
        with RenderContext() as ctx:
            ctx.html  # noqa: B018 - launches Chromium; skip the module if no browser is installed
    except Exception as ex:  # pragma: no cover
        pytest.skip(f"Chromium unavailable: {ex}")
    for name in ("a", "b"):
        generate_dataset(root / name, 42, 3, RealismConfig())
    return root


def test_generate_twice_is_byte_identical(twin_runs):  # TC-01, TC-02, Gate 1
    a, b = twin_runs / "a", twin_runs / "b"
    files = sorted(p.relative_to(a) for p in a.rglob("*") if p.is_file())
    assert len([f for f in files if f.suffix == ".png"]) == 24
    for f in files:
        assert prov.sha256_file(a / f) == prov.sha256_file(b / f), f


def test_enterprise_ui_boxes_stable(twin_runs):  # TC-03
    pa_, pb_ = load_pairs(twin_runs / "a"), load_pairs(twin_runs / "b")
    seen = 0
    for x, y in zip(pa_, pb_):
        if x.domain != "enterprise_ui":
            continue
        for ea, eb in zip(x.original.scene_graph.entities, y.original.scene_graph.entities):
            seen += 1
            assert max(abs(p - q) for pa2, pb2 in zip(ea.polygon_norm, eb.polygon_norm) for p, q in zip(pa2, pb2)) <= 1
    assert seen > 50


def test_dataset_contract_and_receipts(twin_runs):  # TC-11, TC-17, TC-18
    pairs = load_pairs(twin_runs / "a")
    assert len(pairs) == 12
    for p in pairs:
        assert p.edit_distance == 1
        for t in (p.original, p.counterfactual):
            r = t.audit_receipt
            assert r.passed and len(r.image_sha256) == 64 and len(r.graph_sha256) == 64 and all(r.checks.values())
            assert r.max_label_iou == 0 and r.min_wcag_contrast >= 4.5 and r.min_target_delta_px >= 6.0 and r.canvas_contained
            assert prov.verify_seal(r.model_dump(mode="json"))
            assert sum(e.role == "target" for e in t.scene_graph.entities) == 1
            assert 0 < t.question.chance_grounding < 0.25


def test_verify_detects_tampering(twin_runs, tmp_path):
    assert verify_dataset(twin_runs / "a")["ok"]
    bad = tmp_path / "bad"
    shutil.copytree(twin_runs / "a", bad)
    man = json.loads((bad / "manifest.json").read_text())
    f = bad / man["pairs"][0]["file"]
    doc = json.loads(f.read_text(encoding="utf-8"))
    doc["original"]["question"]["expected_answer"] = "tampered"
    f.write_text(prov.canonical_json(doc), encoding="utf-8")
    rep = verify_dataset(bad)
    assert not rep["ok"] and any("hash mismatch" in p or "re-derived" in p for p in rep["problems"])
    img = bad / man["pairs"][1]["tasks"][0]["image"]
    img.write_bytes(img.read_bytes()[:-20] + b"0" * 20)
    assert any("image hash mismatch" in p for p in verify_dataset(bad)["problems"])
