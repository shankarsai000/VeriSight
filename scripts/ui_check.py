"""Browser smoke test of the Diagnostic Studio against a running server.

    python scripts/ui_check.py http://127.0.0.1:8765 OUT_DIR

Clicks through all five tabs, compiles a live pair, runs the verifier tester, places a quiz point,
saves one screenshot per tab and fails on any console error or failed request.
"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright


def main() -> int:
    base, out = sys.argv[1].rstrip("/"), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    problems: list[str] = []
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        page = b.new_page(viewport={"width": 1500, "height": 1000})
        page.on("console", lambda m: problems.append(f"console {m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: problems.append(f"pageerror: {e}"))
        page.on("response", lambda r: problems.append(f"HTTP {r.status} {r.url}") if r.status >= 400 else None)
        page.goto(base)
        page.wait_for_selector("text=Model arena", timeout=60000)
        page.screenshot(path=str(out / "1_arena.png"))

        page.click("text=Twin Inspector")
        page.wait_for_selector("svg polygon", timeout=20000)
        page.wait_for_timeout(700)
        page.screenshot(path=str(out / "2_twins.png"))
        # TC-33: the overlay must scale with the image at another viewport width
        box1 = page.locator("svg[viewBox='0 0 1000 1000']").first.bounding_box()
        img1 = page.locator("img").first.bounding_box()
        page.set_viewport_size({"width": 900, "height": 1000})
        page.wait_for_timeout(400)
        box2 = page.locator("svg[viewBox='0 0 1000 1000']").first.bounding_box()
        img2 = page.locator("img").first.bounding_box()
        for bx, im in ((box1, img1), (box2, img2)):
            if max(abs(bx[k] - im[k]) for k in ("x", "y", "width", "height")) > 1.0:
                problems.append(f"overlay not aligned with image: {bx} vs {im}")
        page.screenshot(path=str(out / "2b_twins_narrow.png"))
        page.set_viewport_size({"width": 1500, "height": 1000})

        page.click("text=Live Task Factory")
        page.select_option("#lf-domain", "enterprise_ui")
        page.select_option("#lf-real", "phone_capture")
        page.click("text=Compile twins")
        page.wait_for_selector("text=LLM calls", timeout=60000)
        page.wait_for_timeout(700)
        page.screenshot(path=str(out / "3_factory.png"))

        page.click("text=Human Calibration")
        page.fill("#hq-n", "3")
        page.click("text=Start quiz")
        page.wait_for_selector("text=Task 1 of", timeout=20000)
        page.locator("img").first.click(position={"x": 300, "y": 200})
        page.wait_for_timeout(300)
        page.screenshot(path=str(out / "4_quiz.png"))

        page.click("text=RLVR Export")
        page.wait_for_selector("text=Run compute_reward", timeout=20000)
        page.click("text=Run compute_reward")
        page.wait_for_selector("text=reward = 1.0", timeout=20000)
        page.click("button:has-text('ungrounded')")
        page.click("text=Run compute_reward")
        page.wait_for_selector("text=reward = 0.0", timeout=20000)
        page.screenshot(path=str(out / "5_rlvr.png"))
        b.close()
    for p in problems:
        print("PROBLEM", p)
    print("UI CHECK", "FAILED" if problems else "PASSED")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
