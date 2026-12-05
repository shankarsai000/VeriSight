"""Typed front-end over reward_core + benchmark aggregation.

All judging is symbolic (Law 1): reward_core does the work, this module adapts it to the
Pydantic contracts and computes the headline metrics with Wilson confidence intervals.

Metric definitions
  AA   answer accuracy (canonical match / numeric within tolerance)
  GA   grounding accuracy: evidence point inside target polygon (strict), or within 12 norm units (margin)
  JGA  AA and GA_strict
  CPC  per pair: JGA(I) and JGA(I')
  PFR  prior-flip rate. The blueprint's formula reads "JGA(I)=1 OR predicts the old answer on I'", which
       would count every correctly solved original as a hallucination. Implemented as intended:
       fraction of pairs with AA(I)=1 and AA(I')=0 and the answer given for I' still equal to A.
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Iterable, Optional

from verisight.core.schema import CounterfactualPair, EvalVerdict, QuestionSpec, TaskInstance
from verisight.verification import reward_core as rc


def ground_truth(q: QuestionSpec) -> dict:
    """The plain-dict record reward_core grades against (also what the RLVR export ships)."""
    return {k: getattr(q, k) for k in rc.GROUND_TRUTH_KEYS}


def verify_response(task: TaskInstance, model_id: str, raw_text: Optional[str]) -> EvalVerdict:
    v = rc.grade(raw_text if raw_text is not None else "", ground_truth(task.question))
    return EvalVerdict(task_id=task.task_id, pair_id=task.pair_id, twin_role=task.twin_role, model_id=model_id, **v)


def verify_pair(pair: CounterfactualPair, v_orig: EvalVerdict, v_cf: EvalVerdict) -> dict:
    return rc.pair_outcome(v_orig.model_dump(), v_cf.model_dump(), ground_truth(pair.original.question),
                           ground_truth(pair.counterfactual.question))


def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    """95% Wilson score interval for a binomial proportion."""
    if n == 0:
        return 0.0, 0.0
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, centre - half), min(1.0, centre + half)


def rate(k: int, n: int) -> dict:
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "rate": round(k / n, 4) if n else None, "ci95": [round(lo, 4), round(hi, 4)]}


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value for paired outcomes (b, c = discordant counts)."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    p = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * p)


def summarize(pairs: Iterable[CounterfactualPair], verdicts: dict[str, EvalVerdict]) -> dict:
    """Metrics for one model. `verdicts` maps task_id -> verdict; pairs lacking either verdict are skipped
    and counted in `pairs_missing` (e.g. quota-pending calls), never imputed."""
    tot = defaultdict(lambda: defaultdict(int))
    missing = 0

    def bump(scope: str, **kv) -> None:
        for k, v in kv.items():
            tot[scope][k] += int(v)

    for p in pairs:
        vo, vc = verdicts.get(p.original.task_id), verdicts.get(p.counterfactual.task_id)
        if vo is None or vc is None:
            missing += 1
            continue
        po = verify_pair(p, vo, vc)
        tier = p.original.scene_graph.difficulty_tier
        realism = p.original.realism_applied.get("preset", "clean")
        scopes = ["overall", f"domain:{p.domain}", f"subtype:{p.subtype}", f"tier:{tier}", f"realism:{realism}"]
        for sc in scopes:
            for v in (vo, vc):
                bump(sc, tasks=1, aa=v.aa, ga_strict=v.ga_strict, ga_margin=v.ga_margin, jga=v.jga, parse_ok=v.parse_ok,
                     ungrounded="ungrounded_guess" in v.flags)
            bump(sc, pairs=1, cpc=po["cpc"], both_aa=po["both_aa"], pfr=po["prior_flip"], invariant=po["answer_invariant"])
    out = {"pairs_missing": missing, "scopes": {}}
    for sc, t in sorted(tot.items()):
        out["scopes"][sc] = {
            "n_tasks": t["tasks"], "n_pairs": t["pairs"],
            "AA": rate(t["aa"], t["tasks"]), "GA": rate(t["ga_strict"], t["tasks"]), "GA_margin": rate(t["ga_margin"], t["tasks"]),
            "JGA": rate(t["jga"], t["tasks"]), "CPC": rate(t["cpc"], t["pairs"]), "PFR": rate(t["pfr"], t["pairs"]),
            "pair_AA": rate(t["both_aa"], t["pairs"]), "answer_invariant": rate(t["invariant"], t["pairs"]),
            "ungrounded_guess": rate(t["ungrounded"], t["tasks"]), "parse_ok": rate(t["parse_ok"], t["tasks"]),
        }
    return out
