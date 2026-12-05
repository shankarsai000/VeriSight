"""Deceptive & dense enterprise charts.

Subtypes: dual_axis_mismatch, log_scale_trap, stacked_waterfall,
broken_truncated_axis, small_multiples_grid.

Each chart is designed around a known human-fair / model-hard trap: the visually
obvious reading (taller mark, bigger gap) disagrees with the numerically correct
one unless the axes are actually read.
"""
from __future__ import annotations

import math

from verisight.core import geometry as g
from verisight.core.rng import Rng
from verisight.domains.base import (EVIDENCE_PREFIX, ENTITY_NAMES, GRID, INK, MUTED, PALETTE, SERIES_NAMES, Resample,
                                    Solution, Subtype, clone, fmt_num)
from verisight.render.canvas import Draft, Scene

T = {"easy": 0, "medium": 1, "hard": 2, "adversarial": 3}
W, H = 1280, 800
PL, PR, PT, PB = 130, 1150, 140, 670  # plot rectangle
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
LETTERS = "ABCDEFGHJKLMNP"


class Lin:
    def __init__(self, vmin: float, vmax: float, y_bot: float = PB, y_top: float = PT):
        self.vmin, self.vmax, self.y_bot, self.y_top = vmin, vmax, y_bot, y_top
        self.px_per_unit = (y_bot - y_top) / (vmax - vmin)

    def y(self, v: float) -> float:
        return self.y_bot - (v - self.vmin) * self.px_per_unit


class Log:
    def __init__(self, vmin: float, vmax: float, y_bot: float = PB, y_top: float = PT):
        self.lo, self.hi, self.y_bot, self.y_top = math.log10(vmin), math.log10(vmax), y_bot, y_top

    def y(self, v: float) -> float:
        return self.y_bot - (math.log10(v) - self.lo) / (self.hi - self.lo) * (self.y_bot - self.y_top)


def _header(sc: Scene, title: str, sub: str) -> None:
    sc.label("title", 60, 30, title, size=22, weight="bold", color=INK)
    sc.label("subtitle", 60, 66, sub, size=14, color=MUTED)


def _frame(sc: Scene, x0=PL, x1=PR, y0=PT, y1=PB) -> None:
    sc.cv.line([[x0, y1], [x1, y1]], INK, 1.5, z=2)
    sc.cv.line([[x0, y0], [x0, y1]], INK, 1.5, z=2)


def _y_ticks(sc: Scene, prefix: str, ticks, scale, side="left", size=13, grid=True, x0=PL, x1=PR, minor=False) -> None:
    for i, (v, lab) in enumerate(ticks):
        y = scale.y(v)
        if grid:
            sc.cv.line([[x0, y], [x1, y]], "#e5e7eb" if minor else GRID, 1.0, z=0.5)
        xa = x0 if side == "left" else x1
        sc.cv.line([[xa - 5, y], [xa, y]] if side == "left" else [[xa, y], [xa + 5, y]], INK, 1.2, z=2)
        if lab is not None:
            sc.label(f"{prefix}.tick.{i}", xa - 10 if side == "left" else xa + 10, y, lab, role="axis_tick",
                     size=size, color=MUTED, ha="right" if side == "left" else "left", va="center", value=v)


def _slots(n: int, x0=PL, x1=PR) -> tuple[float, list[float]]:
    slot = (x1 - x0) / n
    return slot, [x0 + slot * (i + 0.5) for i in range(n)]


def _legend(sc: Scene, items: list[tuple[str, str, str]], x=PR, y=70, size=14) -> None:
    """items: (name, colour, shape) right-aligned row ending at x."""
    cx = x
    for i, (name, color, shape) in reversed(list(enumerate(items))):
        w, _ = sc.cv.measure(name, size)
        sc.label(f"legend.{i}", cx - w, y, name, role="legend", size=size, color=INK, va="center")
        sx = cx - w - 26
        if shape == "bar":
            sc.cv.rect(sx, y - 7, 16, 14, fill=color)
        else:
            sc.cv.line([[sx - 4, y], [sx + 20, y]], color, 2.5)
            sc.cv.circle(sx + 8, y, 5.5, fill=color)
        cx = sx - 34


# =========================================================================== dual axis
class DualAxisMismatch(Subtype):
    domain, name = "charts", "dual_axis_mismatch"

    def build(self, rng: Rng, tier: str) -> dict:
        t = T[tier]
        n = [4, 5, 6, 8][t]
        cats = MONTHS[:n]
        L = rng.choice([100, 200, 500])
        R = int(L * rng.choice([0.4, 0.5, 2, 2.5, 4]))
        m = min(L, R)
        ln, rn = rng.sample(SERIES_NAMES, 2)
        left = {c: int(round(rng.uniform(0.15, 0.9) * L)) for c in cats}
        right = {c: int(round(rng.uniform(0.15, 0.9) * R)) for c in cats}
        qc = rng.choice(cats)
        gap = max(2, int(round([0.25, 0.18, 0.12, 0.08][t] * m)))
        a = int(round(rng.uniform(0.32, 0.68) * m))
        b = a + gap if rng.chance(0.5) else a - gap
        left[qc], right[qc] = a, b
        text = (f"For {qc}, which series has the larger numeric value when each is read against its own axis: "
                f"'{ln}' (bars, left axis) or '{rn}' (line, right axis)? Answer with the series name."
                + EVIDENCE_PREFIX + f"the bar or the line marker of that larger series at {qc}.")
        return {
            "title": "Regional throughput vs. commitment", "categories": cats,
            "left": {"name": ln, "max": L, "values": left}, "right": {"name": rn, "max": R, "values": right},
            "question": {"text": text, "category": qc},
            "knobs": {"n_categories": n, "axis_ratio": round(R / L, 3), "value_gap_frac": round(gap / m, 4),
                      "visual_contradiction": int((a / L > b / R) != (a > b))},
            "style": {"font": [15, 14, 13, 12][t], "colors": rng.sample(PALETTE[:5], 2)},
        }

    def mutate(self, spec: dict, rng: Rng) -> tuple[dict, str]:
        s = clone(spec)
        qc = s["question"]["category"]
        a, b = s["left"]["values"][qc], s["right"]["values"][qc]
        nb = 2 * a - b
        if not (0.04 * s["right"]["max"] <= nb <= 0.96 * s["right"]["max"]):
            raise Resample("mirrored right-axis value leaves the axis range")
        s["right"]["values"][qc] = nb
        return s, f"right-axis value of '{s['right']['name']}' at {qc}: {b} -> {nb}"

    def solve(self, spec: dict) -> Solution:
        qc = spec["question"]["category"]
        a, b = spec["left"]["values"][qc], spec["right"]["values"][qc]
        names = [spec["left"]["name"], spec["right"]["name"]]
        return Solution("exact_string", names[0] if a > b else names[1], f"bar.{qc}" if a > b else f"pt.{qc}",
                        hops=3, answer_space=names)

    def render(self, spec: dict, ctx) -> Draft:
        sc = Scene(W, H)
        fs = spec["style"]["font"]
        c_bar, c_line = spec["style"]["colors"]
        L, R = spec["left"]["max"], spec["right"]["max"]
        sl, sr = Lin(0, L), Lin(0, R)
        _header(sc, spec["title"], "Bars use the left axis; the line uses the right axis. Units are identical.")
        _y_ticks(sc, "yl", [(L * i / 5, fmt_num(L * i / 5)) for i in range(6)], sl, "left", fs)
        _y_ticks(sc, "yr", [(R * i / 5, fmt_num(R * i / 5)) for i in range(6)], sr, "right", fs, grid=False)
        _frame(sc)
        sc.cv.line([[PR, PT], [PR, PB]], INK, 1.5, z=2)
        sc.label("yl.title", 52, (PT + PB) / 2, f"{spec['left']['name']} (units)", size=fs, color=INK, ha="center",
                 va="center", rotation=90)
        sc.label("yr.title", W - 44, (PT + PB) / 2, f"{spec['right']['name']} (units)", size=fs, color=INK, ha="center",
                 va="center", rotation=270)
        slot, xs = _slots(len(spec["categories"]))
        bw = slot * 0.46
        pts = []
        for c, x in zip(spec["categories"], xs):
            v = spec["left"]["values"][c]
            poly = sc.cv.rect(x - bw / 2, sl.y(v), bw, PB - sl.y(v), fill=c_bar, z=1)
            sc.add(f"bar.{c}", "distractor", "mark", poly, fg=c_bar, value=v)
            sc.label(f"x.{c}", x, PB + 12, c, size=fs, color=INK, ha="center")
            pts.append([x, sr.y(spec["right"]["values"][c])])
        sc.cv.line(pts, c_line, 2.5, z=2.2)
        for c, (x, y) in zip(spec["categories"], pts):
            sc.cv.circle(x, y, 13, fill="#ffffff", z=2.4)  # 6px halo keeps the marker legible over bars
            poly = sc.cv.circle(x, y, 7, fill=c_line, z=2.5)
            sc.add(f"pt.{c}", "distractor", "mark", poly, fg=c_line, bg="#ffffff", value=spec["right"]["values"][c],
                   evidence=g.rect_polygon(x - 16, y - 16, 32, 32))
        _legend(sc, [(spec["left"]["name"], c_bar, "bar"), (spec["right"]["name"], c_line, "line")], size=fs)
        return sc.finish()


# =========================================================================== log scale
LOG_GRID = [m * 10 ** d for d in range(4) for m in (1, 2, 5)] + [10000]


def _abs_winner(vals: dict, cats: list[str], margin: float = 1.4):
    inc = sorted(((vals[c]["b"] - vals[c]["a"], c) for c in cats), reverse=True)
    if inc[0][0] <= 0 or inc[0][0] < margin * max(inc[1][0], 1e-9):
        return None
    return inc[0][1]


class LogScaleTrap(Subtype):
    domain, name = "charts", "log_scale_trap"

    def build(self, rng: Rng, tier: str) -> dict:
        t = T[tier]
        n = [4, 5, 6, 7][t]
        cats = rng.sample(ENTITY_NAMES, n)
        s1, s2 = "FY24", "FY25"
        for _ in range(400):
            vals = {}
            for c in cats:
                i = rng.randint(0, len(LOG_GRID) - 3)
                j = rng.randint(max(0, i - 1), min(len(LOG_GRID) - 1, i + 4))
                if j == i:
                    j = i + 1
                vals[c] = {"a": LOG_GRID[i], "b": LOG_GRID[j]}
            win = _abs_winner(vals, cats)
            if win is None:
                continue
            ratio_win = max(cats, key=lambda c: (vals[c]["b"] / vals[c]["a"], c))
            if t >= 1 and ratio_win == win:
                continue  # the trap: biggest visual gap must not be the biggest absolute increase
            text = (f"The y-axis is logarithmic. Which category has the largest absolute increase from {s1} to {s2} "
                    f"(the {s2} value minus the {s1} value)? Answer with the category name."
                    + EVIDENCE_PREFIX + "either bar of that category.")
            return {"title": "Ticket volume by product line (log scale)", "categories": cats, "series": [s1, s2],
                    "values": vals, "question": {"text": text},
                    "knobs": {"n_categories": n, "ratio_trap": int(ratio_win != win), "minor_labels": int(t == 0)},
                    "style": {"font": [15, 14, 13, 12][t], "colors": rng.sample(PALETTE[:5], 2)}}
        raise Resample("no log-scale layout with a unique absolute winner")

    def mutate(self, spec: dict, rng: Rng) -> tuple[dict, str]:
        cats, old = spec["categories"], _abs_winner(spec["values"], spec["categories"])
        cands = []
        for c in cats:
            for k in ("a", "b"):
                cur = LOG_GRID.index(spec["values"][c][k])
                for ni in range(max(0, cur - 3), min(len(LOG_GRID), cur + 4)):
                    if ni == cur:
                        continue
                    s = clone(spec)
                    s["values"][c][k] = LOG_GRID[ni]
                    if s["values"][c]["a"] == s["values"][c]["b"]:
                        continue
                    w = _abs_winner(s["values"], cats)
                    if w is not None and w != old:
                        cands.append((s, f"{c} {spec['series'][0 if k == 'a' else 1]}: {LOG_GRID[cur]} -> {LOG_GRID[ni]}"))
        if not cands:
            raise Resample("no single log-grid edit flips the winner")
        return rng.choice(cands)

    def solve(self, spec: dict) -> Solution:
        win = _abs_winner(spec["values"], spec["categories"])
        if win is None:
            raise Resample("ambiguous winner")
        return Solution("exact_string", win, f"grp.{win}", hops=len(spec["categories"]) * 2 + 1,
                        answer_space=list(spec["categories"]))

    def render(self, spec: dict, ctx) -> Draft:
        sc = Scene(W, H)
        fs = spec["style"]["font"]
        ca, cb = spec["style"]["colors"]
        sy = Log(1, 10000)
        _header(sc, spec["title"], "Each gridline is a 1-2-5 step; the vertical axis is log10.")
        major = [(10 ** d, f"{10 ** d:,}") for d in range(5)]
        minor = [(m * 10 ** d, f"{m * 10 ** d:,}" if spec["knobs"]["minor_labels"] else None) for d in range(4) for m in (2, 5)]
        _y_ticks(sc, "ym", minor, sy, "left", fs - 2, minor=True)
        _y_ticks(sc, "y", major, sy, "left", fs)
        _frame(sc)
        slot, xs = _slots(len(spec["categories"]))
        bw = min(slot * 0.3, 60)
        for c, x in zip(spec["categories"], xs):
            va, vb = spec["values"][c]["a"], spec["values"][c]["b"]
            pa = sc.cv.rect(x - bw - 3, sy.y(va), bw, PB - sy.y(va), fill=ca, z=1)
            pb = sc.cv.rect(x + 3, sy.y(vb), bw, PB - sy.y(vb), fill=cb, z=1)
            sc.add(f"bar.{c}.a", "distractor", "mark", pa, fg=ca, value=va)
            sc.add(f"bar.{c}.b", "distractor", "mark", pb, fg=cb, value=vb)
            top = min(sy.y(max(va, vb)), PB - 24)
            sc.add(f"grp.{c}", "distractor", "region", g.rect_polygon(x - bw - 3, top, 2 * bw + 6, PB - top), value=vb - va)
            sc.label(f"x.{c}", x, PB + 12, c, size=fs, color=INK, ha="center")
        _legend(sc, [(spec["series"][0], ca, "bar"), (spec["series"][1], cb, "bar")], size=fs)
        return sc.finish()


# =========================================================================== waterfall
def _totals(spec: dict) -> list[float]:
    out, run = [], spec["start"]
    for st in spec["steps"]:
        run += st["delta"]
        out.append(run)
    return out


class StackedWaterfall(Subtype):
    domain, name = "charts", "stacked_waterfall"

    def build(self, rng: Rng, tier: str) -> dict:
        t = T[tier]
        n = [4, 5, 7, 9][t]
        unit = [10, 10, 5, 1][t]
        start = rng.randint(60, 200) * 10
        for _ in range(200):
            steps = []
            for i in range(n):
                mag = max(unit * 4, int(round(rng.uniform(0.05, 0.22) * start / unit)) * unit)
                sign = -1 if rng.chance(0.45 if t else 0.25) else 1
                steps.append({"label": f"Adj {LETTERS[i]}", "delta": sign * mag})
            spec = {"start": start, "steps": steps}
            tot = _totals(spec)
            if t and all(s["delta"] > 0 for s in steps):
                continue
            amax = math.ceil((max(tot + [start]) * 1.22) / 200) * 200
            if min(tot) < 0.12 * amax:
                continue
            k = rng.randint(max(1, n // 2), n - 1)
            lab = steps[k]["label"]
            text = ("This waterfall starts at the labelled Opening value and applies each labelled change from left to "
                    f"right. What is the running total immediately after the '{lab}' step? Answer with a number."
                    + EVIDENCE_PREFIX + f"the floating bar of the '{lab}' step.")
            return {"title": "Net recurring revenue bridge (k)", "start": start, "steps": steps, "axis_max": amax,
                    "question": {"text": text, "step": k},
                    "knobs": {"n_steps": n, "query_step": k + 1, "label_unit": unit, "accounting_negatives": int(t == 3)},
                    "style": {"font": [15, 14, 13, 12][t]}}
        raise Resample("no waterfall within axis bounds")

    def mutate(self, spec: dict, rng: Rng) -> tuple[dict, str]:
        k, amax = spec["question"]["step"], spec["axis_max"]
        min_delta = max(0.08 * amax, 6 / ((PB - PT) / amax))
        unit = spec["knobs"]["label_unit"]
        cands = []
        for j in range(k + 1):
            d = spec["steps"][j]["delta"]
            bump = math.ceil(min_delta / unit) * unit
            for nd in (-d, d + bump, d - bump):
                if nd == 0 or abs(nd - d) < min_delta:
                    continue
                s = clone(spec)
                s["steps"][j]["delta"] = nd
                tot = _totals(s)
                if min(tot) >= 0.08 * amax and max(tot) <= 0.94 * amax:
                    cands.append((s, f"delta of '{spec['steps'][j]['label']}': {d} -> {nd}"))
        if not cands:
            raise Resample("no in-range waterfall edit")
        return rng.choice(cands)

    def solve(self, spec: dict) -> Solution:
        k = spec["question"]["step"]
        v = _totals(spec)[k]
        return Solution("numeric_tolerance", fmt_num(v), f"step.{k}", hops=k + 2, numeric_value=float(v), abs_tol=0.01)

    def render(self, spec: dict, ctx) -> Draft:
        sc = Scene(W, H)
        fs = spec["style"]["font"]
        amax = spec["axis_max"]
        sy = Lin(0, amax)
        acct = spec["knobs"]["accounting_negatives"]
        _header(sc, spec["title"], "Green bars add to the running total, red bars subtract from it.")
        _y_ticks(sc, "y", [(amax * i / 5, f"{int(amax * i / 5):,}") for i in range(6)], sy, "left", fs)
        _frame(sc)
        tot = _totals(spec)
        n = len(spec["steps"])
        slot, xs = _slots(n + 2)
        bw = slot * 0.56
        s0 = spec["start"]
        poly = sc.cv.rect(xs[0] - bw / 2, sy.y(s0), bw, PB - sy.y(s0), fill="#475569", z=1)
        sc.add("open", "distractor", "mark", poly, fg="#475569", value=s0)
        sc.label("open.val", xs[0], sy.y(s0) - 8, f"{s0:,}", size=fs, color=INK, ha="center", va="bottom", weight="bold")
        sc.label("x.open", xs[0], PB + 12, "Opening", size=fs, color=INK, ha="center")
        prev = s0
        for i, st in enumerate(spec["steps"]):
            x, d = xs[i + 1], st["delta"]
            lo, hi = min(prev, prev + d), max(prev, prev + d)
            col = "#059669" if d > 0 else "#dc2626"
            poly = sc.cv.rect(x - bw / 2, sy.y(hi), bw, sy.y(lo) - sy.y(hi), fill=col, z=1)
            sc.add(f"step.{i}", "distractor", "mark", poly, fg=col, value=d)
            sc.cv.line([[xs[i] + bw / 2, sy.y(prev)], [x - bw / 2, sy.y(prev)]], "#6b7280", 1.2, dash=[4, 3], z=0.8)
            txt = f"+{d:,}" if d > 0 else (f"({-d:,})" if acct else f"-{-d:,}")
            sc.label(f"step.{i}.val", x, sy.y(hi) - 8, txt, size=fs, color=INK, ha="center", va="bottom", value=d)
            sc.label(f"x.step.{i}", x, PB + 12, st["label"], size=fs, color=INK, ha="center")
            prev += d
        x = xs[n + 1]
        sc.cv.line([[xs[n] + bw / 2, sy.y(prev)], [x - bw / 2, sy.y(prev)]], "#6b7280", 1.2, dash=[4, 3], z=0.8)
        poly = sc.cv.rect(x - bw / 2, sy.y(tot[-1]), bw, PB - sy.y(tot[-1]), fill="#475569", z=1)
        sc.add("close", "distractor", "mark", poly, fg="#475569", value=tot[-1])
        sc.label("x.close", x, PB + 12, "Closing", size=fs, color=INK, ha="center")
        return sc.finish()


# =========================================================================== truncated axis
AXES = [(900, 1000, 20), (2400, 2600, 50), (70, 100, 5), (9000, 10000, 200), (440, 500, 10), (150, 200, 10)]


class BrokenTruncatedAxis(Subtype):
    domain, name = "charts", "broken_truncated_axis"

    @staticmethod
    def _read_tol(lo: float, hi: float, step: float) -> float:
        return max(2.0 * (hi - lo) / (PB - PT), 0.1 * step)

    def build(self, rng: Rng, tier: str) -> dict:
        t = T[tier]
        n = [4, 5, 6, 8][t]
        lo, hi, step = rng.choice(AXES)
        span = hi - lo
        r = self._read_tol(lo, hi, step)
        cats = rng.sample(ENTITY_NAMES, n)
        min_sep = max(6 * r, [0.30, 0.22, 0.15, 0.10][t] * span)
        for _ in range(300):
            q = max(1, int(round(span / 100)))  # value quantum keeps numbers natural for the axis
            vals = {c: lo + q * rng.randint(int(0.10 * span / q), int(0.80 * span / q)) for c in cats}
            a, b = rng.sample(cats, 2)
            if vals[a] < vals[b]:
                a, b = b, a
            if vals[a] - vals[b] < min_sep or len(set(vals.values())) < n:
                continue
            text = (f"Reading values from the y-axis, what is the value of {a} minus the value of {b}? "
                    "Answer with a number." + EVIDENCE_PREFIX + f"the bar for {a}.")
            return {"title": "Uptime score by cluster", "categories": cats, "values": vals,
                    "axis": {"lo": lo, "hi": hi, "step": step}, "question": {"text": text, "a": a, "b": b},
                    "knobs": {"n_bars": n, "truncation_frac": round(lo / hi, 4), "sep_frac": round((vals[a] - vals[b]) / span, 4)},
                    "style": {"font": [15, 14, 13, 12][t], "color": rng.choice(PALETTE[:5])}}
        raise Resample("no separable bar pair")

    def mutate(self, spec: dict, rng: Rng) -> tuple[dict, str]:
        ax, a, b = spec["axis"], spec["question"]["a"], spec["question"]["b"]
        span = ax["hi"] - ax["lo"]
        r = self._read_tol(ax["lo"], ax["hi"], ax["step"])
        q = max(1, int(round(span / 100)))
        d = math.ceil(max(8 * r, 0.08 * span, 6 / ((PB - PT) / span)) / q) * q
        va, vb = spec["values"][a], spec["values"][b]
        cands = [v for v in (va + d, va - d, va + 2 * d, va - 2 * d)
                 if v - vb >= 6 * r and ax["lo"] + 0.08 * span <= v <= ax["hi"] - 0.04 * span
                 and v not in spec["values"].values()]
        if not cands:
            raise Resample("no in-range bar edit")
        s = clone(spec)
        s["values"][a] = rng.choice(cands)
        return s, f"value of {a}: {va} -> {s['values'][a]}"

    def solve(self, spec: dict) -> Solution:
        a, b = spec["question"]["a"], spec["question"]["b"]
        v = spec["values"][a] - spec["values"][b]
        return Solution("numeric_tolerance", fmt_num(v), f"bar.{a}", hops=3, numeric_value=float(v), tol_key="diff")

    def render(self, spec: dict, ctx) -> Draft:
        sc = Scene(W, H)
        fs, col = spec["style"]["font"], spec["style"]["color"]
        ax = spec["axis"]
        lo, hi, step = ax["lo"], ax["hi"], ax["step"]
        y_base = PB - 34  # room for the axis-break glyph below the truncated baseline
        sy = Lin(lo, hi, y_base, PT)
        _header(sc, spec["title"], f"Note: the vertical axis is truncated and starts at {lo:,}, not zero.")
        ticks = [(v, f"{v:,}") for v in range(lo, hi + 1, step)]
        _y_ticks(sc, "y", ticks, sy, "left", fs)
        sc.cv.line([[PL, PT], [PL, y_base]], INK, 1.5, z=2)
        zz = [[PL, y_base], [PL - 7, y_base + 6], [PL + 7, y_base + 14], [PL - 7, y_base + 22], [PL, y_base + 28], [PL, PB]]
        sc.cv.line(zz, INK, 1.5, z=2)
        sc.cv.line([[PL, PB], [PR, PB]], INK, 1.5, z=2)
        slot, xs = _slots(len(spec["categories"]))
        bw = min(slot * 0.5, 90)
        for c, x in zip(spec["categories"], xs):
            v = spec["values"][c]
            poly = sc.cv.rect(x - bw / 2, sy.y(v), bw, PB - sy.y(v), fill=col, z=1)
            sc.add(f"bar.{c}", "distractor", "mark", poly, fg=col, value=v)
            sc.label(f"x.{c}", x, PB + 12, c, size=fs, color=INK, ha="center")
        r = self._read_tol(lo, hi, step)
        sc.tolerances["diff"] = (2 * r, f"2 reads x max(2px x {(hi - lo) / (y_base - PT):.4f} units/px, 0.1 x tick step {step})")
        sc.need_delta("top", f"bar.{spec['question']['a']}", f"bar.{spec['question']['b']}")
        return sc.finish()


# =========================================================================== small multiples
AXIS_POOL = [40, 60, 80, 100, 150, 200, 300, 400, 600, 800]


def _peaks(spec: dict) -> dict[str, float]:
    return {p: max(spec["values"][p]) for p in spec["panels"]}


def _sm_winner(spec: dict, margin: float = 1.12):
    pk = sorted(((v, p) for p, v in _peaks(spec).items()), reverse=True)
    return pk[0][1] if pk[0][0] >= margin * pk[1][0] else None


class SmallMultiplesGrid(Subtype):
    domain, name = "charts", "small_multiples_grid"

    def build(self, rng: Rng, tier: str) -> dict:
        t = T[tier]
        n, m = [4, 4, 6, 6][t], [5, 6, 7, 8][t]
        for _ in range(400):
            panels = rng.sample(ENTITY_NAMES, n)
            amax = dict(zip(panels, rng.sample(AXIS_POOL, n)))
            values = {}
            big = max(panels, key=lambda p: amax[p])
            for p in panels:
                q = amax[p] / 20
                # The widest-axis panel stays visually low, so that "largest tick label wins" is not a shortcut
                # and a single-point edit inside its own axis can still overtake the leader.
                fr = [rng.randint(2, 6) if p == big else rng.randint(3, 13) for _ in range(m)]
                pi = rng.randint(0, m - 1)
                fr[pi] = min(18, max(fr) + rng.randint(2, 3 if p == big else 5))
                values[p] = [fmt_f(q * f) for f in fr]
            spec = {"panels": panels, "axis_max": amax, "values": values}
            win = _sm_winner(spec)
            if win is None:
                continue
            best = max(values[win])
            if not any(amax[p] * 0.95 >= 1.12 * best for p in panels if p != win):
                continue  # a single-point edit must be able to dethrone the winner inside its own axis
            frac = {p: max(values[p]) / amax[p] for p in panels}
            trap = max(frac, key=lambda p: (frac[p], p)) != win
            if t >= 1 and not trap:
                continue
            text = ("Each panel has its own y-axis scale. Which panel's series reaches the highest peak value? "
                    "Answer with the panel name." + EVIDENCE_PREFIX + "the highest point of that panel's line.")
            spec.update({"title": "Latency p95 by service (ms) - independent axes", "question": {"text": text},
                         "knobs": {"n_panels": n, "points_per_panel": m, "visual_trap": int(trap)},
                         "style": {"font": [14, 13, 12, 12][t], "color": rng.choice(PALETTE[:5])}})
            return spec
        raise Resample("no small-multiples layout with a unique peak")

    def mutate(self, spec: dict, rng: Rng) -> tuple[dict, str]:
        old = _sm_winner(spec)
        best = max(spec["values"][old])
        cands = []
        for p in spec["panels"]:
            if p == old:
                continue
            q = spec["axis_max"][p] / 20
            i = spec["values"][p].index(max(spec["values"][p]))
            for f in range(19, 0, -1):
                if q * f >= 1.12 * best and q * f > spec["values"][p][i]:
                    s = clone(spec)
                    s["values"][p][i] = fmt_f(q * f)
                    cands.append((s, f"point {i + 1} of panel {p}: {spec['values'][p][i]} -> {fmt_f(q * f)}"))
        if not cands:
            raise Resample("no panel can overtake the winner within its own axis")
        return rng.choice(cands)

    def solve(self, spec: dict) -> Solution:
        win = _sm_winner(spec)
        if win is None:
            raise Resample("ambiguous peak")
        return Solution("exact_string", win, f"peak.{win}", hops=len(spec["panels"]) + 1, answer_space=list(spec["panels"]))

    def render(self, spec: dict, ctx) -> Draft:
        sc = Scene(W, H)
        fs, col = spec["style"]["font"], spec["style"]["color"]
        _header(sc, spec["title"], "Six-week trend per service. Compare values, not line heights.")
        n = len(spec["panels"])
        cols = 2 if n == 4 else 3
        rows = n // cols
        gx0, gx1, gy0, gy1 = 60, W - 40, 112, H - 30
        cw, ch = (gx1 - gx0) / cols, (gy1 - gy0) / rows
        for idx, p in enumerate(spec["panels"]):
            cx0, cy0 = gx0 + cw * (idx % cols), gy0 + ch * (idx // cols)
            x0, x1, y0, y1 = cx0 + 62, cx0 + cw - 24, cy0 + 44, cy0 + ch - 34
            sc.label(f"panel.{p}.title", x0, cy0 + 12, p, size=fs + 2, weight="bold", color=INK)
            amax = spec["axis_max"][p]
            sy = Lin(0, amax, y1, y0)
            _y_ticks(sc, f"y.{p}", [(amax * i / 4, fmt_num(amax * i / 4)) for i in range(5)], sy, "left", fs - 1, x0=x0, x1=x1)
            _frame(sc, x0, x1, y0, y1)
            vals = spec["values"][p]
            xs = [x0 + (x1 - x0) * (i + 0.5) / len(vals) for i in range(len(vals))]
            pts = [[x, sy.y(v)] for x, v in zip(xs, vals)]
            sc.cv.line(pts, col, 2.2, z=2)
            pi = vals.index(max(vals))
            for i, (x, y) in enumerate(pts):
                poly = sc.cv.circle(x, y, 5.5, fill=col, z=2.5)
                if i == pi:
                    sc.add(f"peak.{p}", "distractor", "mark", poly, fg=col, value=vals[i],
                           evidence=g.rect_polygon(x - 16, y - 16, 32, 32))
        return sc.finish()


def fmt_f(v: float) -> float | int:
    """Store whole numbers as ints so the canonical JSON never carries 60.0 vs 60 ambiguity."""
    v = round(v, 4)
    return int(v) if float(v).is_integer() else v


SUBTYPES: list[Subtype] = [DualAxisMismatch(), LogScaleTrap(), StackedWaterfall(), BrokenTruncatedAxis(), SmallMultiplesGrid()]
