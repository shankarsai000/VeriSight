"""Sim-to-real photometric realism with exact geometry (Law 6).

Every treatment is split into
  - one 3x3 homography H (camera tilt + scan skew + fit-to-canvas), applied to
    pixels with cv2.warpPerspective and to every polygon with the same matrix;
  - photometric-only steps (glare, resolution loss, sensor noise, JPEG) that do
    not move geometry.

`resolve` turns a RealismConfig into concrete, JSON-serialisable parameters
(recorded per task), `apply` renders them, `project` maps polygons.
Twins always share one resolved parameter set, so realism can never be the
thing that distinguishes I from I'.
"""
from __future__ import annotations

import io

import cv2
import numpy as np
from PIL import Image

from verisight.core import geometry as g
from verisight.core.rng import Rng
from verisight.core.schema import RealismConfig

DESKS = [[58, 52, 46], [34, 38, 46], [92, 84, 72], [24, 24, 28]]
MIX = ["clean", "clean", "phone_capture", "scan_print", "glare_jpeg"]


def _signed(rng: Rng, lo: float, hi: float) -> float:
    return rng.uniform(lo, hi, 2) * rng.choice([-1, 1])


def resolve(cfg: RealismConfig, rng: Rng, w: int, h: int) -> dict:
    preset = cfg.preset if cfg.preset != "enterprise_mix" else rng.choice(MIX)
    k = cfg.strength
    p = {"preset": preset, "requested": cfg.preset, "tilt_x_deg": 0.0, "tilt_y_deg": 0.0, "skew_deg": 0.0, "glare": None,
         "jpeg_quality": None, "downscale": None, "noise_sigma": 0.0, "noise_seed": rng.randint(0, 2 ** 31 - 1),
         "desk_rgb": rng.choice(DESKS)}
    glare_strength = 0.0
    if preset == "phone_capture":
        p.update(tilt_x_deg=_signed(rng, 5 * k, 14 * k), tilt_y_deg=_signed(rng, 5 * k, 14 * k), skew_deg=_signed(rng, 0.3, 2.0 * k),
                 jpeg_quality=72, noise_sigma=1.5)
        glare_strength = 0.30 * k
    elif preset == "scan_print":
        p.update(skew_deg=_signed(rng, 1.5 * k, 4.5 * k), jpeg_quality=58, downscale=0.88, noise_sigma=2.5, desk_rgb=[236, 234, 228])
    elif preset == "glare_jpeg":
        p.update(jpeg_quality=42, downscale=0.78, noise_sigma=1.0)
        glare_strength = 0.42 * k
    for key in ("tilt_x_deg", "tilt_y_deg", "skew_deg", "jpeg_quality", "downscale"):
        if getattr(cfg, key) is not None:
            p[key] = getattr(cfg, key)
    if cfg.glare is not None:
        glare_strength = cfg.glare
    if glare_strength > 0:
        p["glare"] = {"x": rng.uniform(0.15, 0.85, 3), "y": rng.uniform(0.15, 0.85, 3), "radius": rng.uniform(0.16, 0.30, 3),
                      "strength": round(min(glare_strength, 0.85), 3)}
    H = g.identity_h()
    if p["skew_deg"]:
        H = g.rotation_h(p["skew_deg"], w / 2, h / 2) @ H
    if p["tilt_x_deg"] or p["tilt_y_deg"]:
        H = g.tilt_h(p["tilt_x_deg"], p["tilt_y_deg"], w, h) @ H
    if p["skew_deg"] or p["tilt_x_deg"] or p["tilt_y_deg"]:
        H = g.fit_h_to_canvas(H, w, h, margin=14)
    p["H"] = [[round(float(v), 12) for v in row] for row in H]
    return p


def homography(params: dict) -> np.ndarray:
    return np.asarray(params["H"], dtype=np.float64)


def is_identity(params: dict) -> bool:
    return bool(np.allclose(homography(params), np.eye(3), atol=1e-12))


def project(poly, params: dict) -> list[list[float]]:
    """Map a clean-pixel polygon into the final image with the same H the pixels went through."""
    return g.apply_homography(homography(params), poly)


def apply(image: np.ndarray, params: dict) -> np.ndarray:
    h, w = image.shape[:2]
    out = image
    if not is_identity(params):
        out = cv2.warpPerspective(out, homography(params), (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                                  borderValue=tuple(int(c) for c in params["desk_rgb"]))
    gl = params.get("glare")
    if gl:
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        d2 = (xx - gl["x"] * w) ** 2 + (yy - gl["y"] * h) ** 2
        a = (gl["strength"] * np.exp(-d2 / (2 * (gl["radius"] * max(w, h)) ** 2)))[..., None]
        out = out.astype(np.float32) * (1 - a) + 255.0 * a
        out = np.clip(np.rint(out), 0, 255).astype(np.uint8)
    if params.get("downscale"):
        s = params["downscale"]
        small = cv2.resize(out, (max(1, int(round(w * s))), max(1, int(round(h * s)))), interpolation=cv2.INTER_AREA)
        out = cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)
    if params.get("noise_sigma"):
        # Integer noise from PCG64 (no libm in the loop) keeps the raster reproducible across platforms.
        gen = np.random.Generator(np.random.PCG64(params["noise_seed"]))
        tri = gen.integers(-128, 129, size=out.shape, dtype=np.int16) + gen.integers(-128, 129, size=out.shape, dtype=np.int16)
        noise = (tri.astype(np.float32) / 104.5) * params["noise_sigma"]  # triangular(+-256) has sigma ~104.5
        out = np.clip(np.rint(out.astype(np.float32) + noise), 0, 255).astype(np.uint8)
    if params.get("jpeg_quality"):
        buf = io.BytesIO()
        Image.fromarray(out).save(buf, format="JPEG", quality=int(params["jpeg_quality"]), subsampling=2, optimize=False)
        out = np.asarray(Image.open(io.BytesIO(buf.getvalue())).convert("RGB"))
    return np.ascontiguousarray(out)
