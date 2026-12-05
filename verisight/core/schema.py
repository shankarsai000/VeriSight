"""Canonical Pydantic v2 contracts.

The blueprint's schemas are kept field-for-field; additions are marked
`# ext:` and are always optional/defaulted so blueprint-shaped JSON validates.

All stored coordinates are integers in normalized [0, 1000] space.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

Domain = Literal["charts", "topologies", "enterprise_ui", "spatial_gauges"]
Tier = Literal["easy", "medium", "hard", "adversarial"]
TIERS: tuple[str, ...] = ("easy", "medium", "hard", "adversarial")
DOMAINS: tuple[str, ...] = ("charts", "topologies", "enterprise_ui", "spatial_gauges")


class PointNorm(BaseModel):
    x: int = Field(ge=0, le=1000)
    y: int = Field(ge=0, le=1000)


class BBoxNorm(BaseModel):
    x1: int = Field(ge=0, le=1000)
    y1: int = Field(ge=0, le=1000)
    x2: int = Field(ge=0, le=1000)
    y2: int = Field(ge=0, le=1000)

    @model_validator(mode="after")
    def _ordered(self) -> "BBoxNorm":
        if self.x2 < self.x1 or self.y2 < self.y1:
            raise ValueError("bbox corners out of order")
        return self


def _check_polygon(poly: list[list[int]]) -> list[list[int]]:
    if len(poly) < 3:
        raise ValueError("polygon needs at least 3 vertices")
    for p in poly:
        if len(p) != 2 or not all(isinstance(v, int) and 0 <= v <= 1000 for v in p):
            raise ValueError(f"polygon vertex {p} outside integer [0, 1000] space")
    return poly


class VisualEntity(BaseModel):
    entity_id: str
    role: Literal["target", "distractor", "label", "axis_tick", "legend", "container"]
    label_text: Optional[str] = None
    bbox_norm: BBoxNorm
    polygon_norm: list[list[int]]  # exact under homography
    foreground_rgb: Optional[tuple[int, int, int]] = None
    background_rgb: Optional[tuple[int, int, int]] = None
    semantic_value: Optional[str | float | int | bool] = None
    kind: Literal["text", "mark", "region"] = "mark"  # ext: drives the 4.5 (text) vs 3.0 (mark) contrast bar

    @model_validator(mode="after")
    def _poly(self) -> "VisualEntity":
        _check_polygon(self.polygon_norm)
        return self


class SceneGraph(BaseModel):
    graph_id: str
    domain: Domain
    subtype: str
    canvas_width: int
    canvas_height: int
    seed: int
    difficulty_tier: Tier
    difficulty_knobs: dict[str, float | int | str]
    entities: list[VisualEntity]
    structural_edges: list[dict] = Field(default_factory=list)
    # metadata["spec"] is the symbolic source of truth: the renderer draws it and the
    # solver derives the answer from it. Nothing else decides ground truth.
    metadata: dict = Field(default_factory=dict)


class QuestionSpec(BaseModel):
    question_id: str
    prompt_text: str
    answer_type: Literal["exact_string", "numeric_tolerance", "boolean", "ordered_list"]
    expected_answer: str
    acceptable_aliases: list[str] = Field(default_factory=list)
    numeric_value: Optional[float] = None
    numeric_tolerance: Optional[float] = None
    unit: Optional[str] = None
    target_entity_id: str
    target_polygon_norm: list[list[int]]
    reasoning_hops: int = Field(ge=1)
    tolerance_basis: Optional[str] = None  # ext: how numeric_tolerance was derived
    chance_grounding: Optional[float] = None  # ext: area(target)/area(canvas) = P(random point is "grounded")
    answer_space: Optional[list[str]] = None  # ext: closed answer set when one exists (chance ceiling for the blind gate)

    @model_validator(mode="after")
    def _poly(self) -> "QuestionSpec":
        _check_polygon(self.target_polygon_norm)
        return self


class AuditReceipt(BaseModel):
    passed: bool
    checks: dict[str, bool]
    min_label_iou: float
    max_label_iou: float
    min_wcag_contrast: float
    min_target_delta_px: float
    canvas_contained: bool
    rejection_reasons: list[str] = Field(default_factory=list)
    image_sha256: str
    graph_sha256: str
    # ext: everything below
    pixel_sha256: str = ""
    auditor_version: str = ""
    attempt: int = 0
    measurements: dict = Field(default_factory=dict)
    receipt_sha256: str = ""
    hmac_sha256: Optional[str] = None


class TaskInstance(BaseModel):
    task_id: str
    pair_id: str
    twin_role: Literal["original", "counterfactual"]
    image_path: str
    scene_graph: SceneGraph
    question: QuestionSpec
    audit_receipt: AuditReceipt
    realism_applied: dict = Field(default_factory=dict)


class CounterfactualPair(BaseModel):
    pair_id: str
    domain: str
    subtype: str
    edit_description: str
    edit_distance: int = 1
    original: TaskInstance
    counterfactual: TaskInstance


class RealismConfig(BaseModel):
    """Requested photometric treatment. `preset` picks a recipe; the realised parameters
    (including the exact 3x3 H) are recorded per task in TaskInstance.realism_applied."""

    preset: Literal["clean", "phone_capture", "scan_print", "glare_jpeg", "enterprise_mix"] = "clean"
    strength: float = Field(default=1.0, ge=0.0, le=2.0)
    # Explicit overrides (used by the cliff seeker and the QA cases); None = let the preset decide.
    tilt_x_deg: Optional[float] = None
    tilt_y_deg: Optional[float] = None
    skew_deg: Optional[float] = None
    glare: Optional[float] = None
    jpeg_quality: Optional[int] = None
    downscale: Optional[float] = None


class EvalVerdict(BaseModel):
    task_id: str
    pair_id: str
    twin_role: str
    model_id: str
    parse_ok: bool
    answer_raw: Optional[str] = None
    answer_canonical: Optional[str] = None
    evidence_point: Optional[list[float]] = None
    confidence: Optional[float] = None
    aa: bool = False
    ga_strict: bool = False
    ga_margin: bool = False
    jga: bool = False
    grounding_distance_norm: Optional[float] = None
    flags: list[str] = Field(default_factory=list)
