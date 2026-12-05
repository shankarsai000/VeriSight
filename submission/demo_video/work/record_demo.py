"""Drive the real VeriSight Studio in Chromium and record it frame by frame (CDP screencast).

    python record_demo.py <work_dir> <studio_url>

Writes work/frames/*.jpg, work/frames.json (receipt time of every frame) and work/timeline.json
(actual start time of every narration line), so the narration can be laid on the video exactly.
Overlays (cursor, captions, title cards, camera zoom) are drawn on top of the live page; the app
itself, its data and every number on screen are real.
"""
from __future__ import annotations

import asyncio
import base64
import json
import pathlib
import sys
import time

from playwright.async_api import async_playwright

WORK = pathlib.Path(sys.argv[1])
URL = sys.argv[2]
FR = WORK / "frames"
FR.mkdir(parents=True, exist_ok=True)
for f in FR.glob("*.jpg"):
    f.unlink()
NAR = json.loads((WORK / "narration.json").read_text(encoding="utf-8"))
DUR = json.loads((WORK / "durations.json").read_text(encoding="utf-8"))["durations"]
GAP, SEG_GAP = 0.45, 0.9
VW, VH, DSF = 1440, 810, 4 / 3

OVERLAY = r"""
(() => {
  if (window.__vs) return;
  const css = `
  #vs-layer{position:fixed;inset:0;pointer-events:none;z-index:2147483646;font-family:'Segoe UI',system-ui,sans-serif}
  #vs-cursor{position:fixed;left:0;top:0;width:26px;height:26px;transform:translate(-4px,-2px);transition:none;z-index:2147483647;filter:drop-shadow(0 2px 3px rgba(0,0,0,.35))}
  .vs-ripple{position:fixed;width:46px;height:46px;margin:-23px 0 0 -23px;border-radius:50%;border:3px solid rgba(99,102,241,.9);animation:vsr .55s ease-out forwards}
  @keyframes vsr{from{transform:scale(.3);opacity:1}to{transform:scale(1.4);opacity:0}}
  #vs-cap{position:fixed;left:50%;bottom:26px;transform:translateX(-50%);max-width:1120px;background:rgba(15,23,42,.84);color:#F8FAFC;font-size:21px;line-height:1.38;padding:10px 22px;border-radius:10px;text-align:center;opacity:0;transition:opacity .25s}
  #vs-chap{position:fixed;left:24px;bottom:96px;background:#4F46E5;color:#fff;font-size:17px;font-weight:600;letter-spacing:.3px;padding:7px 16px;border-radius:999px;opacity:0;transform:translateY(8px);transition:opacity .4s,transform .4s}
  #vs-chap.on{opacity:1;transform:none}
  #vs-card{position:fixed;inset:0;background:radial-gradient(1200px 700px at 30% 20%,#1E2A5A 0%,#0B1022 60%,#070A16 100%);color:#F1F5F9;display:flex;flex-direction:column;justify-content:center;padding:0 110px;opacity:0;transition:opacity .7s}
  #vs-card.on{opacity:1}
  #vs-card .kick{font-size:20px;letter-spacing:4px;color:#F59E0B;font-weight:700;margin:0 0 18px}
  #vs-card h1{font-size:84px;margin:0 0 14px;font-weight:800;letter-spacing:-1px}
  #vs-card h2{font-size:40px;margin:0 0 26px;font-weight:700;line-height:1.2}
  #vs-card .sub{font-size:27px;color:#CBD5E1;margin:0 0 10px;max-width:1050px;line-height:1.4}
  #vs-card .row{display:flex;gap:26px;margin-top:34px}
  #vs-card .pill{flex:1;background:rgba(255,255,255,.07);border:1px solid rgba(255,255,255,.14);border-radius:14px;padding:22px 24px;opacity:0;transform:translateY(14px);transition:opacity .5s,transform .5s}
  #vs-card .pill.on{opacity:1;transform:none}
  #vs-card .pill b{display:block;font-size:26px;color:#fff;margin-bottom:8px}
  #vs-card .pill span{font-size:20px;color:#CBD5E1;line-height:1.4}
  #vs-card .pill .num{font-size:50px;font-weight:800;color:#fff;display:block;margin-bottom:4px}
  #vs-card.on ~ #vs-cursor{display:none}
  #vs-card .bar{position:absolute;left:0;bottom:0;height:8px;width:100%;background:linear-gradient(90deg,#186EB6,#D88237)}
  #root{transition:transform 1.1s cubic-bezier(.45,0,.2,1)}
  `;
  const st = document.createElement('style'); st.textContent = css;
  const layer = document.createElement('div'); layer.id = 'vs-layer';
  layer.innerHTML = `<div id="vs-card"><div class="bar"></div></div><div id="vs-chap"></div><div id="vs-cap"></div>
    <svg id="vs-cursor" viewBox="0 0 24 24"><path d="M3 2l7.5 19 2.6-7.4L20.5 11z" fill="#111827" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>`;
  const mount = () => { document.head.appendChild(st); document.body.appendChild(layer); };
  if (document.body) mount(); else document.addEventListener('DOMContentLoaded', mount);
  const cur = () => document.getElementById('vs-cursor');
  document.addEventListener('mousemove', e => { const c = cur(); if (c) { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; } }, true);
  let capTimer = null;
  window.__vs = {
    ripple(x, y) { const r = document.createElement('div'); r.className = 'vs-ripple'; r.style.left = x + 'px'; r.style.top = y + 'px'; layer.appendChild(r); setTimeout(() => r.remove(), 700); },
    caption(parts) {
      const el = document.getElementById('vs-cap'); clearTimeout(capTimer);
      if (!parts.length) { el.style.opacity = 0; return; }
      el.textContent = parts[0][0]; el.style.opacity = 1;
      let acc = 0;
      parts.slice(1).forEach(([t]) => {});
      const step = (i) => { if (i >= parts.length) return; capTimer = setTimeout(() => { el.textContent = parts[i][0]; step(i + 1); }, parts[i - 1][1]); };
      step(1);
    },
    chapter(t) { const el = document.getElementById('vs-chap'); if (!t) { el.classList.remove('on'); return; } el.textContent = t; el.classList.add('on'); },
    card(html) { const el = document.getElementById('vs-card'); if (html === null) { el.classList.remove('on'); return; } el.innerHTML = html + '<div class="bar"></div>'; el.classList.add('on'); },
    reveal(sel) { const el = document.querySelector(sel); if (el) el.classList.add('on'); },
    zoom(sel, scale) {
      const root = document.getElementById('root');
      if (!sel) { root.style.transform = ''; return; }
      const el = document.querySelector(sel); if (!el) return;
      const r = el.getBoundingClientRect();
      const ox = r.left + r.width / 2 + window.scrollX, oy = r.top + r.height / 2 + window.scrollY;
      root.style.transformOrigin = `${ox}px ${oy}px`; root.style.transform = `scale(${scale})`;
    },
  };
})();
"""

INTRO = """<p class="kick">INNODATA AI HACKATHON · CHALLENGE 02</p><h1>VeriSight</h1>
<h2>The Visual Task Factory</h2>
<p class="sub">Counterfactual visual tasks with zero-LLM ground truth and point-grounded grading.</p>
<p class="sub" style="margin-top:30px;color:#F8FAFC">Team Myself · live recording of the running project</p>"""
PROBLEM = """<p class="kick">THE PROBLEM</p><h2 style="font-size:52px">Visual benchmarks are hand-labelled, frozen,<br>and graded on the answer text alone.</h2>
<p class="sub">A lucky guess or a leaked test item still scores.</p>
<div class="row">
<div class="pill" id="g1"><b>Answers computed by code</b><span>Scene written as data first. No human labels, no LLM judge.</span></div>
<div class="pill" id="g2"><b>Minimal-edit twins</b><span>One edit, same prompt, different answer. Blind guessing fails.</span></div>
<div class="pill" id="g3"><b>Point at the evidence</b><span>Credit needs the right answer and a point inside the target region.</span></div>
</div>"""
OUTRO = """<p class="kick">VERISIGHT · TEAM MYSELF</p><h2 style="font-size:56px">Answers proven by code.<br>Grading that checks where the model looked.</h2>
<div class="row">
<div class="pill on"><span class="num">13</span><span>real models benchmarked</span></div>
<div class="pill on"><span class="num">2,895</span><span>replies in the replayable ledger</span></div>
<div class="pill on"><span class="num">200</span><span>pixel-audited images, 100 twin pairs</span></div>
<div class="pill on"><span class="num">0</span><span>LLM calls in ground truth or grading</span></div>
</div>
<p class="sub" style="margin-top:34px">Thank you · Innodata AI Hackathon · Challenge 02 · Visual Task Factory</p>"""


def caption_parts(text: str, dur: float) -> list[list]:
    words = text.split()
    if len(words) <= 15:
        return [[text, int(dur * 1000)]]
    chunks, cur = [], []
    target = max(8, len(words) // ((len(words) + 13) // 14))
    for w in words:
        cur.append(w)
        if len(cur) >= target and (w.endswith((",", ".", ":", ";")) or len(cur) >= target + 4):
            chunks.append(" ".join(cur)); cur = []
    if cur:
        if chunks and len(cur) < 4:
            chunks[-1] += " " + " ".join(cur)
        else:
            chunks.append(" ".join(cur))
    total = sum(len(c) for c in chunks)
    return [[c, int(dur * 1000 * len(c) / total)] for c in chunks]


class Rec:
    def __init__(self, page, cdp):
        self.page, self.cdp = page, cdp
        self.frames: list[tuple[str, float]] = []
        self.timeline: list[dict] = []
        self.mx, self.my = VW / 2, VH / 2
        self.n = 0

    def on_frame(self, ev):
        t = time.time()
        p = FR / f"{self.n:06d}.jpg"
        self.n += 1
        p.write_bytes(base64.b64decode(ev["data"]))
        self.frames.append((p.name, t))
        asyncio.ensure_future(self.cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]}))

    async def glide(self, x, y, ms=750):
        x0, y0 = self.mx, self.my
        n = max(8, int(ms / 16))
        for i in range(1, n + 1):
            k = i / n
            e = k * k * (3 - 2 * k)
            await self.page.mouse.move(x0 + (x - x0) * e, y0 + (y - y0) * e)
            await asyncio.sleep(ms / 1000 / n)
        self.mx, self.my = x, y

    async def to(self, loc, ms=750, dx=0.5, dy=0.5):
        await loc.scroll_into_view_if_needed()
        b = await loc.bounding_box()
        await self.glide(b["x"] + b["width"] * dx, b["y"] + b["height"] * dy, ms)

    async def click(self, loc, ms=750):
        await self.to(loc, ms)
        await self.page.evaluate("([x,y]) => window.__vs.ripple(x,y)", [self.mx, self.my])
        await loc.click()

    async def js(self, code, arg=None):
        return await self.page.evaluate(code, arg)

    async def scroll_to(self, sel, block="start"):
        await self.js("([s,b]) => document.querySelector(s)?.scrollIntoView({behavior:'smooth', block:b})", [sel, block])
        await asyncio.sleep(1.0)


def xp_text(page, text):
    return page.get_by_text(text, exact=True).first


async def build_actions(r: Rec):
    p = r.page
    S = {}

    async def hide_card():
        await r.js("window.__vs.card(null)")

    S["i1"] = []
    S["i2"] = []
    S["p1"] = [(0.0, lambda: r.js("h => window.__vs.card(h)", PROBLEM))]
    S["p4"] = [(0.2, lambda: r.js("window.__vs.reveal('#g1')"))]
    S["p5"] = [(0.2, lambda: r.js("window.__vs.reveal('#g2')"))]
    S["p6"] = [(0.2, lambda: r.js("window.__vs.reveal('#g3')"))]

    async def f1():
        await hide_card()
        await asyncio.sleep(0.8)
        await r.click(xp_text(p, "Live Task Factory"))
    S["f1"] = [(0.0, f1)]

    async def f2():
        await r.to(p.locator("#lf-domain"))
        await p.select_option("#lf-domain", "enterprise_ui")
        await asyncio.sleep(1.2)
        await r.to(p.locator("#lf-sub"), 500)
        await asyncio.sleep(1.0)
        await r.to(p.locator("#lf-tier"), 500)
        await p.select_option("#lf-tier", "medium")
        await asyncio.sleep(0.9)
        await r.to(p.locator("#lf-real"), 500)
        await p.select_option("#lf-real", "phone_capture")
    S["f2"] = [(0.0, f2)]

    async def f3():
        await r.click(p.get_by_role("button", name="Compile twins"), 500)
        await p.wait_for_selector("text=LLM calls", timeout=90000)
        await asyncio.sleep(0.4)
    S["f3"] = [(0.0, f3)]

    async def f4():
        await r.to(p.get_by_text("LLM calls").first, 900, dx=0.3)
    S["f4"] = [(0.3, f4), (6.0, lambda: r.to(p.locator("img").nth(0), 1200)), (9.5, lambda: r.to(p.locator("img").nth(1), 1200))]
    S["f5"] = [(0.0, lambda: r.js("window.__vs.zoom('img', 1.55)"))]
    S["f6"] = [(0.0, lambda: r.js("window.__vs.zoom(null)")), (1.4, lambda: r.to(p.get_by_text("ground truth").nth(0), 800)),
               (4.0, lambda: r.to(p.get_by_text("ground truth").nth(1), 800))]

    async def f7():
        cb = p.locator("label:has-text('label boxes') input")
        await r.click(cb, 700)
        await asyncio.sleep(1.3)
        await r.click(cb, 300)
    S["f7"] = [(0.5, f7)]

    async def f8():
        await r.js("window.scrollTo({top:0,behavior:'smooth'})")
        await asyncio.sleep(0.6)
        await r.to(p.locator("#lf-domain"), 600)
        await p.select_option("#lf-domain", "spatial_gauges")
        await asyncio.sleep(0.7)
        await p.select_option("#lf-sub", "multi_needle_gauge")
        await r.to(p.locator("#lf-real"), 500)
        await p.select_option("#lf-real", "scan_print")
        await asyncio.sleep(0.4)
        await r.click(p.get_by_role("button", name="Compile twins"), 500)
        await asyncio.sleep(0.5)
        await p.wait_for_selector("button:has-text('Compile twins'):not([disabled])", timeout=90000)
    S["f8"] = [(0.0, f8)]

    async def f9():
        d = p.get_by_text("Exact homography H shared by both twins")
        await r.click(d, 700)
        await asyncio.sleep(0.5)
        await r.scroll_to("details:last-of-type", "center")
    S["f9"] = [(1.2, f9)]

    async def t1():
        await r.js("window.scrollTo({top:0,behavior:'smooth'})")
        await asyncio.sleep(0.5)
        await r.click(xp_text(p, "Twin Inspector"))
        await p.wait_for_selector("svg polygon", timeout=30000)
        await asyncio.sleep(0.5)
        await r.to(p.locator("aside li").nth(3), 900)
        await asyncio.sleep(0.5)
        await r.to(p.locator("aside li").nth(0), 700)
    S["t1"] = [(0.0, t1)]
    S["t2"] = [(0.0, lambda: r.to(p.locator("section p.rounded-md").first, 900, dx=0.4))]

    async def t3():
        await r.js("window.__vs.zoom('section .grid > div:first-child img', 1.5)")
    S["t3"] = [(0.2, t3)]
    S["t4"] = [(0.0, lambda: r.js("window.__vs.zoom(null)")), (1.4, lambda: r.to(p.locator("section .grid > div").nth(1).locator("img"), 900, dx=0.55, dy=0.7))]

    async def t5():
        await r.to(p.locator("select[aria-label='Model']"), 700)
        await p.select_option("select[aria-label='Model']", "ollama:muse-glimmer:30b-q4_K_M")
        await asyncio.sleep(0.6)
        await r.click(p.get_by_role("button", name="Pair failed"), 600)
    S["t5"] = [(0.0, t5)]

    async def t6():
        await r.click(p.locator("aside li button").nth(2), 700)
        await p.wait_for_timeout(1200)
        await r.to(p.locator("section .grid > div").nth(0).locator("img"), 900, dx=0.5, dy=0.5)
    S["t6"] = [(0.0, t6)]

    async def t7():
        await r.click(p.locator("aside li button").nth(5), 700)
        await p.wait_for_timeout(900)
        await r.to(p.locator("section .grid > div").nth(1).locator("img"), 900, dx=0.5, dy=0.5)
    S["t7"] = [(0.3, t7)]

    async def t8():
        s = p.locator("summary:has-text('Audit receipt')").first
        await r.click(s, 700)
        await asyncio.sleep(0.4)
        await r.scroll_to("details[open]", "center")
        await r.js("window.__vs.zoom('details[open]', 1.6)")
    S["t8"] = [(0.0, t8)]

    async def a1():
        await r.js("window.__vs.zoom(null)")
        await asyncio.sleep(0.9)
        await r.js("window.scrollTo({top:0,behavior:'smooth'})")
        await asyncio.sleep(0.5)
        await r.click(xp_text(p, "Arena & Failure Cliffs"))
        await p.wait_for_selector("text=Model arena", timeout=30000)
        await asyncio.sleep(0.4)
        await r.scroll_to("table", "center")
    S["a1"] = [(0.0, a1)]

    async def a2():
        rows = p.locator("table").first.locator("tbody tr")
        await r.to(rows.nth(0).locator("td").first, 700)
        await r.to(rows.nth(8).locator("td").first, 2600)
    S["a2"] = [(0.0, a2)]

    async def a3():
        rows = p.locator("table").first.locator("tbody tr")
        await r.to(rows.nth(0).locator("td").nth(4), 900)
        await asyncio.sleep(2.2)
        await r.to(rows.nth(4).locator("td").nth(4), 900)
        await asyncio.sleep(1.2)
        await r.to(rows.nth(12).locator("td").nth(4), 1500)
    S["a3"] = [(0.0, a3)]
    S["a4"] = [(0.0, lambda: r.to(p.get_by_text("pairs pending").first, 900))]

    async def a5():
        await r.scroll_to("table:nth-of-type(1)", "start")
        hdr = p.get_by_text("JGA breakdown")
        await hdr.scroll_into_view_if_needed()
        await r.js("() => { const h=[...document.querySelectorAll('h2')].find(e=>e.textContent==='JGA breakdown'); h.closest('section').scrollIntoView({behavior:'smooth',block:'start'}); }")
        await asyncio.sleep(1.1)
        await r.click(p.get_by_role("button", name="tier", exact=True), 700)
        await asyncio.sleep(1.4)
        await r.click(p.get_by_role("button", name="realism", exact=True), 600)
    S["a5"] = [(0.0, a5)]

    async def a6():
        await r.js("() => { const h=[...document.querySelectorAll('h2')].find(e=>e.textContent==='Failure cliffs'); h.closest('section').scrollIntoView({behavior:'smooth',block:'center'}); }")
        await asyncio.sleep(1.2)
        await r.to(p.locator("text=edge_crossings").first, 800)
    S["a6"] = [(0.0, a6)]
    S["a7"] = [(0.0, lambda: r.to(p.locator("text=Crop-on-zoom").first, 800))]
    S["a8"] = [(0.0, lambda: r.to(p.locator("text=Blind gate").first, 800))]

    async def r1():
        await r.js("window.scrollTo({top:0,behavior:'smooth'})")
        await asyncio.sleep(0.7)
        await r.click(xp_text(p, "RLVR Export"))
        await p.wait_for_selector("text=Run compute_reward", timeout=30000)
        await asyncio.sleep(0.6)
        await r.to(p.get_by_text("compute_reward.py").first, 900)
    S["r1"] = [(0.0, r1)]

    async def run_reward(kind, expect):
        await r.click(p.locator("button", has_text=kind).first, 600)
        await asyncio.sleep(0.5)
        await r.click(p.get_by_role("button", name="Run compute_reward"), 600)
        await p.wait_for_selector(f"text=reward = {expect}", timeout=20000)

    S["r2"] = [(1.0, lambda: run_reward("correct", "1.0"))]
    S["r3"] = [(0.0, lambda: run_reward("ungrounded", "0.0"))]
    async def r4b():
        await run_reward("malformed", "0.0")
        await asyncio.sleep(1.8)
    S["r4"] = [(0.0, lambda: run_reward("wrong", "0.0")), (2.2, r4b)]

    async def h1():
        await r.click(xp_text(p, "Human Calibration"))
        await asyncio.sleep(0.6)
        await r.to(p.locator("#hq-n"), 500)
        await p.fill("#hq-n", "3")
        await r.click(p.get_by_role("button", name="Start quiz"), 500)
        await p.wait_for_selector("text=Task 1 of", timeout=20000)
        await asyncio.sleep(0.8)
        img = p.locator("img").first
        b = await img.bounding_box()
        await r.glide(b["x"] + b["width"] * 0.45, b["y"] + b["height"] * 0.5, 900)
        await r.js("([x,y]) => window.__vs.ripple(x,y)", [r.mx, r.my])
        await img.click(position={"x": b["width"] * 0.45, "y": b["height"] * 0.5})
    S["h1"] = [(0.0, h1)]
    S["o1"] = [(0.0, lambda: r.js("h => window.__vs.card(h)", OUTRO))]
    return S


async def main():
    async with async_playwright() as pw:
        b = await pw.chromium.launch(args=["--hide-scrollbars", "--disable-gpu"])
        ctx = await b.new_context(viewport={"width": VW, "height": VH}, device_scale_factor=DSF)
        await ctx.add_init_script(OVERLAY)
        page = await ctx.new_page()
        await page.goto(URL)
        await page.wait_for_selector("text=Model arena", timeout=60000)
        await page.evaluate("h => window.__vs.card(h)", INTRO)
        await page.mouse.move(VW / 2, VH / 2)
        await asyncio.sleep(1.5)
        cdp = await ctx.new_cdp_session(page)
        r = Rec(page, cdp)
        cdp.on("Page.screencastFrame", r.on_frame)
        await cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 88, "maxWidth": 1920, "maxHeight": 1080, "everyNthFrame": 1})
        await asyncio.sleep(0.8)
        t0 = time.time()
        acts = await build_actions(r)
        errors = []
        for seg in NAR["segments"]:
            await page.evaluate("t => window.__vs.chapter(t)", seg["chapter"])
            for line in seg["lines"]:
                lid, d = line["id"], DUR[line["id"]]
                start = time.time()
                r.timeline.append({"id": lid, "t": start - t0, "dur": d})
                await page.evaluate("p => window.__vs.caption(p)", caption_parts(line["say"], d))
                for off, fn in acts.get(lid, []):
                    wait = start + off - time.time()
                    if wait > 0:
                        await asyncio.sleep(wait)
                    try:
                        await fn()
                    except Exception as ex:  # keep recording; report afterwards
                        errors.append(f"{lid}: {type(ex).__name__}: {str(ex)[:200]}")
                rest = start + d + GAP - time.time()
                if rest > 0:
                    await asyncio.sleep(rest)
            await page.evaluate("() => window.__vs.caption([])")
            await asyncio.sleep(SEG_GAP)
        await asyncio.sleep(2.5)
        t_end = time.time()
        await cdp.send("Page.stopScreencast")
        await asyncio.sleep(0.5)
        await b.close()
    (WORK / "frames.json").write_text(json.dumps({"t0": t0, "t_end": t_end, "frames": r.frames}))
    (WORK / "timeline.json").write_text(json.dumps({"t0": t0, "lines": r.timeline, "errors": errors}, indent=1))
    print(f"frames {len(r.frames)}  length {t_end - t0:.1f}s  errors {len(errors)}")
    for e in errors:
        print("ERR", e)


asyncio.run(main())
