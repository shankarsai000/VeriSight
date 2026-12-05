"""Dev tool: screenshot a local HTML page (or part of it) with the bundled headless Chromium.

    python scripts/shoot.py page.html out.png [width] [height] [scroll_y]
"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright


def main() -> None:
    src, out = Path(sys.argv[1]).resolve(), sys.argv[2]
    w = int(sys.argv[3]) if len(sys.argv) > 3 else 1500
    h = int(sys.argv[4]) if len(sys.argv) > 4 else 1400
    y = int(sys.argv[5]) if len(sys.argv) > 5 else 0
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        page = b.new_page(viewport={"width": w, "height": h})
        page.goto(src.as_uri() if src.exists() else sys.argv[1])
        page.wait_for_timeout(800)
        page.evaluate(f"window.scrollTo(0, {y})")
        page.wait_for_timeout(600)
        page.screenshot(path=out)
        b.close()


if __name__ == "__main__":
    main()
