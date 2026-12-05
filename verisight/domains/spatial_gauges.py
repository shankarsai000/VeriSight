"""Spatial reasoning: multi-needle industrial gauges, warehouse grid floorplans, 2.5D crate stacks.

Ground truth: zone lookup / scale inversion (gauge), breadth-first search
(floorplan), plane-partition sum (stacks).
"""
from __future__ import annotations

import math
from collections import deque

from verisight.core import geometry as g
from verisight.core.rng import Rng
from verisight.domains.base import EVIDENCE_PREFIX, INK, MUTED, Resample, Solution, Subtype, clone, fmt_num
from verisight.render.canvas import Draft, Scene

T = {"easy": 0, "medium": 1, "hard": 2, "adversarial": 3}
W, H = 1280, 800


def _title(sc: Scene, title: str, sub: str) -> None:
    sc.label("title", 40, 22, title, size=20, weight="bold", color=INK)
    sc.label("subtitle", 40, 52, sub, size=13, color=MUTED)


# =========================================================================== gauge
ZONE_RGB = {"green": "#16a34a", "amber": "#f59e0b", "red": "#dc2626"}
NEEDLE_RGB = ["#1d4ed8", "#111827", "#7e22ce"]
SCALES = [(0, 100), (0, 200), (20, 120), (0, 50), (100, 600), (0, 10)]
DIALS = [(135, 270), (150, 240), (120, 300), (180, 180), (160, 220)]
CX, CY, R = 640, 450, 300


def _ang(spec: dict, v: float) -> float:
    s = spec["scale"]
    return s["start_deg"] + s["sweep_deg"] * (v - s["vmin"]) / (s["vmax"] - s["vmin"])


def _zone_of(spec: dict, v: float) -> str:
    for z in spec["zones"]:
        if z["from"] <= v < z["to"] or (v == z["to"] == spec["scale"]["vmax"]):
            return z["color"]
    raise Resample("needle outside every zone")


def _bound_gap_deg(spec: dict, v: float) -> float:
    s = spec["scale"]
    inner = [z["from"] for z in spec["zones"][1:]]
    return min(abs(v - b) for b in inner) * s["sweep_deg"] / (s["vmax"] - s["vmin"])


class MultiNeedleGauge(Subtype):
    domain, name = "spatial_gauges", "multi_needle_gauge"

    def build(self, rng: Rng, tier: str) -> dict:
        t = T[tier]
        vmin, vmax = rng.choice(SCALES)
        start, sweep = rng.choice(DIALS if t else DIALS[:2])
        span = vmax - vmin
        major = span / 10
        minor = major / 5
        order = ["green", "amber", "red"] if t < 2 else rng.shuffled(["green", "amber", "red"])
        b1, b2 = rng.randint(3, 5), rng.randint(6, 8)
        cuts = [vmin, vmin + b1 * major, vmin + b2 * major, vmax]
        zones = [{"color": c, "from": _n(cuts[i]), "to": _n(cuts[i + 1])} for i, c in enumerate(order)]
        n_needles = [2, 2, 3, 3][t]
        names = rng.sample(["P1", "P2", "P3", "T1", "T2", "F1"], n_needles)
        lengths = rng.shuffled([232, 185, 140][:n_needles]) if t >= 1 else [232, 185]
        kind = "read" if (t >= 2 and rng.chance(0.5)) else "zone"
        min_gap = [12, 8, 5, 3][t]
        spec = {"scale": {"vmin": vmin, "vmax": vmax, "start_deg": start, "sweep_deg": sweep, "major": _n(major),
                          "minor": _n(minor)}, "zones": zones, "needles": {}}
        for _ in range(300):
            vals = [_n(vmin + rng.randint(2, 98) * minor / 2) for _ in names]
            angs = [_ang(spec, v) for v in vals]
            if min((abs(a - b) for i, a in enumerate(angs) for b in angs[i + 1:]), default=99) < 14:
                continue
            if any(_bound_gap_deg(spec, v) < min_gap for v in vals):
                continue
            spec["needles"] = {nm: {"value": v, "len": ln, "color": NEEDLE_RGB[i]}
                               for i, (nm, v, ln) in enumerate(zip(names, vals, lengths))}
            break
        else:
            raise Resample("could not place needles")
        q = rng.choice(names)
        if kind == "zone":
            text = (f"The legend maps needle colours to sensors. In which coloured zone of the outer ring does the "
                    f"{q} needle point: green, amber or red? Answer with the colour."
                    + EVIDENCE_PREFIX + f"the {q} needle itself.")
        else:
            text = (f"The legend maps needle colours to sensors. What value does the {q} needle indicate on the dial "
                    "scale? Answer with a number." + EVIDENCE_PREFIX + f"the {q} needle itself.")
        spec.update({"question": {"text": text, "kind": kind, "needle": q},
                     "knobs": {"n_needles": n_needles, "needle_len": spec["needles"][q]["len"], "start_deg": start,
                               "sweep_deg": sweep, "zone_order": "-".join(order), "qkind": kind, "min_gap_deg": min_gap,
                               "boundary_gap_deg": round(_bound_gap_deg(spec, spec["needles"][q]["value"]), 2)},
                     "style": {"font": [16, 15, 14, 13][t]}})
        return spec

    def mutate(self, spec: dict, rng: Rng) -> tuple[dict, str]:
        q, sc_ = spec["question"]["needle"], spec["scale"]
        span, minor = sc_["vmax"] - sc_["vmin"], sc_["minor"]
        old = spec["needles"][q]["value"]
        others = [_ang(spec, n["value"]) for k, n in spec["needles"].items() if k != q]
        gap_req = spec["knobs"]["min_gap_deg"]
        cands = []
        for k in range(2, 99):
            v = _n(sc_["vmin"] + k * minor / 2)
            if abs(v - old) < 0.08 * span or _bound_gap_deg(spec, v) < gap_req:
                continue
            if any(abs(_ang(spec, v) - a) < 14 for a in others):
                continue
            if spec["question"]["kind"] == "zone" and _zone_of(spec, v) == _zone_of(spec, old):
                continue
            cands.append(v)
        if not cands:
            raise Resample("no valid needle rotation")
        # prefer the smallest rotation that still flips the answer (minimal edit)
        cands.sort(key=lambda v: abs(v - old))
        nv = rng.choice(cands[: max(1, len(cands) // 3)])
        s = clone(spec)
        s["needles"][q]["value"] = nv
        return s, f"needle {q} rotated: {fmt_num(old)} -> {fmt_num(nv)}"

    def solve(self, spec: dict) -> Solution:
        q = spec["question"]["needle"]
        v = spec["needles"][q]["value"]
        if spec["question"]["kind"] == "zone":
            return Solution("exact_string", _zone_of(spec, v), f"needle.{q}", hops=2, answer_space=["green", "amber", "red"])
        return Solution("numeric_tolerance", fmt_num(v), f"needle.{q}", hops=2, numeric_value=float(v), tol_key="dial")

    def render(self, spec: dict, ctx) -> Draft:
        sc = Scene(W, H)
        fs, s = spec["style"]["font"], spec["scale"]
        _title(sc, "Compressor station - combined dial", "One scale, several sensors. Needle colours are listed in the legend.")
        sc.cv.circle(CX, CY, R + 22, fill="#f3f4f6", stroke="#9ca3af", lw=2, z=0.5, n=120)
        for z in spec["zones"]:
            sc.cv.ring_segment(CX, CY, R - 26, R, _ang(spec, z["from"]), _ang(spec, z["to"]), ZONE_RGB[z["color"]], z=1, step=0.5)
        n_minor = int(round((s["vmax"] - s["vmin"]) / s["minor"]))
        for i in range(n_minor + 1):
            v = s["vmin"] + i * s["minor"]
            a = math.radians(_ang(spec, v))
            is_major = i % 5 == 0
            r0 = R - (58 if is_major else 44)
            sc.cv.line([[CX + r0 * math.cos(a), CY + r0 * math.sin(a)], [CX + (R - 30) * math.cos(a), CY + (R - 30) * math.sin(a)]],
                       INK, 2.4 if is_major else 1.2, z=1.5)
            if is_major:
                sc.label(f"tick.{i // 5}", CX + (R - 82) * math.cos(a), CY + (R - 82) * math.sin(a), fmt_num(v),
                         role="axis_tick", size=fs, color=INK, bg="#f3f4f6", ha="center", va="center", weight="bold", value=_n(v))
        for bi, z in enumerate(spec["zones"][1:]):
            a = math.radians(_ang(spec, z["from"]))
            bx, by = CX + (R - 13) * math.cos(a), CY + (R - 13) * math.sin(a)
            sc.add(f"zonebound.{bi}", "container", "region", g.rect_polygon(bx - 3, by - 3, 6, 6), value=z["from"])
        q = spec["question"]["needle"]
        for nm, nd in sorted(spec["needles"].items(), key=lambda kv: -kv[1]["len"]):
            a = math.radians(_ang(spec, nd["value"]))
            ux, uy = math.cos(a), math.sin(a)
            tip = [CX + nd["len"] * ux, CY + nd["len"] * uy]
            back = [CX - 26 * ux, CY - 26 * uy]
            poly = [[back[0] - uy * 5, back[1] + ux * 5], [tip[0] - uy * 1.6, tip[1] + ux * 1.6],
                    [tip[0] + uy * 1.6, tip[1] - ux * 1.6], [back[0] + uy * 5, back[1] - ux * 5]]
            sc.cv.polygon(poly, fill=nd["color"], z=3)
            sc.add(f"needle.{nm}", "distractor", "mark", poly, fg=nd["color"], bg="#f3f4f6", value=nd["value"],
                   evidence=g.thick_segment_polygon([CX + 34 * ux, CY + 34 * uy], tip, 18))
            rx, ry = CX + (R - 13) * ux, CY + (R - 13) * uy
            sc.add(f"aim.{nm}", "container", "region", g.rect_polygon(rx - 3, ry - 3, 6, 6))
            if nm == q:
                for bi in range(len(spec["zones"]) - 1):
                    sc.need_delta("center_dist", f"aim.{nm}", f"zonebound.{bi}")
        sc.cv.circle(CX, CY, 20, fill="#374151", stroke="#111827", lw=2, z=4)
        ly = 120
        for nm, nd in spec["needles"].items():
            sc.cv.rect(1040, ly - 4, 34, 8, fill=nd["color"])
            sc.label(f"legend.{nm}", 1086, ly, nm, role="legend", size=fs + 1, color=INK, va="center", weight="bold")
            ly += 34
        arc_px = math.radians(s["sweep_deg"]) * (R - 30)
        span = s["vmax"] - s["vmin"]
        tol = max(2.0 * span / arc_px, 0.5 * s["minor"])
        sc.tolerances["dial"] = (tol, f"max(2px x {span / arc_px:.4f} units/px along the tick arc, half a minor tick = {0.5 * s['minor']})")
        return sc.finish()


def _n(v: float):
    v = round(float(v), 4)
    return int(v) if v.is_integer() else v


# =========================================================================== warehouse
def _bfs(spec: dict) -> dict[str, int]:
    cols, rows = spec["grid"]
    blocked = {tuple(map(int, k.split(","))) for k in spec["racks"]}
    start = tuple(spec["forklift"])
    dist = {start: 0}
    dq = deque([start])
    while dq:
        c, r = dq.popleft()
        for dc, dr in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            n = (c + dc, r + dr)
            if 0 <= n[0] < cols and 0 <= n[1] < rows and n not in blocked and n not in dist:
                dist[n] = dist[(c, r)] + 1
                dq.append(n)
    return {name: dist.get(tuple(cell), 10 ** 6) for name, cell in spec["docks"].items()}


def _nearest(spec: dict, margin: int):
    d = sorted((v, k) for k, v in _bfs(spec).items())
    if d[-1][0] >= 10 ** 6 or d[1][0] - d[0][0] < margin:
        return None
    return d[0][1], d[0][0]


class WarehouseFloorplan(Subtype):
    domain, name = "spatial_gauges", "warehouse_floorplan"

    def build(self, rng: Rng, tier: str) -> dict:
        t = T[tier]
        cols, rows = [(7, 5), (8, 6), (10, 7), (12, 8)][t]
        n_docks, density, margin = [2, 3, 3, 4][t], [0.16, 0.22, 0.26, 0.30][t], [3, 2, 1, 1][t]
        cells = [(c, r) for c in range(cols) for r in range(rows)]
        for _ in range(400):
            pick = rng.sample(cells, n_docks + 1)
            racks = [c for c in cells if c not in pick and rng.chance(density)]
            spec = {"grid": [cols, rows], "forklift": list(pick[0]), "margin": margin,
                    "docks": {f"D{i + 1}": list(c) for i, c in enumerate(pick[1:])},
                    "racks": {f"{c},{r}": 1 for c, r in racks}}
            near = _nearest(spec, margin)
            if near is None or near[1] < [3, 4, 6, 8][t]:
                continue
            text = ("The forklift (orange circle marked F) moves one cell per move: up, down, left or right. It cannot "
                    "enter dark rack cells or leave the grid. Which dock can it reach in the fewest moves? Answer with "
                    "the dock label." + EVIDENCE_PREFIX + "that dock's cell.")
            spec.update({"question": {"text": text},
                         "knobs": {"cols": cols, "rows": rows, "n_docks": n_docks, "clutter_count": len(racks),
                                   "shortest_moves": near[1]},
                         "style": {"font": [16, 15, 14, 13][t]}})
            return spec
        raise Resample("no floorplan with a unique nearest dock")

    def mutate(self, spec: dict, rng: Rng) -> tuple[dict, str]:
        cols, rows = spec["grid"]
        old = _nearest(spec, spec["margin"])
        taken = {tuple(spec["forklift"])} | {tuple(v) for v in spec["docks"].values()}
        cands = []
        for c in range(cols):
            for r in range(rows):
                if (c, r) in taken:
                    continue
                s = clone(spec)
                key = f"{c},{r}"
                if key in s["racks"]:
                    del s["racks"][key]
                    desc = f"rack removed at column {c + 1}, row {r + 1}"
                else:
                    s["racks"][key] = 1
                    desc = f"rack added at column {c + 1}, row {r + 1}"
                new = _nearest(s, spec["margin"])
                if new is not None and new[0] != old[0]:
                    cands.append((s, desc))
        if not cands:
            raise Resample("no single rack edit changes the nearest dock")
        return rng.choice(cands)

    def solve(self, spec: dict) -> Solution:
        near = _nearest(spec, spec["margin"])
        if near is None:
            raise Resample("nearest dock ambiguous")
        return Solution("exact_string", near[0], f"dock.{near[0]}", hops=near[1], answer_space=sorted(spec["docks"]))

    def render(self, spec: dict, ctx) -> Draft:
        sc = Scene(W, H)
        fs = spec["style"]["font"]
        cols, rows = spec["grid"]
        _title(sc, "Warehouse floor - aisle map", "Dark cells are racks (blocked). White cells are open aisle.")
        cell = min((W - 160) / cols, (H - 170) / rows)
        x0, y0 = (W - cell * cols) / 2, 110 + ((H - 150) - cell * rows) / 2
        sc.cv.rect(x0, y0, cell * cols, cell * rows, fill="#ffffff", stroke=INK, lw=2.5, z=0.5)
        for c in range(1, cols):
            sc.cv.line([[x0 + c * cell, y0], [x0 + c * cell, y0 + rows * cell]], "#9ca3af", 1, z=0.6)
        for r in range(1, rows):
            sc.cv.line([[x0, y0 + r * cell], [x0 + cols * cell, y0 + r * cell]], "#9ca3af", 1, z=0.6)
        for key in spec["racks"]:
            c, r = map(int, key.split(","))
            poly = sc.cv.rect(x0 + c * cell + 5, y0 + r * cell + 5, cell - 10, cell - 10, fill="#334155", radius=4, z=1)
            sc.add(f"rack.{c}.{r}", "distractor", "mark", poly, fg="#334155", value="rack")
        fc, fr = spec["forklift"]
        fx, fy = x0 + (fc + 0.5) * cell, y0 + (fr + 0.5) * cell
        poly = sc.cv.circle(fx, fy, cell * 0.36, fill="#c2410c", z=2)
        sc.add("forklift", "container", "mark", poly, fg="#c2410c", value="F")
        sc.label("forklift.text", fx, fy, "F", size=fs + 2, color="#ffffff", bg="#c2410c", ha="center", va="center", weight="bold", z=3)
        for name, (c, r) in spec["docks"].items():
            px, py = x0 + c * cell, y0 + r * cell
            sc.cv.rect(px + 4, py + 4, cell - 8, cell - 8, fill="#dbeafe", stroke="#1d4ed8", lw=2.5, radius=6, z=1)
            sc.add(f"dock.{name}", "distractor", "region", g.rect_polygon(px, py, cell, cell), value=name)
            sc.label(f"dock.{name}.text", px + cell / 2, py + cell / 2, name, size=fs + 1, color="#1e3a8a", bg="#dbeafe",
                     ha="center", va="center", weight="bold", z=3)
        return sc.finish()


# =========================================================================== crate stacks
def _pp_ok(hm: list[list[int]]) -> bool:
    """Plane partition: heights never increase toward the viewer, so every column top is visible."""
    for i, row in enumerate(hm):
        for j, h in enumerate(row):
            if h < 0 or (i + 1 < len(hm) and hm[i + 1][j] > h) or (j + 1 < len(row) and row[j + 1] > h):
                return False
    return True


def _count(hm: list[list[int]]) -> int:
    return sum(sum(r) for r in hm)


CRATE_TONES = [("#fcd34d", "#f59e0b", "#b45309"), ("#93c5fd", "#3b82f6", "#1d4ed8"), ("#86efac", "#22c55e", "#15803d")]


class OccludedInventoryStack(Subtype):
    domain, name = "spatial_gauges", "occluded_inventory_stack"

    def build(self, rng: Rng, tier: str) -> dict:
        t = T[tier]
        n_p = [2, 2, 3, 3][t]
        a, b = [(2, 2), (3, 2), (3, 3), (3, 3)][t]
        hmax = [2, 3, 4, 4][t]
        lo, hi = [(5, 8), (8, 13), (12, 20), (16, 26)][t]
        names = [f"P{i + 1}" for i in range(n_p)]
        pallets = {}
        for nm in names:
            for _ in range(500):
                hm = [[0] * b for _ in range(a)]
                for i in range(a):
                    for j in range(b):
                        cap = min(hmax, hm[i - 1][j] if i else hmax, hm[i][j - 1] if j else hmax)
                        hm[i][j] = rng.randint(max(0, cap - 2), cap)
                if lo <= _count(hm) <= hi and _pp_ok(hm) and hm[0][0] > 0:
                    pallets[nm] = hm
                    break
            else:
                raise Resample("no stack in the requested count range")
        q = rng.choice(names)
        text = ("Crates are identical cubes. Every crate rests on the pallet or directly on another crate, and stacks "
                f"never get taller toward the viewer, so no crate is completely hidden. How many crates are on pallet {q}? "
                "Answer with a number." + EVIDENCE_PREFIX + f"any crate on pallet {q}.")
        return {"pallets": pallets, "question": {"text": text, "pallet": q},
                "knobs": {"n_pallets": n_p, "footprint": f"{a}x{b}", "max_height": hmax, "crate_count": _count(pallets[q]),
                          "occlusion_count": sum(max(0, h - 1) for r in pallets[q] for h in r)},
                "style": {"font": [16, 15, 14, 13][t], "size": [62, 54, 44, 44][t]}}

    def mutate(self, spec: dict, rng: Rng) -> tuple[dict, str]:
        q = spec["question"]["pallet"]
        hm = spec["pallets"][q]
        cands = []
        for i in range(len(hm)):
            for j in range(len(hm[0])):
                for d in (1, -1):
                    s = clone(spec)
                    s["pallets"][q][i][j] += d
                    if _pp_ok(s["pallets"][q]) and s["pallets"][q][0][0] > 0 and s["pallets"][q][i][j] <= spec["knobs"]["max_height"] + 1:
                        cands.append((s, f"pallet {q}: crate {'added to' if d > 0 else 'removed from'} column ({i + 1},{j + 1})"))
        if not cands:
            raise Resample("no crate can be added or removed")
        return rng.choice(cands)

    def solve(self, spec: dict) -> Solution:
        q = spec["question"]["pallet"]
        n = _count(spec["pallets"][q])
        return Solution("numeric_tolerance", str(n), f"pallet.{q}", hops=n, numeric_value=float(n), abs_tol=0.01)

    def render(self, spec: dict, ctx) -> Draft:
        sc = Scene(W, H)
        fs, s = spec["style"]["font"], spec["style"]["size"]
        _title(sc, "Inventory bay - pallet count sheet", "Isometric view. All crates are the same size.")
        names = list(spec["pallets"])
        cx30, sy30 = s * math.cos(math.radians(30)), s * math.sin(math.radians(30))
        for pi, nm in enumerate(names):
            hm = spec["pallets"][nm]
            a, b = len(hm), len(hm[0])
            top, left, right = CRATE_TONES[pi % 3]
            ox = W * (pi + 0.5) / len(names) - (a - b) * cx30 / 2
            oy = 430 - (a + b) * sy30 / 2 + 60

            def P(i: float, j: float, k: float) -> list[float]:
                return [ox + (i - j) * cx30, oy + (i + j) * sy30 - k * s]

            base = [P(-0.15, -0.15, 0), P(a + 0.15, -0.15, 0), P(a + 0.15, b + 0.15, 0), P(-0.15, b + 0.15, 0)]
            sc.cv.polygon(base, fill="#d6d3d1", stroke="#57534e", lw=1.5, z=1)
            pts = list(base)
            for i in range(a):
                for j in range(b):
                    for k in range(hm[i][j]):
                        t_ = [P(i, j, k + 1), P(i + 1, j, k + 1), P(i + 1, j + 1, k + 1), P(i, j + 1, k + 1)]
                        l_ = [P(i, j + 1, k + 1), P(i + 1, j + 1, k + 1), P(i + 1, j + 1, k), P(i, j + 1, k)]
                        r_ = [P(i + 1, j, k + 1), P(i + 1, j + 1, k + 1), P(i + 1, j + 1, k), P(i + 1, j, k)]
                        z = 2 + (i + j) * 0.1 + k * 0.01
                        sc.cv.polygon(l_, fill=left, stroke="#1c1917", lw=1.4, z=z)
                        sc.cv.polygon(r_, fill=right, stroke="#1c1917", lw=1.4, z=z)
                        sc.cv.polygon(t_, fill=top, stroke="#1c1917", lw=1.4, z=z)
                        pts += t_ + l_ + r_
            crates = [p for p in pts[4:]] or pts
            sc.add(f"pallet.{nm}", "distractor", "region", g.convex_hull(crates), value=_count(hm))
            lx, ly = P(a, b, 0)
            sc.label(f"pallet.{nm}.text", lx, ly + 34, f"Pallet {nm}", size=fs + 2, color=INK, ha="center", va="top", weight="bold")
        return sc.finish()


SUBTYPES: list[Subtype] = [MultiNeedleGauge(), WarehouseFloorplan(), OccludedInventoryStack()]
