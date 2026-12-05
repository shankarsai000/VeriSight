"""Automated failure-cliff discovery.

A sweep holds everything constant except one difficulty knob, generates audited twin pairs at
each level, and (once a real model has answered them) reports accuracy per level with Wilson
intervals and the level where accuracy collapses.

Knobs
  perspective_tilt  camera tilt in degrees (continuous; set through realism, any subtype)
  edge_crossings    crossings on the queried wire (crossed_bus_routing)
  clutter_count     blocked rack cells (warehouse_floorplan)
  occlusion_count   crates resting on other crates on the queried pallet (occluded_inventory_stack)

Structural knobs are *measured* scene properties, so levels are filled by rejection sampling:
seeds are drawn until each requested level (or bin) holds `per_level` pairs. Levels the auditor
refuses to admit (e.g. extreme tilt) are reported as inadmissible rather than silently dropped -
that boundary is the human-legibility limit of the knob.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Callable, Optional

from verisight.core.rng import derive_seed
from verisight.core.schema import TIERS, CounterfactualPair, EvalVerdict, RealismConfig
from verisight.domains import registry
from verisight.domains.base import RenderContext
from verisight.factory import GenerationError, compile_pair, generate_work
from verisight.verification.answer_verifier import rate, verify_pair

KNOBS = {
    "perspective_tilt": {"levels": [0, 8, 16, 24, 32], "subtypes": [("charts", "broken_truncated_axis"), ("enterprise_ui", "saas_billing_dashboard"),
                                                                    ("spatial_gauges", "multi_needle_gauge")]},
    "edge_crossings": {"levels": [0, 1, 2, 3, 4, 5], "subtypes": [("topologies", "crossed_bus_routing")]},
    "clutter_count": {"levels": [(0, 9), (10, 17), (18, 27), (28, 99)], "subtypes": [("spatial_gauges", "warehouse_floorplan")]},
    "occlusion_count": {"levels": [(0, 3), (4, 7), (8, 12), (13, 99)], "subtypes": [("spatial_gauges", "occluded_inventory_stack")]},
}


def level_label(level) -> str:
    return f"{level[0]}-{level[1]}" if isinstance(level, tuple) else str(level)


def _in_level(value, level) -> bool:
    return level[0] <= value <= level[1] if isinstance(level, tuple) else value == level


def build_sweep(knob: str, out_dir: str | Path, per_level: int = 6, seed: int = 7, levels: Optional[list] = None,
                progress: Optional[Callable[[str], None]] = None) -> dict:
    """Generate a sweep dataset; every manifest entry carries `knob` and `level`."""
    if knob not in KNOBS:
        raise KeyError(f"unknown knob {knob}; choose from {sorted(KNOBS)}")
    cfg = KNOBS[knob]
    levels = levels or cfg["levels"]
    work: list[dict] = []
    if knob == "perspective_tilt":
        for lv in levels:
            for i in range(per_level):
                dom, sub = cfg["subtypes"][i % len(cfg["subtypes"])]
                # identical scenes at every level: the seed ignores the tilt, so only the camera changes
                work.append({"pair_id": f"cliff-{knob}-{level_label(lv)}-{i:02d}-{sub}", "domain": dom, "subtype": sub, "tier": "medium",
                             "seed": derive_seed(seed, knob, sub, i) % (2 ** 53),
                             "realism_cfg": RealismConfig(tilt_x_deg=float(lv), tilt_y_deg=float(lv)) if lv else RealismConfig(),
                             "extra": {"knob": knob, "level": level_label(lv), "level_value": float(lv)}})
    else:
        need = {level_label(lv): per_level for lv in levels}
        with RenderContext() as ctx:
            tries = 0
            while any(need.values()) and tries < 400 * len(levels):
                dom, sub = cfg["subtypes"][tries % len(cfg["subtypes"])]
                tier = TIERS[tries % 4]
                pseed = derive_seed(seed, knob, sub, tries) % (2 ** 53)
                tries += 1
                st = registry.get(dom, sub)
                try:  # probe compile (clean realism) only to read the realised knob value
                    cp = compile_pair(st, "probe", pseed, tier, RealismConfig(), ctx)
                except GenerationError:
                    continue
                val = cp.pair.original.scene_graph.difficulty_knobs.get(knob)
                val2 = cp.pair.counterfactual.scene_graph.difficulty_knobs.get(knob)
                # exact-valued knobs must hold for BOTH twins (rerouting a wire can change its crossing count);
                # for binned knobs the one-element edit may sit on a bin edge, so the original decides the bin
                exact = not isinstance(levels[0], tuple)
                for lv in levels:
                    lab = level_label(lv)
                    if need[lab] and val is not None and _in_level(val, lv) and (not exact or val2 is None or _in_level(val2, lv)):
                        need[lab] -= 1
                        work.append({"pair_id": f"cliff-{knob}-{lab}-{per_level - need[lab] - 1:02d}-{sub}", "domain": dom, "subtype": sub,
                                     "tier": tier, "seed": pseed, "extra": {"knob": knob, "level": lab, "level_value": float(val)}})
                        break
        work.sort(key=lambda w: (levels_index(levels, w["extra"]["level"]), w["pair_id"]))
    man = generate_work(out_dir, work, RealismConfig(), {"sweep": {"knob": knob, "levels": [level_label(lv) for lv in levels],
                                                                    "per_level": per_level, "seed": seed}}, progress)
    return man


def levels_index(levels: list, label: str) -> int:
    return [level_label(lv) for lv in levels].index(label)


def analyze(manifest: dict, pairs: list[CounterfactualPair], verdicts: dict[str, EvalVerdict]) -> dict:
    """Per-level accuracy from real verdicts + the collapse point.

    cliff = first level whose JGA is at most half of the best level seen before it AND whose 95% interval
    lies entirely below that earlier level's point estimate. None if no such level (no cliff detected)."""
    sweep = manifest["sweep"]
    level_of = {e["pair_id"]: e["level"] for e in manifest["pairs"]}
    agg = defaultdict(lambda: defaultdict(int))
    for p in pairs:
        vo, vc = verdicts.get(p.original.task_id), verdicts.get(p.counterfactual.task_id)
        if vo is None or vc is None:
            continue
        a = agg[level_of[p.pair_id]]
        po = verify_pair(p, vo, vc)
        a["tasks"] += 2
        a["pairs"] += 1
        a["aa"] += int(vo.aa) + int(vc.aa)
        a["jga"] += int(vo.jga) + int(vc.jga)
        a["cpc"] += int(po["cpc"])
    failed_levels = defaultdict(int)
    for f in manifest.get("failed", []):
        failed_levels[f.get("level", "?")] += 1
    curve, cliff, best = [], None, None
    for lab in sweep["levels"]:
        a = agg.get(lab)
        row = {"level": lab, "generated_pairs": sum(1 for e in manifest["pairs"] if e["level"] == lab),
               "auditor_refused_pairs": failed_levels.get(lab, 0)}
        if a and a["tasks"]:
            row.update(AA=rate(a["aa"], a["tasks"]), JGA=rate(a["jga"], a["tasks"]), CPC=rate(a["cpc"], a["pairs"]))
            j = row["JGA"]
            if best is not None and cliff is None and best > 0 and j["rate"] <= 0.5 * best and j["ci95"][1] < best:
                cliff = lab
            best = j["rate"] if best is None else max(best, j["rate"])
        curve.append(row)
    rates = [r["JGA"]["rate"] for r in curve if "JGA" in r]
    return {"knob": sweep["knob"], "curve": curve, "cliff_level": cliff,
            "monotone_non_increasing": all(x >= y for x, y in zip(rates, rates[1:])) if len(rates) > 1 else None,
            "evaluated_levels": len(rates)}
