"""1-click RLVR training bundle.

Layout of an exported bundle (self-contained; nothing in it imports `verisight`):

    images/*.png            the audited task images
    train.jsonl             one task per line: prompt, chat messages, ground_truth, metadata
    pairs.jsonl             counterfactual pairing (for pair-consistency rewards)
    compute_reward.py       the verifier itself - a verbatim copy of verisight/verification/reward_core.py
    reward_adapters.py      thin wrappers with the call signatures used by verl and by TRL's GRPOTrainer
    verify_bundle.py        offline self-test: image hashes + 20 synthetic reward cases with known outcomes
    dataset_info.json       schema/features description, counts, bundle digest
    README.md
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from verisight.core import provenance as prov
from verisight.core.schema import CounterfactualPair
from verisight.eval.providers import PROMPT_VERSION, SYSTEM_PROMPT
from verisight.verification import reward_core
from verisight.verification.answer_verifier import ground_truth

ADAPTERS = '''"""Reward adapters for common RL-with-verifiable-rewards trainers. Standard library only."""
import json

from compute_reward import compute_pair_reward, compute_reward


def compute_score(data_source, solution_str, ground_truth, extra_info=None):
    """verl-style custom reward function: one completion string -> float in [0, 1]."""
    gt = json.loads(ground_truth) if isinstance(ground_truth, str) else ground_truth
    return compute_reward(solution_str, gt)["reward"]


def grpo_reward(completions, ground_truth=None, **kwargs):
    """TRL GRPOTrainer-style reward function: list of completions (+ the dataset's `ground_truth` column) -> list of floats.
    Completions may be plain strings or chat-format lists ([{"role": "assistant", "content": ...}])."""
    out = []
    for comp, gt in zip(completions, ground_truth):
        text = comp[-1]["content"] if isinstance(comp, list) else comp
        gt = json.loads(gt) if isinstance(gt, str) else gt
        out.append(compute_reward(text, gt)["reward"])
    return out


def grpo_shaped_reward(completions, ground_truth=None, **kwargs):
    """Same, with 0.5 credit for a correct but ungrounded answer (denser signal early in training)."""
    out = []
    for comp, gt in zip(completions, ground_truth):
        text = comp[-1]["content"] if isinstance(comp, list) else comp
        gt = json.loads(gt) if isinstance(gt, str) else gt
        out.append(compute_reward(text, gt, partial=0.5)["reward"])
    return out


def pair_reward(completion_original, completion_counterfactual, gt_original, gt_counterfactual):
    """1.0 only when both counterfactual twins are solved with grounded evidence."""
    return compute_pair_reward(completion_original, completion_counterfactual, gt_original, gt_counterfactual)["reward"]
'''

VERIFY = '''"""Offline self-test of an exported VeriSight RLVR bundle. Standard library only.

    python verify_bundle.py

1. every image matches the SHA-256 recorded in train.jsonl
2. compute_reward() returns the expected value on 20 synthetic responses built from real records:
   grounded-correct, formatting variants, near-tolerance inside/outside, right answer in the wrong place,
   out-of-range point, stale twin answer, malformed output.
"""
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from compute_reward import compute_pair_reward, compute_reward  # noqa: E402
from reward_adapters import compute_score, grpo_reward  # noqa: E402


def centroid(poly):
    return [sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly)]


def far_point(poly):
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    return [0 if cx > 500 else 1000, 0 if cy > 500 else 1000]


def resp(answer, point):
    return json.dumps({"answer": answer, "evidence_point": point, "confidence": 0.9})


def main():
    rows = [json.loads(line) for line in open(os.path.join(HERE, "train.jsonl"), encoding="utf-8")]
    by_id = {r["id"]: r for r in rows}
    bad = 0
    for r in rows:
        with open(os.path.join(HERE, r["image"]), "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() != r["image_sha256"]:
                print("HASH MISMATCH", r["image"])
                bad += 1
    print("images: %d checked, %d mismatched" % (len(rows), bad))

    numeric = [r for r in rows if r["ground_truth"]["answer_type"] == "numeric_tolerance"]
    toleranced = [r for r in numeric if (r["ground_truth"]["numeric_tolerance"] or 0) > 0]
    strings = [r for r in rows if r["ground_truth"]["answer_type"] == "exact_string"]
    cases = []  # (name, prediction, ground_truth, expected_reward)

    def add(name, pred, gt, want):
        cases.append((name, pred, gt, want))

    for r in rows[:3]:
        gt = r["ground_truth"]
        c = centroid(gt["target_polygon_norm"])
        add("grounded-correct " + r["id"], resp(gt["expected_answer"], c), gt, 1.0)
        add("right answer, wrong place " + r["id"], resp(gt["expected_answer"], far_point(gt["target_polygon_norm"])), gt, 0.0)
        add("malformed " + r["id"], "I think the answer is probably visible in the chart.", gt, 0.0)
    for r in strings[:2]:
        gt = r["ground_truth"]
        c = centroid(gt["target_polygon_norm"])
        add("fenced json + commentary " + r["id"], "Here you go:\\n```json\\n" + resp(gt["expected_answer"].upper(), c) + "\\n```\\nDone.", gt, 1.0)
        add("wrong string " + r["id"], resp("zzz-not-an-option", c), gt, 0.0)
    for r in numeric[:2]:
        gt = r["ground_truth"]
        c = centroid(gt["target_polygon_norm"])
        add("number as formatted string " + r["id"], resp(" %s " % format(gt["numeric_value"], ",.2f"), c), gt, 1.0)
        add("out-of-range point " + r["id"], resp(gt["expected_answer"], [1400, -50]), gt, 0.0)
    for r in toleranced[:2]:
        gt = r["ground_truth"]
        c = centroid(gt["target_polygon_norm"])
        tol = gt["numeric_tolerance"]
        add("near tolerance, inside " + r["id"], resp(gt["numeric_value"] + 0.9 * tol, c), gt, 1.0)
        add("near tolerance, outside " + r["id"], resp(gt["numeric_value"] + 1.15 * tol, c), gt, 0.0)
    fails = 0
    for name, pred, gt, want in cases:
        got = compute_reward(pred, gt)["reward"]
        ok = got == want
        fails += not ok
        print("%s reward=%.1f expected=%.1f  %s" % ("ok  " if ok else "FAIL", got, want, name))

    # twin consistency + adapters
    pairs = [json.loads(line) for line in open(os.path.join(HERE, "pairs.jsonl"), encoding="utf-8")]
    extra = 0
    for p in pairs[:3]:
        o, c = by_id[p["original"]]["ground_truth"], by_id[p["counterfactual"]]["ground_truth"]
        po, pc = resp(o["expected_answer"], centroid(o["target_polygon_norm"])), resp(c["expected_answer"], centroid(c["target_polygon_norm"]))
        stale = resp(o["expected_answer"], centroid(c["target_polygon_norm"]))
        checks = [(compute_pair_reward(po, pc, o, c)["reward"], 1.0, "pair solved"),
                  (compute_pair_reward(po, stale, o, c)["reward"], 0.0, "stale twin answer"),
                  (float(compute_pair_reward(po, stale, o, c)["prior_flip"]), 1.0, "prior flip detected"),
                  (compute_score("verisight", po, json.dumps(o)), 1.0, "verl adapter"),
                  (grpo_reward([[{"role": "assistant", "content": pc}]], ground_truth=[c])[0], 1.0, "GRPO adapter")]
        for got, want, name in checks:
            ok = got == want
            fails += not ok
            extra += 1
            print("%s %s %s" % ("ok  " if ok else "FAIL", name, p["pair_id"]))
    total = len(cases) + extra
    print("\\n%d synthetic reward cases, %d pair/adapter checks: %d failed" % (len(cases), extra, fails))
    if bad or fails or len(cases) < 20:
        print("BUNDLE VERIFICATION FAILED" + ("" if len(cases) >= 20 else " (only %d reward cases could be built)" % len(cases)))
        return 1
    print("BUNDLE VERIFIED: %d/%d checks passed" % (total, total))
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''


def export_rlvr(data_dir: str | Path, pairs: list[CounterfactualPair], out_dir: str | Path) -> dict:
    data_dir, out = Path(data_dir), Path(out_dir)
    (out / "images").mkdir(parents=True, exist_ok=True)
    rows, pair_rows = [], []
    for p in pairs:
        for t in (p.original, p.counterfactual):
            shutil.copyfile(data_dir / t.image_path, out / t.image_path)
            gt = ground_truth(t.question)
            rows.append({
                "id": t.task_id, "pair_id": t.pair_id, "twin_role": t.twin_role, "image": t.image_path,
                "image_sha256": t.audit_receipt.image_sha256, "system": SYSTEM_PROMPT, "prompt": t.question.prompt_text,
                "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                             {"role": "user", "content": [{"type": "image", "image": t.image_path},
                                                          {"type": "text", "text": t.question.prompt_text}]}],
                "ground_truth": gt,
                "meta": {"domain": p.domain, "subtype": p.subtype, "tier": t.scene_graph.difficulty_tier,
                         "realism": t.realism_applied.get("preset", "clean"), "reasoning_hops": t.question.reasoning_hops,
                         "chance_grounding": t.question.chance_grounding, "graph_sha256": t.audit_receipt.graph_sha256,
                         "receipt_sha256": t.audit_receipt.receipt_sha256, "prompt_version": PROMPT_VERSION},
            })
        pair_rows.append({"pair_id": p.pair_id, "original": p.original.task_id, "counterfactual": p.counterfactual.task_id,
                          "domain": p.domain, "subtype": p.subtype, "edit_description": p.edit_description, "edit_distance": p.edit_distance})
    train = "".join(prov.canonical_json(r) + "\n" for r in rows)
    pairs_txt = "".join(prov.canonical_json(r) + "\n" for r in pair_rows)
    (out / "train.jsonl").write_text(train, encoding="utf-8", newline="\n")
    (out / "pairs.jsonl").write_text(pairs_txt, encoding="utf-8", newline="\n")
    core_src = Path(reward_core.__file__).read_text(encoding="utf-8")
    (out / "compute_reward.py").write_text(core_src, encoding="utf-8", newline="\n")
    (out / "reward_adapters.py").write_text(ADAPTERS, encoding="utf-8", newline="\n")
    (out / "verify_bundle.py").write_text(VERIFY, encoding="utf-8", newline="\n")
    info = {
        "name": "verisight-rlvr", "reward_core_version": reward_core.REWARD_CORE_VERSION, "prompt_version": PROMPT_VERSION,
        "n_tasks": len(rows), "n_pairs": len(pair_rows),
        "features": {"id": "string", "pair_id": "string", "twin_role": "original|counterfactual", "image": "relative path (PNG)",
                     "image_sha256": "hex", "system": "string", "prompt": "string", "messages": "chat list (image + text)",
                     "ground_truth": {k: "see compute_reward.py" for k in reward_core.GROUND_TRUTH_KEYS}, "meta": "dict"},
        "reward": {"function": "compute_reward.compute_reward(prediction, ground_truth, partial=0.0)", "range": [0.0, 1.0],
                   "definition": "1.0 iff answer correct AND evidence_point inside target_polygon_norm; no LLM judge"},
        "sha256": {"train.jsonl": prov.sha256_bytes(train.encode("utf-8")), "pairs.jsonl": prov.sha256_bytes(pairs_txt.encode("utf-8")),
                   "compute_reward.py": prov.sha256_bytes(core_src.encode("utf-8"))},
    }
    (out / "dataset_info.json").write_text(json.dumps(info, indent=1, sort_keys=True), encoding="utf-8", newline="\n")
    (out / "README.md").write_text(_readme(info), encoding="utf-8", newline="\n")
    return info


def _readme(info: dict) -> str:
    return f"""# VeriSight RLVR bundle

{info['n_tasks']} audited visual tasks in {info['n_pairs']} counterfactual twin pairs, with a deterministic verifier.
No LLM generated or judges anything in this bundle.

## Verify it (offline, standard library only)

    python verify_bundle.py

## Use the reward

```python
import json
from compute_reward import compute_reward

row = json.loads(open("train.jsonl", encoding="utf-8").readline())
out = compute_reward(model_output_text, row["ground_truth"])   # {{"reward": 0.0 | 1.0, "answer_correct": ..., "grounded": ...}}
```

- `reward = 1.0` only if the answer is correct **and** `evidence_point` lies inside `ground_truth["target_polygon_norm"]`
  (normalized [0, 1000] coordinates, origin top-left).
- `compute_reward(..., partial=0.5)` gives half credit for a correct but ungrounded answer.
- `compute_pair_reward(...)` pays only when both twins of a pair are solved.
- `reward_adapters.py`: `compute_score(data_source, solution_str, ground_truth, extra_info)` (verl custom reward signature) and
  `grpo_reward(completions, ground_truth=..., **kwargs)` (TRL GRPOTrainer reward-function signature).

## Load with Hugging Face datasets

```python
from datasets import load_dataset
ds = load_dataset("json", data_files="train.jsonl", split="train")
```

The model is expected to reply with the JSON object described in each row's `system` prompt (prompt version {info['prompt_version']}).
Twins share one prompt and differ by one semantic edit, so a policy that ignores the image cannot solve a pair.
"""
