import math

import numpy as np
import pytest
from pydantic import ValidationError

from verisight.core import geometry as g
from verisight.core import provenance as prov
from verisight.core.rng import Rng, derive_seed
from verisight.core.schema import BBoxNorm, PointNorm, VisualEntity


# ------------------------------------------------------------ normalized space
def test_px_norm_corners_and_clip():
    assert g.px_to_norm(0, 0, 1280, 800) == (0, 0)
    assert g.px_to_norm(1280, 800, 1280, 800) == (1000, 1000)
    assert g.px_to_norm(640, 400, 1280, 800) == (500, 500)
    assert g.px_to_norm(-50, 9999, 1280, 800) == (0, 1000)


@pytest.mark.parametrize("w,h", [(1280, 800), (1000, 1000), (1440, 900), (733, 419)])
def test_px_norm_roundtrip_within_half_unit(w, h):
    for x_px, y_px in [(1.3, 2.9), (w / 3, h / 7), (w - 0.5, h - 0.5)]:
        xn, yn = g.px_to_norm(x_px, y_px, w, h)
        xb, yb = g.norm_to_px(xn, yn, w, h)
        assert abs(xb - x_px) <= 0.5 * w / 1000 + 1e-9
        assert abs(yb - y_px) <= 0.5 * h / 1000 + 1e-9


# ------------------------------------------------------------ polygons
SQUARE = [[0, 0], [10, 0], [10, 10], [0, 10]]
DIAMOND = [[50, 0], [100, 50], [50, 100], [0, 50]]


def test_point_in_polygon_basic_and_boundary():
    assert g.point_in_polygon(5, 5, SQUARE)
    assert not g.point_in_polygon(15, 5, SQUARE)
    assert g.point_in_polygon(0, 5, SQUARE)  # on edge
    assert g.point_in_polygon(10, 10, SQUARE)  # on vertex
    assert not g.point_in_polygon(10.01, 10, SQUARE)


def test_point_in_polygon_beats_naive_aabb():
    # TC-16: inside the diamond's bounding box corner but outside the diamond itself.
    x1, y1, x2, y2 = g.bbox_of(DIAMOND)
    px, py = 8, 8
    assert x1 <= px <= x2 and y1 <= py <= y2
    assert not g.point_in_polygon(px, py, DIAMOND)
    assert g.point_in_polygon(50, 50, DIAMOND)


def test_point_in_concave_polygon():
    L = [[0, 0], [10, 0], [10, 4], [4, 4], [4, 10], [0, 10]]
    assert g.point_in_polygon(2, 8, L)
    assert not g.point_in_polygon(8, 8, L)


def test_area_centroid_distance():
    assert g.polygon_area(SQUARE) == pytest.approx(100)
    assert g.polygon_area(list(reversed(SQUARE))) == pytest.approx(100)
    assert g.centroid(SQUARE) == pytest.approx((5, 5))
    assert g.point_polygon_distance(5, 5, SQUARE) == 0
    assert g.point_polygon_distance(13, 5, SQUARE) == pytest.approx(3)
    assert g.point_polygon_distance(13, 14, SQUARE) == pytest.approx(5)


def test_iou():
    assert g.bbox_iou([0, 0, 10, 10], [0, 0, 10, 10]) == pytest.approx(1)
    assert g.bbox_iou([0, 0, 10, 10], [10, 0, 20, 10]) == 0  # touching edges do not overlap
    assert g.bbox_iou([0, 0, 10, 10], [5, 0, 15, 10]) == pytest.approx(50 / 150)
    shifted = [[5, 0], [15, 0], [15, 10], [5, 10]]
    assert g.convex_polygon_iou(SQUARE, shifted) == pytest.approx(50 / 150)
    assert g.convex_polygon_iou(SQUARE, list(reversed(shifted))) == pytest.approx(50 / 150)
    assert g.convex_polygon_iou(SQUARE, [[20, 20], [30, 20], [30, 30], [20, 30]]) == 0


def test_convex_hull_and_thick_segment():
    hull = g.convex_hull([[0, 0], [10, 0], [5, 5], [10, 10], [0, 10], [5, 1]])
    assert g.polygon_area(hull) == pytest.approx(100)
    seg = g.thick_segment_polygon([0, 0], [10, 0], 4)
    assert g.polygon_area(seg) == pytest.approx(40)
    assert g.point_in_polygon(5, 1.9, seg) and not g.point_in_polygon(5, 2.1, seg)


# ------------------------------------------------------------ homography
def test_homography_from_points_exact_and_roundtrip():
    src = [[0, 0], [1280, 0], [1280, 800], [0, 800]]
    dst = [[60, 40], [1200, 90], [1150, 760], [110, 700]]
    H = g.homography_from_points(src, dst)
    assert np.allclose(g.apply_homography(H, src), dst, atol=1e-8)
    pts = [[123.4, 456.7], [640, 400], [1000, 10]]
    back = g.apply_homography(np.linalg.inv(H), g.apply_homography(H, pts))
    assert np.allclose(back, pts, atol=1e-7)


def test_apply_homography_matches_opencv():
    cv2 = pytest.importorskip("cv2")
    H = g.fit_h_to_canvas(g.tilt_h(14, -18, 1280, 800), 1280, 800, 24)
    pts = np.array([[[10.0, 20.0]], [[640.0, 400.0]], [[1270.0, 790.0]]])
    want = cv2.perspectiveTransform(pts, H).reshape(-1, 2)
    assert np.allclose(g.apply_homography(H, pts.reshape(-1, 2)), want, atol=1e-8)


def test_tilt_and_fit_keep_page_inside_canvas():
    w, h = 1280, 800
    for tx, ty in [(18, 18), (-18, 12), (0, 0), (25, -25)]:
        H = g.fit_h_to_canvas(g.tilt_h(tx, ty, w, h), w, h, 20)
        x1, y1, x2, y2 = g.bbox_of(g.apply_homography(H, [[0, 0], [w, 0], [w, h], [0, h]]))
        assert x1 >= 20 - 1e-6 and y1 >= 20 - 1e-6 and x2 <= w - 20 + 1e-6 and y2 <= h - 20 + 1e-6
    assert np.allclose(g.tilt_h(0, 0, w, h), np.eye(3), atol=1e-9)


def test_rotation_h_fixes_centre():
    H = g.rotation_h(4.5, 640, 400)
    assert np.allclose(g.apply_homography(H, [[640, 400]]), [[640, 400]])
    (x, y), = g.apply_homography(H, [[740, 400]])
    assert math.hypot(x - 640, y - 400) == pytest.approx(100)


def test_homography_preserves_containment():
    # A point inside a polygon stays inside the warped polygon (H is a bijection on the page).
    H = g.fit_h_to_canvas(g.tilt_h(18, 18, 1280, 800), 1280, 800, 20)
    poly = g.rect_polygon(300, 200, 80, 240)
    inside, outside = [340, 320], [390, 320]
    wp = g.apply_homography(H, poly)
    (ix, iy), (ox, oy) = g.apply_homography(H, [inside, outside])
    assert g.point_in_polygon(ix, iy, wp) and not g.point_in_polygon(ox, oy, wp)


def test_degenerate_homography_raises():
    H = np.array([[1, 0, 0], [0, 1, 0], [1, 0, 0]], dtype=float)
    with pytest.raises(ValueError):
        g.apply_homography(H, [[0, 5]])


# ------------------------------------------------------------ schema
def test_schema_bounds():
    PointNorm(x=0, y=1000)
    with pytest.raises(ValidationError):
        PointNorm(x=1001, y=0)
    with pytest.raises(ValidationError):
        BBoxNorm(x1=10, y1=0, x2=5, y2=5)
    ok = dict(entity_id="e", role="target", bbox_norm=dict(x1=0, y1=0, x2=10, y2=10))
    VisualEntity(**ok, polygon_norm=[[0, 0], [10, 0], [10, 10]])
    with pytest.raises(ValidationError):
        VisualEntity(**ok, polygon_norm=[[0, 0], [10, 0], [10, 1400]])
    with pytest.raises(ValidationError):
        VisualEntity(**ok, polygon_norm=[[0, 0], [10, 0]])


# ------------------------------------------------------------ rng + provenance
def test_rng_deterministic_and_stream_isolated():
    a, b = Rng(42, "charts", 0), Rng(42, "charts", 0)
    assert [a.randint(0, 10**9) for _ in range(20)] == [b.randint(0, 10**9) for _ in range(20)]
    assert Rng(42, "charts", 0).randint(0, 10**9) != Rng(42, "charts", 1).randint(0, 10**9)
    assert Rng(42, "x").child("y").randint(0, 10**9) == Rng(42, "x", "y").randint(0, 10**9)
    assert derive_seed(42, "a", "b") != derive_seed(42, "ab")
    # Golden value: guards against an accidental change of the derivation scheme.
    assert derive_seed(42, "charts", 0) == int.from_bytes(
        __import__("hashlib").sha256(b"42\x1fcharts\x1f0").digest()[:8], "big"
    )
    r = Rng(7)
    xs = list(range(10))
    assert sorted(r.shuffled(xs)) == xs and len(set(r.sample(xs, 4))) == 4
    assert all(0.5 <= Rng(1, i).uniform(0.5, 1.5) <= 1.5 for i in range(50))


def test_canonical_json_and_seal(monkeypatch):
    monkeypatch.delenv("VERISIGHT_SIGNING_KEY", raising=False)
    assert prov.canonical_json({"b": 1, "a": [1.5, "é"]}) == '{"a":[1.5,"é"],"b":1}'
    assert prov.sha256_json({"a": 1, "b": 2}) == prov.sha256_json({"b": 2, "a": 1})
    sealed = prov.seal({"passed": True, "n": 3})
    assert prov.verify_seal(sealed)
    assert not prov.verify_seal(dict(sealed, n=4))
    monkeypatch.setenv("VERISIGHT_SIGNING_KEY", "k1")
    signed = prov.seal({"passed": True})
    assert signed["hmac_sha256"] and prov.verify_seal(signed)
    monkeypatch.setenv("VERISIGHT_SIGNING_KEY", "k2")
    assert not prov.verify_seal(signed)


def test_merkle_root_order_sensitive():
    hs = [prov.sha256_bytes(bytes([i])) for i in range(5)]
    assert prov.merkle_root(hs) == prov.merkle_root(list(hs))
    assert prov.merkle_root(hs) != prov.merkle_root(hs[::-1])
    assert prov.merkle_root(hs[:1]) == hs[0]


def test_pixel_hash_shape_sensitive():
    a = np.zeros((2, 6, 3), np.uint8)
    assert prov.sha256_pixels(a) != prov.sha256_pixels(a.reshape(6, 2, 3))
