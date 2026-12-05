"""Geometry contracts: pixel <-> normalized [0, 1000] space, polygons, homography.

Conventions
- Pixel space: origin top-left, x right, y down, floats.
- Normalized space: integers in [0, 1000] on both axes, independent of canvas size.
- Polygons are lists of [x, y] vertices (closed implicitly).
- A homography is a 3x3 float64 matrix acting on column vectors [x, y, 1]^T.
"""
from __future__ import annotations

import math
from typing import Iterable, Sequence

import numpy as np

NORM = 1000
Point = Sequence[float]
Polygon = Sequence[Point]


# ---------------------------------------------------------------- normalized space
def px_to_norm(x_px: float, y_px: float, w: int, h: int) -> tuple[int, int]:
    xn = int(min(max(round(NORM * x_px / w), 0), NORM))
    yn = int(min(max(round(NORM * y_px / h), 0), NORM))
    return xn, yn


def norm_to_px(x_n: float, y_n: float, w: int, h: int) -> tuple[float, float]:
    return x_n * w / NORM, y_n * h / NORM


def polygon_px_to_norm(poly: Polygon, w: int, h: int) -> list[list[int]]:
    return [list(px_to_norm(x, y, w, h)) for x, y in poly]


def polygon_norm_to_px(poly: Polygon, w: int, h: int) -> list[list[float]]:
    return [list(norm_to_px(x, y, w, h)) for x, y in poly]


# ---------------------------------------------------------------- polygons
def rect_polygon(x: float, y: float, w: float, h: float) -> list[list[float]]:
    return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]


def circle_polygon(cx: float, cy: float, r: float, n: int = 48) -> list[list[float]]:
    return [[cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)] for i in range(n)]


def bbox_of(poly: Polygon) -> tuple[float, float, float, float]:
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def pad_bbox_polygon(poly: Polygon, pad: float) -> list[list[float]]:
    x1, y1, x2, y2 = bbox_of(poly)
    return rect_polygon(x1 - pad, y1 - pad, (x2 - x1) + 2 * pad, (y2 - y1) + 2 * pad)


def polygon_area(poly: Polygon) -> float:
    s = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def centroid(poly: Polygon) -> tuple[float, float]:
    a = cx = cy = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        cross = x1 * y2 - x2 * y1
        a += cross
        cx += (x1 + x2) * cross
        cy += (y1 + y2) * cross
    if abs(a) < 1e-12:
        return sum(p[0] for p in poly) / n, sum(p[1] for p in poly) / n
    return cx / (3 * a), cy / (3 * a)


def _on_segment(px: float, py: float, a: Point, b: Point, eps: float = 1e-9) -> bool:
    cross = (b[0] - a[0]) * (py - a[1]) - (b[1] - a[1]) * (px - a[0])
    if abs(cross) > eps * max(1.0, abs(b[0] - a[0]) + abs(b[1] - a[1])):
        return False
    return (min(a[0], b[0]) - eps <= px <= max(a[0], b[0]) + eps) and (
        min(a[1], b[1]) - eps <= py <= max(a[1], b[1]) + eps
    )


def point_in_polygon(x: float, y: float, poly: Polygon) -> bool:
    """Ray casting; points exactly on an edge or vertex count as inside."""
    n = len(poly)
    if n < 3:
        return False
    inside = False
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        if _on_segment(x, y, a, b):
            return True
        if (a[1] > y) != (b[1] > y):
            x_cross = a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if x < x_cross:
                inside = not inside
    return inside


def point_segment_distance(px: float, py: float, a: Point, b: Point) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    if L2 == 0:
        return math.hypot(px - a[0], py - a[1])
    t = max(0.0, min(1.0, ((px - a[0]) * dx + (py - a[1]) * dy) / L2))
    return math.hypot(px - (a[0] + t * dx), py - (a[1] + t * dy))


def point_polygon_distance(x: float, y: float, poly: Polygon) -> float:
    """0 if inside (or on the border), else the distance to the nearest edge."""
    if point_in_polygon(x, y, poly):
        return 0.0
    n = len(poly)
    return min(point_segment_distance(x, y, poly[i], poly[(i + 1) % n]) for i in range(n))


def bbox_iou(a: Sequence[float], b: Sequence[float]) -> float:
    """IoU of two [x1, y1, x2, y2] boxes."""
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    if inter <= 0:
        return 0.0
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def _signed_area(poly: Polygon) -> float:
    return sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1] for i in range(len(poly))) / 2


def convex_clip(subject: Polygon, clip: Polygon) -> list[list[float]]:
    """Sutherland-Hodgman: intersection of `subject` with a *convex* `clip` polygon."""
    out = [list(p) for p in subject]
    cl = [list(p) for p in clip]
    if _signed_area(cl) < 0:
        cl.reverse()
    for i in range(len(cl)):
        a, b = cl[i], cl[(i + 1) % len(cl)]
        inp, out = out, []
        if not inp:
            break

        def side(p: Point) -> float:
            return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])

        for j in range(len(inp)):
            cur, prev = inp[j], inp[j - 1]
            sc, sp = side(cur), side(prev)
            if sc >= 0:
                if sp < 0:
                    t = sp / (sp - sc)
                    out.append([prev[0] + t * (cur[0] - prev[0]), prev[1] + t * (cur[1] - prev[1])])
                out.append(cur)
            elif sp >= 0:
                t = sp / (sp - sc)
                out.append([prev[0] + t * (cur[0] - prev[0]), prev[1] + t * (cur[1] - prev[1])])
    return out


def convex_polygon_iou(a: Polygon, b: Polygon) -> float:
    inter_poly = convex_clip(a, b)
    inter = polygon_area(inter_poly) if len(inter_poly) >= 3 else 0.0
    if inter <= 1e-9:
        return 0.0
    union = polygon_area(a) + polygon_area(b) - inter
    return inter / union if union > 0 else 0.0


def convex_hull(points: Iterable[Point]) -> list[list[float]]:
    pts = sorted({(float(p[0]), float(p[1])) for p in points})
    if len(pts) <= 2:
        return [list(p) for p in pts]

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return [list(p) for p in lower[:-1] + upper[:-1]]


def thick_segment_polygon(a: Point, b: Point, width: float) -> list[list[float]]:
    """Rectangle of the given width centred on segment a-b (evidence region for thin marks)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / L * width / 2, dx / L * width / 2
    return [[a[0] + nx, a[1] + ny], [b[0] + nx, b[1] + ny], [b[0] - nx, b[1] - ny], [a[0] - nx, a[1] - ny]]


# ---------------------------------------------------------------- homography
def identity_h() -> np.ndarray:
    return np.eye(3, dtype=np.float64)


def apply_homography(H: np.ndarray, pts: Polygon) -> list[list[float]]:
    """p' = H [x, y, 1]^T, then perspective divide. Exactly what cv2.warpPerspective does to pixels."""
    arr = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
    hom = np.hstack([arr, np.ones((len(arr), 1))]) @ np.asarray(H, dtype=np.float64).T
    w = hom[:, 2:3]
    if np.any(np.abs(w) < 1e-12):
        raise ValueError("homography sends a point to infinity")
    return (hom[:, :2] / w).tolist()


def homography_from_points(src: Polygon, dst: Polygon) -> np.ndarray:
    """Exact 4-point DLT solve (h33 = 1). src/dst: four [x, y] correspondences."""
    if len(src) != 4 or len(dst) != 4:
        raise ValueError("need exactly 4 correspondences")
    A, b = [], []
    for (x, y), (u, v) in zip(src, dst):
        A.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        A.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        b += [u, v]
    h = np.linalg.solve(np.asarray(A, dtype=np.float64), np.asarray(b, dtype=np.float64))
    return np.append(h, 1.0).reshape(3, 3)


def rotation_h(deg: float, cx: float, cy: float) -> np.ndarray:
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    return np.array([[c, -s, cx - c * cx + s * cy], [s, c, cy - s * cx - c * cy], [0, 0, 1]], dtype=np.float64)


def tilt_h(tilt_x_deg: float, tilt_y_deg: float, w: int, h: int, focal_factor: float = 1.6) -> np.ndarray:
    """Pinhole-camera view of the flat w*h page rotated about its X and Y axes.

    The page is centred at the origin on the z=0 plane, rotated, pushed back by
    the focal length and projected. Returns the pixel->pixel homography.
    """
    f = focal_factor * max(w, h)
    ax, ay = math.radians(tilt_x_deg), math.radians(tilt_y_deg)
    Rx = np.array([[1, 0, 0], [0, math.cos(ax), -math.sin(ax)], [0, math.sin(ax), math.cos(ax)]])
    Ry = np.array([[math.cos(ay), 0, math.sin(ay)], [0, 1, 0], [-math.sin(ay), 0, math.cos(ay)]])
    R = Ry @ Rx
    to_centre = np.array([[1, 0, -w / 2], [0, 1, -h / 2], [0, 0, 1]], dtype=np.float64)
    # A plane point (x, y, 0) maps to R[:, :2] @ (x, y) + (0, 0, f); project with focal f.
    M = np.column_stack([R[:, 0], R[:, 1], np.array([0.0, 0.0, f])])
    K = np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1]], dtype=np.float64)
    H = K @ M @ to_centre
    return H / H[2, 2]


def fit_h_to_canvas(H: np.ndarray, w: int, h: int, margin: float) -> np.ndarray:
    """Compose H with a uniform scale + translation so the warped page lies inside the canvas with `margin` px."""
    corners = apply_homography(H, [[0, 0], [w, 0], [w, h], [0, h]])
    x1, y1, x2, y2 = bbox_of(corners)
    s = min((w - 2 * margin) / (x2 - x1), (h - 2 * margin) / (y2 - y1), 1.0)
    tx = (w - s * (x2 - x1)) / 2 - s * x1
    ty = (h - s * (y2 - y1)) / 2 - s * y1
    S = np.array([[s, 0, tx], [0, s, ty], [0, 0, 1]], dtype=np.float64)
    out = S @ H
    return out / out[2, 2]
