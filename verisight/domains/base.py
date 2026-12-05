"""Domain compiler contract.

A subtype is four pure functions over a JSON-serialisable *spec* (the symbolic
scene):

    build(rng, tier)  -> spec            sample a scene + its question
    mutate(spec, rng) -> (spec', text)   exactly one semantic leaf edit
    solve(spec)       -> Solution        ground truth, computed symbolically
    render(spec, ctx) -> Draft           pixels + exact entity geometry

`solve` never sees pixels and `render` never decides answers, so the ground
truth cannot be contaminated by rendering, and a third party can re-derive
every answer from the stored spec alone (`verisight verify` does exactly that).
No LLM is involved anywhere in this module tree.
"""
from __future__ import annotations

import copy
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional

from verisight.core.rng import Rng
from verisight.render.canvas import Draft

EVIDENCE_PREFIX = " For evidence_point, point at "


class Resample(Exception):
    """The sampled scene cannot satisfy a constraint; the factory logs it and draws again."""


@dataclass
class Solution:
    answer_type: str  # exact_string | numeric_tolerance | boolean | ordered_list
    expected: str
    target_entity_id: str
    hops: int = 1
    numeric_value: Optional[float] = None
    unit: Optional[str] = None
    aliases: list[str] = field(default_factory=list)
    answer_space: Optional[list[str]] = None
    tol_key: Optional[str] = None  # which Draft.tolerances entry applies (continuous reads)
    abs_tol: float = 0.0  # exact-arithmetic answers use this directly


class Subtype(ABC):
    domain: str = ""
    name: str = ""
    canvas: tuple[int, int] = (1280, 800)

    @abstractmethod
    def build(self, rng: Rng, tier: str) -> dict: ...

    @abstractmethod
    def mutate(self, spec: dict, rng: Rng) -> tuple[dict, str]: ...

    @abstractmethod
    def solve(self, spec: dict) -> Solution: ...

    @abstractmethod
    def render(self, spec: dict, ctx: "RenderContext") -> Draft: ...


class RenderContext:
    """Shared, lazily created render resources (one headless Chromium per run)."""

    def __init__(self) -> None:
        self._html = None

    @property
    def html(self):
        if self._html is None:
            from verisight.render.html import HtmlRenderer

            self._html = HtmlRenderer()
        return self._html

    def close(self) -> None:
        if self._html is not None:
            self._html.close()
            self._html = None

    def __enter__(self) -> "RenderContext":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


# --------------------------------------------------------------------------- spec helpers
def clone(spec: dict) -> dict:
    return copy.deepcopy(spec)


def spec_diff(a: Any, b: Any, path: str = "") -> list[str]:
    """Paths of differing leaves. A key present on one side only counts as one edit
    (add/remove of a whole element), as does a list whose length changed."""
    if isinstance(a, dict) and isinstance(b, dict):
        out: list[str] = []
        for k in sorted(set(a) | set(b), key=str):
            p = f"{path}/{k}"
            if k not in a or k not in b:
                out.append(p)
            else:
                out += spec_diff(a[k], b[k], p)
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [path]
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out += spec_diff(x, y, f"{path}/{i}")
        return out
    if type(a) is not type(b) and not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
        return [path]
    return [] if a == b else [path]


def edit_distance(a: dict, b: dict) -> int:
    return len(spec_diff(a, b))


def fmt_num(v: float) -> str:
    """Canonical answer string for a number: integers without a decimal point, else trimmed decimals."""
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return f"{v:.4f}".rstrip("0").rstrip(".")


# Neutral, prior-free vocabularies. Codes carry no real-world statistics a model could lean on
# (Law 4): there is no reason "Vega" should outsell "Orion".
ENTITY_NAMES = ["Vega", "Orion", "Lyra", "Draco", "Cygnus", "Hydra", "Pavo", "Corvus", "Fornax", "Carina",
                "Norma", "Volans", "Indus", "Lepus", "Mensa", "Pyxis"]
SERIES_NAMES = ["Series K", "Series M", "Series R", "Series T", "Series W", "Series Z"]
PALETTE = ["#2563eb", "#dc2626", "#059669", "#d97706", "#7c3aed", "#0891b2", "#be185d", "#4d7c0f"]
INK = "#111827"
MUTED = "#374151"
GRID = "#d1d5db"
