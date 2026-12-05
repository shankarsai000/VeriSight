"""Headless-Chromium renderer for HTML/CSS scenes (enterprise UI domain).

Geometry is never guessed: after `document.fonts.ready` every element tagged
with `data-vs-id` reports its own `getBoundingClientRect()` at
device_scale_factor=1, and that is what becomes the entity polygon.

The bundled fonts are inlined as base64 @font-face sources and the font stack
names nothing else, so no system font can leak into a render.
"""
from __future__ import annotations

import base64
import io
import json
import re

import numpy as np
from PIL import Image

from verisight.core import geometry as g
from verisight.render.canvas import FONT_FILES, Draft, EntityPx

CHROMIUM_ARGS = [
    "--font-render-hinting=none", "--disable-lcd-text", "--force-color-profile=srgb", "--hide-scrollbars",
    "--disable-gpu", "--disable-font-subpixel-positioning", "--disable-skia-runtime-opts",
]

_EXTRACT_JS = """
() => [...document.querySelectorAll('[data-vs-id]')].map(el => {
  const r = el.getBoundingClientRect();
  const cs = getComputedStyle(el);
  let n = el, bg = null;
  while (n && n.nodeType === 1) {
    const b = getComputedStyle(n).backgroundColor;
    if (b && b !== 'transparent' && !b.startsWith('rgba(0, 0, 0, 0')) { bg = b; break; }
    n = n.parentElement;
  }
  return {id: el.dataset.vsId, role: el.dataset.vsRole || 'label', kind: el.dataset.vsKind || 'text',
          value: el.dataset.vsValue === undefined ? null : el.dataset.vsValue,
          text: el.dataset.vsKind && el.dataset.vsKind !== 'text' ? null : el.textContent.trim().replace(/\\s+/g, ' '),
          x: r.left, y: r.top, w: r.width, h: r.height,
          fg: el.dataset.vsFg || cs.color, bg: el.dataset.vsBg || bg || 'rgb(255, 255, 255)',
          pad: el.dataset.vsPad === undefined ? null : parseFloat(el.dataset.vsPad)};
})
"""


def font_face_css() -> str:
    out = []
    for family, key, weight in (("Inter", "regular", 400), ("Inter", "bold", 700), ("JetBrains Mono", "mono", 400)):
        b64 = base64.b64encode(FONT_FILES[key].read_bytes()).decode()
        out.append(f"@font-face{{font-family:'{family}';font-weight:{weight};font-style:normal;"
                   f"src:url(data:font/ttf;base64,{b64}) format('truetype');}}")
    return "".join(out)


def _rgb(s: str) -> tuple[int, int, int]:
    s = s.strip()
    if s.startswith("#"):
        return int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16)
    m = re.findall(r"[\d.]+", s)
    return int(float(m[0])), int(float(m[1])), int(float(m[2]))


class HtmlRenderer:
    def __init__(self) -> None:
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=True, args=CHROMIUM_ARGS)
        self._fonts = font_face_css()

    def close(self) -> None:
        try:
            self._browser.close()
        finally:
            self._pw.stop()

    def render(self, body: str, css: str, width: int, height: int) -> Draft:
        html = (f"<!doctype html><html><head><meta charset='utf-8'><style>{self._fonts}"
                "*{box-sizing:border-box;margin:0;padding:0}"
                f"html,body{{width:{width}px;height:{height}px;overflow:hidden;"
                "font-family:'Inter';-webkit-font-smoothing:antialiased;text-rendering:geometricPrecision}"
                f"{css}</style></head><body>{body}</body></html>")
        ctx = self._browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1,
                                        color_scheme="light", reduced_motion="reduce", locale="en-US", timezone_id="UTC")
        try:
            page = ctx.new_page()
            page.set_content(html, wait_until="load")
            # @font-face sources load lazily; force all three so layout never happens with a fallback face.
            page.evaluate("() => Promise.all([...document.fonts].map(f => f.load()))"
                          ".then(() => document.fonts.ready).then(() => true)")
            missing = page.evaluate("() => ['400 14px Inter','700 14px Inter','400 14px \"JetBrains Mono\"']"
                                    ".filter(f => !document.fonts.check(f))")
            if missing:
                raise RuntimeError(f"bundled fonts failed to load in Chromium: {missing}")
            raw = page.evaluate(_EXTRACT_JS)
            png = page.screenshot(type="png", clip={"x": 0, "y": 0, "width": width, "height": height},
                                  animations="disabled", caret="hide", scale="css")
        finally:
            ctx.close()
        image = np.ascontiguousarray(np.asarray(Image.open(io.BytesIO(png)).convert("RGB")))
        if image.shape[:2] != (height, width):
            raise RuntimeError(f"screenshot {image.shape[:2]} != viewport {(height, width)}")
        ents = []
        for r in raw:
            poly = g.rect_polygon(r["x"], r["y"], r["w"], r["h"])
            ents.append(EntityPx(
                r["id"], r["role"], r["kind"], poly, r["text"], _rgb(r["fg"]), _rgb(r["bg"]),
                json.loads(r["value"]) if r["value"] is not None else None,
                g.pad_bbox_polygon(poly, r["pad"]) if r["pad"] else None,
            ))
        ids = [e.entity_id for e in ents]
        if len(ids) != len(set(ids)):
            raise RuntimeError("duplicate data-vs-id in HTML scene")
        return Draft(width, height, image, ents)
