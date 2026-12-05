"""Diagnostic: when a model answers correctly but points outside the target, is it using another coordinate convention?

    python scripts/grounding_convention.py data/golden_bundle [model_id ...]

For every correct-answer response it tests the reported point as-is (the contract: [x, y] in 0-1000), and under three
common alternatives: [y, x] order, pixel coordinates of the image, and 0-1 fractions. This only explains failures;
scoring is never changed - a model that ignores the stated convention is still marked ungrounded.
"""
from __future__ import annotations

import sys

from verisight.eval import cache as C
from verisight.eval.runner import collect_verdicts
from verisight.exporters.report_generator import models_in_ledger
from verisight.factory import load_pairs
from verisight.verification import reward_core as rc


def main() -> None:
    bundle = sys.argv[1]
    pairs = load_pairs(bundle)
    tasks = {t.task_id: t for p in pairs for t in (p.original, p.counterfactual)}
    ledger = C.ResponseCache(f"{bundle}/cache.db")
    models = sys.argv[2:] or models_in_ledger(ledger)
    print(f"{'model':38s} {'AA ok':>6s} {'as-is':>7s} {'[y,x]':>7s} {'pixels':>7s} {'0-1':>7s} {'no point':>9s}")
    for m in models:
        verdicts = collect_verdicts(pairs, ledger, m)
        n = hit = swap = px = frac = none = 0
        for tid, v in verdicts.items():
            if not v.aa:
                continue
            n += 1
            if v.evidence_point is None:
                none += 1
                continue
            t = tasks[tid]
            poly = t.question.target_polygon_norm
            x, y = v.evidence_point
            w, h = t.scene_graph.canvas_width, t.scene_graph.canvas_height
            hit += rc.point_in_polygon(x, y, poly)
            swap += rc.point_in_polygon(y, x, poly)
            px += rc.point_in_polygon(x * 1000 / w, y * 1000 / h, poly)
            frac += (0 <= x <= 1 and 0 <= y <= 1) and rc.point_in_polygon(x * 1000, y * 1000, poly)
        if n:
            print(f"{m:38s} {n:6d} {hit / n:7.1%} {swap / n:7.1%} {px / n:7.1%} {frac / n:7.1%} {none / n:9.1%}")
    ledger.close()


if __name__ == "__main__":
    main()
