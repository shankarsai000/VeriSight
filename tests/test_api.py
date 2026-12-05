import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from verisight.core import geometry as g
from verisight.core.schema import RealismConfig
from verisight.factory import generate_dataset, load_pairs


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    d = tmp_path_factory.mktemp("bundle")
    generate_dataset(d, 5, 2, RealismConfig(), domains=["charts", "topologies", "spatial_gauges"])
    mp = pytest.MonkeyPatch()
    mp.setenv("VERISIGHT_BUNDLE", str(d))
    mp.setenv("VERISIGHT_LIVE_DIR", str(tmp_path_factory.mktemp("live")))
    for k in ("GEMINI_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY", "GITHUB_TOKEN"):
        mp.delenv(k, raising=False)
    from verisight.api import server

    server.state.stamp = None
    yield TestClient(server.app), d, load_pairs(d)
    mp.undo()


def test_tc32_zero_key_replay_boots(client):
    c, _, pairs = client
    h = c.get("/api/health").json()
    assert h["mode"] == "zero-key replay" and h["bundle_ready"] and h["n_pairs"] == len(pairs) and not any(h["keys"].values())
    assert set(h["domains"]) == {"charts", "topologies", "enterprise_ui", "spatial_gauges"}
    res = c.get("/api/results").json()
    assert res["models"] == {} and res["dataset"]["n_pairs"] == len(pairs) and res["static_blind"]["ok"]
    rows = c.get("/api/pairs").json()
    assert len(rows) == len(pairs) and all(len(r["answers"]) == 2 for r in rows)


def test_pair_detail_and_images(client):
    c, _, pairs = client
    p = c.get(f"/api/pairs/{pairs[0].pair_id}").json()
    assert p["edit_distance"] == 1 and len(p["tasks"]) == 2
    t = p["tasks"][0]
    assert t["audit_receipt"]["passed"] and len(t["question"]["target_polygon_norm"]) >= 3 and t["responses"] == []
    img = c.get(t["image_url"])
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    assert c.get("/api/pairs/nope").status_code == 404
    assert c.get("/bundle/../pyproject.toml").status_code == 404
    assert c.get("/bundle/cache.db").status_code == 404


def test_verify_endpoint_matches_ground_truth(client):
    c, _, pairs = client
    t = pairs[0].original
    cx, cy = g.centroid(t.question.target_polygon_norm)
    good = json.dumps({"answer": t.question.expected_answer, "evidence_point": [cx, cy]})
    assert c.post("/api/verify", json={"task_id": t.task_id, "response_text": good}).json()["reward"] == 1.0
    assert c.post("/api/verify", json={"task_id": t.task_id, "response_text": "nonsense"}).json()["reward"] == 0.0
    assert c.post("/api/verify", json={"task_id": "x.o", "response_text": "{}"}).status_code == 404


def test_tc34_quiz_roundtrip_logs_human_baseline(client):
    c, d, pairs = client
    q = c.get("/api/quiz?n=6&seed=3").json()
    assert 1 <= len(q["tasks"]) <= 6
    assert all("expected" not in json.dumps(t) and "target_polygon" not in json.dumps(t) for t in q["tasks"])  # no answer leak
    by_id = {t.task_id: t for p in pairs for t in (p.original, p.counterfactual)}
    answers = []
    for i, qt in enumerate(q["tasks"]):
        t = by_id[qt["task_id"]]
        cx, cy = g.centroid(t.question.target_polygon_norm)
        answers.append({"task_id": t.task_id, "answer": t.question.expected_answer if i else "wrong", "point": [cx, cy], "seconds": 4.2})
    s = c.post("/api/quiz/submit", json={"participant": "tester", "seed": 3, "answers": answers}).json()
    assert s["n"] == len(answers) and s["jga"] == pytest.approx((len(answers) - 1) / len(answers), abs=1e-3)
    doc = json.loads((d / "human_baseline.json").read_text(encoding="utf-8"))
    assert doc["sessions"][-1]["participant"] == "tester"
    assert c.get("/api/results").json()["human_baseline"]["sessions"]  # cache invalidated by the new file
    assert c.post("/api/quiz/submit", json={"answers": []}).status_code == 422


def test_live_generation_is_deterministic_and_llm_free(client):
    c, _, _ = client
    body = {"domain": "charts", "subtype": "stacked_waterfall", "tier": "hard", "seed": 9, "realism": "phone_capture"}
    a, b = c.post("/api/generate", json=body).json(), c.post("/api/generate", json=body).json()
    assert a["ok"] and a["llm_calls"] == 0 and a["edit_distance"] == 1
    assert [t["audit_receipt"]["image_sha256"] for t in a["tasks"]] == [t["audit_receipt"]["image_sha256"] for t in b["tasks"]]
    assert a["tasks"][0]["question"]["expected_answer"] != a["tasks"][1]["question"]["expected_answer"]
    assert c.get(a["tasks"][0]["image_url"]).status_code == 200
    assert c.post("/api/verify", json={"task_id": a["tasks"][0]["task_id"], "response_text": "{}"}).status_code == 200
    assert c.post("/api/generate", json={**body, "subtype": "nope"}).status_code == 422


def test_rlvr_preview_and_zip(client):
    c, _, pairs = client
    pv = c.get("/api/rlvr/preview").json()
    assert pv["n_pairs"] == len(pairs) and "compute_reward.py" in pv["files"]
    z = zipfile.ZipFile(io.BytesIO(c.get("/api/rlvr/bundle.zip").content))
    names = z.namelist()
    assert "verisight_rlvr/compute_reward.py" in names and "verisight_rlvr/train.jsonl" in names
    assert sum(n.endswith(".png") for n in names) == 2 * len(pairs)
