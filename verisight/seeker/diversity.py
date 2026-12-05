"""Quantitative variation report: structural (scene-graph) and perceptual (pixel) diversity.

Structural  - coverage of domain x subtype x tier x realism, answer-distribution entropy,
              scene-graph edit distance between specs of the same subtype (normalised leaf diff).
Perceptual  - 64-bit dHash per image; Hamming dispersion across the dataset, and the
              twin-vs-stranger gap (twins must be near-duplicates, strangers must not).

No learned embedding is used: dHash is deterministic, dependency-free and reproducible on a
judge's machine. It measures layout-level dispersion, not semantics, and is reported as such.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from verisight.core.schema import CounterfactualPair
from verisight.domains.base import spec_diff


def dhash(rgb: np.ndarray, size: int = 8) -> int:
    grey = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    small = cv2.resize(grey, (size + 1, size), interpolation=cv2.INTER_AREA)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    out = 0
    for b in bits:
        out = (out << 1) | int(b)
    return out


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def _leaves(o) -> int:
    if isinstance(o, dict):
        return sum(_leaves(v) for v in o.values())
    if isinstance(o, list):
        return sum(_leaves(v) for v in o)
    return 1


def spec_distance(a: dict, b: dict) -> float:
    """Normalised scene-graph edit distance in [0, 1]: differing leaves / max leaf count."""
    return min(1.0, len(spec_diff(a, b)) / max(_leaves(a), _leaves(b), 1))


def entropy(counter: Counter) -> float:
    n = sum(counter.values())
    return -sum((c / n) * math.log2(c / n) for c in counter.values()) if n else 0.0


def diversity_report(data_dir: str | Path, pairs: list[CounterfactualPair]) -> dict:
    d = Path(data_dir)
    cover = Counter()
    by_sub_specs: dict[str, list[dict]] = defaultdict(list)
    answers: dict[str, Counter] = defaultdict(Counter)
    hashes: list[tuple[str, str, int]] = []
    twin_ham = []
    for p in pairs:
        o = p.original
        cover[(p.domain, p.subtype, o.scene_graph.difficulty_tier, o.realism_applied.get("preset", "clean"))] += 1
        by_sub_specs[p.subtype].append(o.scene_graph.metadata["spec"])
        hs = []
        for t in (p.original, p.counterfactual):
            answers[p.subtype][t.question.expected_answer] += 1
            h = dhash(np.asarray(Image.open(d / t.image_path).convert("RGB")))
            hs.append(h)
            hashes.append((p.subtype, p.domain, h))
        twin_ham.append(hamming(hs[0], hs[1]))
    struct = {}
    for sub, specs in sorted(by_sub_specs.items()):
        ds = [spec_distance(a, b) for i, a in enumerate(specs) for b in specs[i + 1:]]
        struct[sub] = {"n_pairs": len(specs), "mean_spec_distance": round(float(np.mean(ds)), 4) if ds else None,
                       "min_spec_distance": round(float(np.min(ds)), 4) if ds else None,
                       "distinct_answers": len(answers[sub]), "answer_entropy_bits": round(entropy(answers[sub]), 3)}
    orig = [h for i, (_, _, h) in enumerate(hashes) if i % 2 == 0]
    stranger = [hamming(a, b) for i, a in enumerate(orig) for b in orig[i + 1:]]
    same_sub, cross_sub = [], []
    subs = [s for i, (s, _, _) in enumerate(hashes) if i % 2 == 0]
    for i in range(len(orig)):
        for j in range(i + 1, len(orig)):
            (same_sub if subs[i] == subs[j] else cross_sub).append(hamming(orig[i], orig[j]))

    def stat(xs):
        return {"n": len(xs), "mean": round(float(np.mean(xs)), 2), "min": int(np.min(xs)), "max": int(np.max(xs))} if xs else {"n": 0}

    return {
        "n_pairs": len(pairs), "n_images": 2 * len(pairs),
        "coverage": {"domains": len({k[0] for k in cover}), "subtypes": len({k[1] for k in cover}), "tiers": len({k[2] for k in cover}),
                     "realism_presets": len({k[3] for k in cover}), "distinct_cells": len(cover),
                     "by_subtype": dict(sorted(Counter(k[1] for k in cover.elements()).items())),
                     "by_tier": dict(sorted(Counter(k[2] for k in cover.elements()).items())),
                     "by_realism": dict(sorted(Counter(k[3] for k in cover.elements()).items()))},
        "structural": struct,
        "perceptual_dhash64": {"twin_hamming": stat(twin_ham), "stranger_hamming": stat(stranger),
                               "same_subtype_hamming": stat(same_sub), "cross_subtype_hamming": stat(cross_sub),
                               "distinct_hashes": len({h for _, _, h in hashes})},
    }
