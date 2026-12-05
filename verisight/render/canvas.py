"""Pixel-exact drawing surface on Matplotlib/Agg.

Design rule: domains never use Matplotlib's high-level plotting. They lay out
every mark themselves in pixel coordinates and draw it as a polygon, polyline
or text run. Geometry is therefore *known by construction* rather than
reverse-engineered from a plotting library, and the only measured quantity is
text extent (taken from the same FreeType rasteriser that draws the glyphs).

Matplotlib wheels bundle their own FreeType, so with the bundled .ttf files the
raster is identical on Windows, macOS and Linux for a pinned Matplotlib.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence

import matplotlib

matplotlib.use("Agg")
import numpy as np  # noqa: E402
from matplotlib import font_manager as fm  # noqa: E402
from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Polygon as MplPolygon  # noqa: E402

from verisight.core import geometry as g  # noqa: E402

FONT_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts"
FONT_FILES = {
    "regular": FONT_DIR / "Inter-Regular.ttf",
    "bold": FONT_DIR / "Inter-Bold.ttf",
    "mono": FONT_DIR / "JetBrainsMono-Regular.ttf",
}
DPI = 100
_RC = {
    "text.hinting": "force_autohint",
    "text.hinting_factor": 8,
    "text.antialiased": True,
    "lines.antialiased": True,
    "patch.antialiased": True,
    "path.simplify": False,
    "path.snap": True,
    "lines.scale_dashes": False,
    "font.family": "sans-serif",
}
_fonts: dict[str, fm.FontProperties] = {}


def font(weight: str) -> fm.FontProperties:
    """Bundled font, registered explicitly with font_manager (never a system fallback)."""
    if weight not in _fonts:
        path = FONT_FILES[weight]
        if not path.exists():
            raise FileNotFoundError(f"bundled font missing: {path} (run scripts/setup_fonts.py)")
        fm.fontManager.addfont(str(path))
        _fonts[weight] = fm.FontProperties(fname=str(path))
    return _fonts[weight]


def hex_rgb(c: str | Sequence[int]) -> tuple[int, int, int]:
    if not isinstance(c, str):
        return int(c[0]), int(c[1]), int(c[2])
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def _mpl(c: str | Sequence[int] | None):
    if c is None:
        return "none"
    r, gg, b = hex_rgb(c)
    return (r / 255, gg / 255, b / 255)


class Canvas:
    def __init__(self, width: int, height: int, bg: str = "#ffffff"):
        self.w, self.h, self.bg = width, height, bg
        with matplotlib.rc_context(_RC):
            self.fig = Figure(figsize=(width / DPI, height / DPI), dpi=DPI, facecolor=_mpl(bg))
            self._agg = FigureCanvasAgg(self.fig)
            self.ax = self.fig.add_axes([0, 0, 1, 1])
            self.ax.set_xlim(0, width)
            self.ax.set_ylim(height, 0)
            self.ax.axis("off")
        self._z = 0.0

    def _next_z(self, z: Optional[float]) -> float:
        self._z += 0.001
        return (z if z is not None else 1.0) + self._z

    # ---- filled shapes
    def polygon(self, pts, fill=None, stroke=None, lw: float = 1.0, z: Optional[float] = None, alpha: float = 1.0):
        self.ax.add_patch(
            MplPolygon(
                np.asarray(pts, dtype=float), closed=True, facecolor=_mpl(fill), edgecolor=_mpl(stroke),
                linewidth=(lw * 72 / DPI) if stroke else 0, zorder=self._next_z(z), alpha=alpha, joinstyle="miter",
            )
        )
        return [list(map(float, p)) for p in pts]

    def rect(self, x, y, w, h, fill=None, stroke=None, lw=1.0, radius: float = 0.0, z=None, alpha=1.0):
        pts = rounded_rect_points(x, y, w, h, radius) if radius > 0 else g.rect_polygon(x, y, w, h)
        self.polygon(pts, fill, stroke, lw, z, alpha)
        return g.rect_polygon(x, y, w, h)

    def circle(self, cx, cy, r, fill=None, stroke=None, lw=1.0, z=None, n: int = 64):
        return self.polygon(g.circle_polygon(cx, cy, r, n), fill, stroke, lw, z)

    def ring_segment(self, cx, cy, r_in, r_out, a0_deg, a1_deg, fill, z=None, step: float = 1.0):
        """Annular sector between two screen angles (degrees, clockwise from +x because y points down)."""
        n = max(2, int(abs(a1_deg - a0_deg) / step) + 1)
        angs = [math.radians(a0_deg + (a1_deg - a0_deg) * i / (n - 1)) for i in range(n)]
        outer = [[cx + r_out * math.cos(a), cy + r_out * math.sin(a)] for a in angs]
        inner = [[cx + r_in * math.cos(a), cy + r_in * math.sin(a)] for a in reversed(angs)]
        return self.polygon(outer + inner, fill, None, 0, z)

    # ---- strokes
    def line(self, pts, color="#000000", lw: float = 1.5, dash: Optional[Sequence[float]] = None, z=None, cap="butt"):
        arr = np.asarray(pts, dtype=float)
        with matplotlib.rc_context(_RC):
            ln = Line2D(
                arr[:, 0], arr[:, 1], color=_mpl(color), linewidth=lw * 72 / DPI, zorder=self._next_z(z),
                solid_capstyle=cap, solid_joinstyle="miter", dash_capstyle="butt",
            )
            if dash:  # dash lengths are given in px
                ln.set_dashes([d * 72 / DPI for d in dash])
        self.ax.add_line(ln)

    def arrow(self, a, b, color="#000000", lw: float = 1.5, head: float = 9.0, z=None):
        """Straight segment a->b with a filled triangular head at b."""
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dy) or 1.0
        ux, uy = dx / L, dy / L
        base = [b[0] - ux * head, b[1] - uy * head]
        self.line([a, base], color, lw, z=z)
        self.polygon(
            [b, [base[0] - uy * head * 0.45, base[1] + ux * head * 0.45], [base[0] + uy * head * 0.45, base[1] - ux * head * 0.45]],
            fill=color, z=z,
        )

    # ---- text
    def text(self, x, y, s: str, size: float = 13, color="#111111", weight: str = "regular",
             ha: str = "left", va: str = "top", rotation: float = 0, z=None) -> tuple[float, float, float, float]:
        """Draw text (size in px) and return its measured ink-extent box (x1, y1, x2, y2) in pixels."""
        with matplotlib.rc_context(_RC):
            t = self.ax.text(
                x, y, s, fontsize=size * 72 / DPI, color=_mpl(color), fontproperties=font(weight),
                ha=ha, va=va, rotation=rotation, zorder=self._next_z(3.0 if z is None else z),
            )
            bb = t.get_window_extent(self._agg.get_renderer())
        return (bb.x0, self.h - bb.y1, bb.x1, self.h - bb.y0)

    def measure(self, s: str, size: float = 13, weight: str = "regular") -> tuple[float, float]:
        with matplotlib.rc_context(_RC):
            t = self.ax.text(0, 0, s, fontsize=size * 72 / DPI, fontproperties=font(weight))
            bb = t.get_window_extent(self._agg.get_renderer())
            t.remove()
        return bb.width, bb.height

    # ---- output
    def render(self) -> np.ndarray:
        with matplotlib.rc_context(_RC):
            self._agg.draw()
            rgba = np.asarray(self._agg.buffer_rgba())
        if rgba.shape[:2] != (self.h, self.w):
            raise RuntimeError(f"raster {rgba.shape[:2]} != canvas {(self.h, self.w)}")
        return np.ascontiguousarray(rgba[:, :, :3]).copy()


def rounded_rect_points(x, y, w, h, r, n: int = 6) -> list[list[float]]:
    r = min(r, w / 2, h / 2)
    pts: list[list[float]] = []
    for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
        for i in range(n + 1):
            a = math.radians(a0 + 90 * i / n)
            pts.append([cx + r * math.cos(a), cy + r * math.sin(a)])
    return pts


# --------------------------------------------------------------------------- scene registry
@dataclass
class EntityPx:
    entity_id: str
    role: str
    kind: str  # text | mark | region
    polygon: list[list[float]]
    label_text: Optional[str] = None
    fg: Optional[tuple[int, int, int]] = None
    bg: Optional[tuple[int, int, int]] = None
    value: object = None
    # Evidence region used for grounding when the mark itself is too thin/small to point at fairly
    # (needles, wires, point markers). Defaults to the mark polygon.
    evidence: Optional[list[list[float]]] = None


@dataclass
class Draft:
    """Renderer output in *clean pixel space*, before realism and normalisation."""

    width: int
    height: int
    image: np.ndarray
    entities: list[EntityPx]
    edges: list[dict] = field(default_factory=list)
    # Discriminability obligations checked by the auditor: {"kind", "a", "b"} entity-id pairs.
    discrim: list[dict] = field(default_factory=list)
    # Reading tolerances the renderer derived from its pixel scale: key -> (tolerance, basis text).
    tolerances: dict[str, tuple[float, str]] = field(default_factory=dict)

    def entity(self, entity_id: str) -> EntityPx:
        for e in self.entities:
            if e.entity_id == entity_id:
                return e
        raise KeyError(entity_id)


class Scene:
    """Canvas + entity registry. Every registered entity is something the auditor will inspect."""

    def __init__(self, width: int, height: int, bg: str = "#ffffff"):
        self.cv = Canvas(width, height, bg)
        self.bg = bg
        self.entities: list[EntityPx] = []
        self.edges: list[dict] = []
        self.discrim: list[dict] = []
        self.tolerances: dict[str, tuple[float, str]] = {}
        self._ids: set[str] = set()

    def add(self, entity_id, role, kind, polygon, label_text=None, fg=None, bg=None, value=None, evidence=None) -> EntityPx:
        if entity_id in self._ids:
            raise ValueError(f"duplicate entity id {entity_id}")
        self._ids.add(entity_id)
        e = EntityPx(entity_id, role, kind, [list(map(float, p)) for p in polygon], label_text,
                     hex_rgb(fg) if fg is not None else None, hex_rgb(bg if bg is not None else self.bg), value,
                     [list(map(float, p)) for p in evidence] if evidence else None)
        self.entities.append(e)
        return e

    def label(self, entity_id, x, y, s, role="label", size=13, color="#111111", weight="regular",
              ha="left", va="top", rotation=0, bg=None, value=None, z=None) -> tuple[float, float, float, float]:
        """Draw text and register it as an audited label."""
        box = self.cv.text(x, y, s, size, color, weight, ha, va, rotation, z)
        self.add(entity_id, role, "text", g.rect_polygon(box[0], box[1], box[2] - box[0], box[3] - box[1]),
                 label_text=s, fg=color, bg=bg, value=value)
        return box

    def need_delta(self, kind: str, a: str, b: str) -> None:
        self.discrim.append({"kind": kind, "a": a, "b": b})

    def finish(self) -> Draft:
        return Draft(self.cv.w, self.cv.h, self.cv.render(), self.entities, self.edges, self.discrim, self.tolerances)
