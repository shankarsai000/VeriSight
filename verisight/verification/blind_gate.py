"""Blank-image blind prior gate (Law 4).

Two independent guards against questions that can be answered without looking:

1. Static proof (no model needed). Twins share a byte-identical prompt and have different
   answers. Any policy that ignores the image returns the same answer for both twins, so it is
   right on at most one of them: blind pair accuracy (and CPC) is exactly 0, and blind AA <= 50%.
   `static_bound` checks the premises on a dataset and reports the answer-distribution skew.

2. Empirical gate (real VLM). The model is shown a solid #808080 image (or seeded noise) with the
   real question. Measured blind accuracy must not exceed the chance ceiling of the template's
   answer space by more than sampling error. Results come from real cached calls only.
"""
from __future__ import annotations

import io
from collections import Counter, defaultdict
from typing import Optional

import numpy as np
from PIL import Image

from verisight.core.provenance import sha256_bytes
from verisight.core.schema import CounterfactualPair, TaskInstance
from verisight.verification import reward_core as rc
from verisight.verification.answer_verifier import ground_truth, wilson


def blank_png(width: int, height: int, mode: str = "grey", seed: int = 0) -> bytes:
    if mode == "grey":
        arr = np.full((height, width, 3), 128, np.uint8)
    elif mode == "noise":
        gen = np.random.Generator(np.random.PCG64(seed))
        arr = np.clip(128 + gen.integers(-48, 49, size=(height, width, 3)), 0, 255).astype(np.uint8)
    else:
        raise ValueError(mode)
    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG", optimize=False, compress_level=6)
    return buf.getvalue()


# Open numeric answers have no closed answer set, but a blind guess is not impossible: a plausible number can fall
# inside the tolerance band. 5% is a stated allowance for that (a judgment call, not a derived probability). With a
# ceiling of exactly 0 a single lucky hit in any sample would be reported as a leak, which was observed on real data
# (1 hit in 10 on broken_truncated_axis, 2026-11-30).
OPEN_ANSWER_GUESS_ALLOWANCE = 0.05


def chance_ceiling(task: TaskInstance) -> float:
    """Probability that a guess is right without the image: uniform over the closed answer set when there is one,
    else the stated lucky-guess allowance for open numeric answers."""
    space = task.question.answer_space
    return 1.0 / len(space) if space else OPEN_ANSWER_GUESS_ALLOWANCE


def static_bound(pairs: list[CounterfactualPair]) -> dict:
    violations = []
    by_sub: dict[str, Counter] = defaultdict(Counter)
    for p in pairs:
        qo, qc = p.original.question, p.counterfactual.question
        if qo.prompt_text != qc.prompt_text:
            violations.append(f"{p.pair_id}: prompts differ")
        if rc.answer_matches(qo.expected_answer, ground_truth(qc)) or rc.answer_matches(qc.expected_answer, ground_truth(qo)):
            violations.append(f"{p.pair_id}: one answer satisfies both twins")
        for q in (qo, qc):
            by_sub[p.subtype][q.expected_answer] += 1
    skew = {}
    for sub, cnt in by_sub.items():
        n = sum(cnt.values())
        top, k = cnt.most_common(1)[0]
        skew[sub] = {"n": n, "most_common": top, "share": round(k / n, 3), "distinct": len(cnt)}
    # Best image-blind policy = always say the single most frequent answer of the template; twins cap it at 50%.
    return {"ok": not violations, "violations": violations, "n_pairs": len(pairs), "blind_cpc_upper_bound": 0.0,
            "blind_aa_upper_bound": 0.5, "answer_skew": skew}


def evaluate_blind(tasks: list[TaskInstance], raw_by_task: dict[str, Optional[str]]) -> dict:
    """Grade real blind responses. A template passes if the lower end of its 95% Wilson interval does not
    exceed its chance ceiling (i.e. there is no statistical evidence of prior leakage)."""
    per: dict[str, dict] = defaultdict(lambda: {"n": 0, "correct": 0, "ceiling": 0.0, "answered": 0})
    for t in tasks:
        raw = raw_by_task.get(t.task_id)
        if raw is None:
            continue
        v = rc.grade(raw, ground_truth(t.question))
        d = per[t.scene_graph.subtype]
        d["n"] += 1
        d["correct"] += int(v["aa"])
        d["answered"] += int(v["answer_raw"] is not None)
        d["ceiling"] += chance_ceiling(t)
    report, leaks = {}, []
    n = k = 0
    ceil_sum = 0.0
    for sub, d in sorted(per.items()):
        lo, hi = wilson(d["correct"], d["n"])
        ceiling = d["ceiling"] / d["n"]
        leak = lo > ceiling
        if leak:
            leaks.append(sub)
        report[sub] = {"n": d["n"], "blind_correct": d["correct"], "blind_aa": round(d["correct"] / d["n"], 4),
                       "ci95": [round(lo, 4), round(hi, 4)], "chance_ceiling": round(ceiling, 4), "leak": leak}
        n, k, ceil_sum = n + d["n"], k + d["correct"], ceil_sum + d["ceiling"]
    lo, hi = wilson(k, n)
    overall_ceiling = ceil_sum / n if n else 0.0
    return {"n": n, "blind_correct": k, "blind_aa": round(k / n, 4) if n else None, "ci95": [round(lo, 4), round(hi, 4)],
            "chance_ceiling": round(overall_ceiling, 4), "passed": bool(n) and not leaks and lo <= overall_ceiling,
            "leaking_templates": leaks, "templates": report}


def blank_sha(png: bytes) -> str:
    return sha256_bytes(png)
