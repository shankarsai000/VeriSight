"""Topological diagrams: conditional flowcharts, weighted DAG pipelines, crossed-bus routing.

Answers come from executing the graph (simulate the flowchart, enumerate DAG
paths, follow the wire map) - never from the drawing.
"""
from __future__ import annotations

from verisight.core import geometry as g
from verisight.core.rng import Rng
from verisight.domains.base import (EVIDENCE_PREFIX, ENTITY_NAMES, INK, MUTED, PALETTE, Resample, Solution, Subtype,
                                    clone, fmt_num)
from verisight.render.canvas import Draft, Scene

T = {"easy": 0, "medium": 1, "hard": 2, "adversarial": 3}
W, H = 1280, 800
COMPLEMENT = {">": "<=", "<=": ">", "<": ">=", ">=": "<"}
SYMBOL = {">": ">", "<": "<", ">=": "≥", "<=": "≤"}
CMP = {">": lambda a, b: a > b, "<": lambda a, b: a < b, ">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b}


def _title(sc: Scene, title: str, sub: str) -> None:
    sc.label("title", 40, 22, title, size=20, weight="bold", color=INK)
    sc.label("subtitle", 40, 52, sub, size=13, color=MUTED)


# =========================================================================== flowchart
def _run_flow(spec: dict) -> tuple[str, int, list[str]]:
    x, node, hops, path = spec["start"], spec["root"], 0, []
    while spec["nodes"][node]["type"] == "decision":
        nd = spec["nodes"][node]
        path.append(node)
        branch = "yes" if CMP[nd["cmp"]](x, nd["thr"]) else "no"
        x += nd[f"{branch}_op"]
        node = nd[branch]
        hops += 1
    return node, hops, path


class ConditionalFlowchart(Subtype):
    domain, name = "topologies", "conditional_flowchart"

    def build(self, rng: Rng, tier: str) -> dict:
        t = T[tier]
        n_dec, max_depth = [2, 3, 5, 7][t], [2, 3, 4, 4][t]
        for _ in range(200):
            # grow a random binary tree: leaves are terminals, internal nodes are decisions
            children: dict[str, list[str]] = {}
            depth = {"n0": 0}
            leaves, counter = ["n0"], 1
            ok = True
            for _i in range(n_dec):
                open_ = [x for x in leaves if depth[x] < max_depth]
                if not open_:
                    ok = False
                    break
                pick = rng.choice(open_)
                leaves.remove(pick)
                kids = [f"n{counter}", f"n{counter + 1}"]
                counter += 2
                children[pick] = kids
                for k in kids:
                    depth[k] = depth[pick] + 1
                leaves += kids
            if not ok:
                continue
            start = rng.randint(20, 80)
            names = rng.sample(ENTITY_NAMES, len(leaves))
            nodes: dict[str, dict] = {}
            for i, lf in enumerate(sorted(leaves, key=lambda s: int(s[1:]))):
                nodes[lf] = {"type": "terminal", "name": names[i]}
            for nid, (a, b) in children.items():
                yes, no = (a, b) if rng.chance(0.5) else (b, a)
                op = lambda: (rng.choice([-1, 1]) * rng.randint(2, 6) * 5) if (t >= 1 and rng.chance([0, .35, .5, .6][t])) else 0  # noqa: E731
                nodes[nid] = {"type": "decision", "cmp": rng.choice(list(CMP)), "thr": 0, "yes": yes, "no": no,
                              "yes_side": "left" if yes == a else "right", "yes_op": op(), "no_op": op()}
            spec = {"start": start, "root": "n0", "nodes": nodes, "children": children}
            # thresholds: near the live value on the active path (hard), anywhere plausible elsewhere
            x, node = start, "n0"
            live = set()
            while nodes[node]["type"] == "decision":
                nd = nodes[node]
                live.add(node)
                off = rng.randint(1, [14, 9, 5, 3][t]) * rng.choice([-1, 1])
                if t == 3 and nd["cmp"] in (">=", "<=") and rng.chance(0.4):
                    off = 0  # boundary case: >= / <= with equality
                nd["thr"] = x + off
                branch = "yes" if CMP[nd["cmp"]](x, nd["thr"]) else "no"
                x += nd[f"{branch}_op"]
                node = nd[branch]
            for nid, nd in nodes.items():
                if nd["type"] == "decision" and nid not in live:
                    nd["thr"] = rng.randint(15, 95)
            if len(live) < min(n_dec, [2, 2, 3, 3][t]):
                continue
            text = (f"Start at the top with x = {start}. At each diamond take the Yes or No branch, and apply any "
                    "'x = x + k' or 'x = x - k' box you pass through before the next test. Which terminal (rounded box "
                    "at the end of a branch) do you reach? Answer with its name." + EVIDENCE_PREFIX + "that terminal box.")
            spec["question"] = {"text": text}
            spec["knobs"] = {"n_decisions": n_dec, "path_hops": len(live),
                             "ops_on_path": sum(1 for k in live for b in ("yes_op", "no_op") if nodes[k][b]), "max_depth": max_depth}
            spec["style"] = {"font": [15, 14, 13, 13][t]}
            return spec
        raise Resample("could not grow flowchart")

    def mutate(self, spec: dict, rng: Rng) -> tuple[dict, str]:
        _, _, path = _run_flow(spec)
        nid = rng.choice(path)
        s = clone(spec)
        old = s["nodes"][nid]["cmp"]
        s["nodes"][nid]["cmp"] = COMPLEMENT[old]
        thr = s["nodes"][nid]["thr"]
        return s, f"comparator of decision {nid}: x {old} {thr} -> x {COMPLEMENT[old]} {thr}"

    def solve(self, spec: dict) -> Solution:
        leaf, hops, _ = _run_flow(spec)
        names = sorted(nd["name"] for nd in spec["nodes"].values() if nd["type"] == "terminal")
        return Solution("exact_string", spec["nodes"][leaf]["name"], f"node.{leaf}", hops=hops, answer_space=names)

    def render(self, spec: dict, ctx) -> Draft:
        sc = Scene(W, H)
        fs = spec["style"]["font"]
        nodes, children = spec["nodes"], spec["children"]
        _title(sc, "Routing policy", "Diamonds are tests on x. Rounded boxes are terminals.")
        # in-order leaf slots -> x; depth -> y
        order: list[str] = []
        depth: dict[str, int] = {}

        def walk(n: str, d: int) -> None:
            depth[n] = d
            if n in children:
                walk(children[n][0], d + 1)
                walk(children[n][1], d + 1)
            else:
                order.append(n)

        walk(spec["root"], 0)
        slot = (W - 80) / len(order)
        xpos = {lf: 40 + slot * (i + 0.5) for i, lf in enumerate(order)}

        def place(n: str) -> float:
            if n not in xpos:
                xpos[n] = (place(children[n][0]) + place(children[n][1])) / 2
            return xpos[n]

        place(spec["root"])
        maxd = max(depth.values())
        row = min(150, (H - 220) / max(maxd, 1))
        ypos = {n: 150 + depth[n] * row for n in depth}
        DW, DH, TW, TH = 148, 64, 112, 40
        rx, ry = xpos[spec["root"]], ypos[spec["root"]]
        sc.cv.rect(rx - 70, 84, 140, 30, fill="#111827", radius=15)
        sc.label("start", rx, 99, f"START  x = {spec['start']}", size=fs, color="#ffffff", bg="#111827", ha="center",
                 va="center", weight="bold", value=spec["start"])
        sc.cv.arrow([rx, 114], [rx, ry - DH / 2], INK, 1.6)
        for nid, nd in nodes.items():
            x, y = xpos[nid], ypos[nid]
            if nd["type"] == "decision":
                poly = [[x, y - DH / 2], [x + DW / 2, y], [x, y + DH / 2], [x - DW / 2, y]]
                sc.cv.polygon(poly, fill="#eff6ff", stroke="#1d4ed8", lw=1.8, z=2)
                sc.add(f"node.{nid}", "container", "region", poly)
                sc.label(f"node.{nid}.text", x, y, f"x {SYMBOL[nd['cmp']]} {nd['thr']} ?", size=fs, color=INK, bg="#eff6ff",
                         ha="center", va="center", weight="bold", value=f"{nd['cmp']} {nd['thr']}")
                for branch in ("yes", "no"):
                    ch = nd[branch]
                    cx, cy = xpos[ch], ypos[ch] - (DH / 2 if nodes[ch]["type"] == "decision" else TH / 2)
                    left = cx < x
                    a = [x - DW / 4, y + DH / 4] if left else [x + DW / 4, y + DH / 4]
                    sc.cv.arrow(a, [cx, cy], INK, 1.6, z=1.5)
                    sc.edges.append({"source": nid, "target": ch, "branch": branch, "op": nd[f"{branch}_op"]})
                    lx, ly = a[0] + (cx - a[0]) * 0.2, a[1] + (cy - a[1]) * 0.2
                    sc.label(f"edge.{nid}.{branch}", lx + (-10 if left else 10), ly - 2, "Yes" if branch == "yes" else "No",
                             size=fs - 1, color="#047857" if branch == "yes" else "#b91c1c", ha="right" if left else "left",
                             va="center", weight="bold")
                    op = nd[f"{branch}_op"]
                    if op:
                        mx, my = a[0] + (cx - a[0]) * 0.62, a[1] + (cy - a[1]) * 0.62
                        txt = f"x = x {'+' if op > 0 else '-'} {abs(op)}"
                        tw, _ = sc.cv.measure(txt, fs - 1, "mono")
                        sc.cv.rect(mx - tw / 2 - 7, my - 12, tw + 14, 24, fill="#fef3c7", stroke="#b45309", lw=1.2, radius=4, z=2.5)
                        sc.label(f"op.{nid}.{branch}", mx, my, txt, size=fs - 1, color=INK, bg="#fef3c7", ha="center",
                                 va="center", weight="mono", value=op)
            else:
                poly = sc.cv.rect(x - TW / 2, y - TH / 2, TW, TH, fill="#ecfdf5", stroke="#047857", lw=1.8, radius=14, z=2)
                sc.add(f"node.{nid}", "distractor", "region", poly, value=nd["name"])
                sc.label(f"node.{nid}.text", x, y, nd["name"], size=fs, color=INK, bg="#ecfdf5", ha="center", va="center",
                         weight="bold")
        return sc.finish()


# =========================================================================== DAG pipeline
def _paths(spec: dict) -> list[tuple[int, list[str]]]:
    out_edges: dict[str, list[tuple[str, int]]] = {}
    for e in spec["edges"].values():
        out_edges.setdefault(e["s"], []).append((e["t"], e["w"]))
    res: list[tuple[int, list[str]]] = []

    def dfs(n: str, tot: int, path: list[str]) -> None:
        if n == "SINK":
            res.append((tot, path))
            return
        for nxt, w in sorted(out_edges.get(n, [])):
            dfs(nxt, tot + w, path + [nxt])

    dfs("SRC", 0, ["SRC"])
    return sorted(res)


def _unique_min(spec: dict, gap: int = 2):
    ps = _paths(spec)
    if len(ps) < 2 or ps[1][0] - ps[0][0] < gap:
        return None
    return ps[0]


class DagPipeline(Subtype):
    domain, name = "topologies", "dag_pipeline"

    def build(self, rng: Rng, tier: str) -> dict:
        t = T[tier]
        n_layers, width, fan = [2, 3, 3, 4][t], [2, 2, 3, 3][t], [2, 2, 2, 3][t]
        for _ in range(300):
            names = rng.sample(ENTITY_NAMES, n_layers * width)
            layers = [["SRC"]] + [names[i * width:(i + 1) * width] for i in range(n_layers)] + [["SINK"]]
            pairs: set[tuple[str, str]] = set()
            for a, b in zip(layers, layers[1:]):
                for s in a:
                    for d in rng.sample(b, min(len(b), rng.randint(1, fan))):
                        pairs.add((s, d))
                for d in b:
                    if not any(p[1] == d for p in pairs):
                        pairs.add((rng.choice(a), d))
            edges = {f"e{i}": {"s": s, "t": d, "w": rng.randint(2, 19) * 5 if t < 2 else rng.randint(8, 95)}
                     for i, (s, d) in enumerate(sorted(pairs))}
            spec = {"layers": layers, "edges": edges}
            best = _unique_min(spec)
            if best is None or len(_paths(spec)) < [2, 3, 5, 8][t]:
                continue
            text = ("Edge labels are latencies in ms. What is the minimum total latency along any path from SRC to SINK? "
                    "Answer with a number." + EVIDENCE_PREFIX + "the last stage before SINK on that fastest path.")
            spec.update({"question": {"text": text},
                         "knobs": {"n_layers": n_layers, "n_edges": len(edges), "n_paths": len(_paths(spec)),
                                   "runner_up_gap": _paths(spec)[1][0] - best[0]},
                         "style": {"font": [15, 14, 13, 13][t]}})
            return spec
        raise Resample("no DAG with a unique fastest path")

    def mutate(self, spec: dict, rng: Rng) -> tuple[dict, str]:
        old = _unique_min(spec)
        reroute, same = [], []
        for eid, e in spec["edges"].items():
            for nw in (e["w"] + 20, e["w"] + 35, e["w"] - 20, e["w"] - 35, e["w"] + 50):
                if not 5 <= nw <= 120:
                    continue
                s = clone(spec)
                s["edges"][eid]["w"] = nw
                new = _unique_min(s)
                if new is None or new[0] == old[0]:
                    continue
                item = (s, f"latency of edge {e['s']} -> {e['t']}: {e['w']} -> {nw}")
                (reroute if new[1] != old[1] else same).append(item)
        pool = reroute or same
        if not pool:
            raise Resample("no single weight edit changes the fastest total")
        return rng.choice(pool)

    def solve(self, spec: dict) -> Solution:
        best = _unique_min(spec)
        if best is None:
            raise Resample("fastest path not unique")
        return Solution("numeric_tolerance", fmt_num(best[0]), f"node.{best[1][-2]}", hops=len(best[1]) - 1,
                        numeric_value=float(best[0]), unit="ms", abs_tol=0.01)

    def render(self, spec: dict, ctx) -> Draft:
        sc = Scene(W, H)
        fs = spec["style"]["font"]
        _title(sc, "Request pipeline latency map", "Arrows run left to right. Numbers on arrows are per-hop latency (ms).")
        layers = spec["layers"]
        NW, NH = 118, 46
        pos: dict[str, tuple[float, float]] = {}
        for li, layer in enumerate(layers):
            x = 100 + (W - 200) * li / (len(layers) - 1)
            for ni, n in enumerate(layer):
                pos[n] = (x, 110 + (H - 150) * (ni + 0.5) / len(layer))
        placed: list[list[float]] = []
        for eid, e in spec["edges"].items():
            (x1, y1), (x2, y2) = pos[e["s"]], pos[e["t"]]
            a, b = [x1 + NW / 2, y1], [x2 - NW / 2, y2]
            sc.cv.arrow(a, b, "#374151", 1.8, z=1)
            txt = str(e["w"])
            tw, _ = sc.cv.measure(txt, fs, "bold")
            # first label position along the edge whose box is clear of every label placed so far
            for f in (0.5, 0.3, 0.7, 0.4, 0.6, 0.2, 0.8, 0.25, 0.75, 0.35, 0.65, 0.15, 0.85):
                mx, my = a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f
                box = [mx - tw / 2 - 9, my - 15, mx + tw / 2 + 9, my + 15]
                if all(g.bbox_iou(box, o) == 0 for o in placed):
                    break
            placed.append(box)
            sc.cv.rect(mx - tw / 2 - 5, my - 11, tw + 10, 22, fill="#ffffff", stroke="#9ca3af", lw=1, radius=4, z=2)
            sc.label(f"edge.{eid}.w", mx, my, txt, size=fs, color=INK, ha="center", va="center", weight="bold", value=e["w"])
            sc.edges.append({"id": eid, "source": e["s"], "target": e["t"], "weight": e["w"]})
        for n, (x, y) in pos.items():
            term = n in ("SRC", "SINK")
            fill, stroke = ("#111827", "#111827") if term else ("#eef2ff", "#4338ca")
            poly = sc.cv.rect(x - NW / 2, y - NH / 2, NW, NH, fill=fill, stroke=stroke, lw=1.8, radius=8, z=3)
            sc.add(f"node.{n}", "container" if term else "distractor", "region", poly, value=n)
            sc.label(f"node.{n}.text", x, y, n, size=fs, color="#ffffff" if term else INK, bg=fill, ha="center",
                     va="center", weight="bold", z=4)
        return sc.finish()


# =========================================================================== crossed bus
def _bus_geometry(spec: dict):
    n, m = len(spec["left"]), len(spec["right"])
    ly = {p: 150 + (H - 230) * i / (n - 1) for i, p in enumerate(spec["left"])}
    # Slide the right column so no right row is collinear with a left row (collinear runs would look joined).
    best_off, best_gap = 0, -1.0
    for off in range(0, 37, 2):
        gap = min(abs(a - (118 + off + (H - 226) * j / (m - 1))) for a in ly.values() for j in range(m))
        if gap > best_gap:
            best_off, best_gap = off, gap
    ry = {p: 118 + best_off + (H - 226) * j / (m - 1) for j, p in enumerate(spec["right"])}
    cx = {p: 330 + (W - 660) * (k + 0.5) / n for k, p in enumerate(spec["channels"])}
    return ly, ry, cx


def _wire(spec: dict, p: str, ly, ry, cx) -> list[list[float]]:
    q = spec["map"][p]
    return [[190, ly[p]], [cx[p], ly[p]], [cx[p], ry[q]], [W - 190, ry[q]]]


def _crossings(spec: dict) -> dict[str, int]:
    ly, ry, cx = _bus_geometry(spec)
    wires = {p: _wire(spec, p, ly, ry, cx) for p in spec["left"]}
    count = {p: 0 for p in wires}
    for p in wires:
        for q in wires:
            if p >= q:
                continue
            c = 0
            for a, b in ((p, q), (q, p)):
                vx, vy0, vy1 = wires[a][1][0], *sorted((wires[a][1][1], wires[a][2][1]))
                for h0, h1 in ((wires[b][0], wires[b][1]), (wires[b][2], wires[b][3])):
                    hx0, hx1 = sorted((h0[0], h1[0]))
                    if hx0 < vx < hx1 and vy0 < h0[1] < vy1:
                        c += 1
            count[p] += c
            count[q] += c
    return count


class CrossedBusRouting(Subtype):
    domain, name = "topologies", "crossed_bus_routing"

    def build(self, rng: Rng, tier: str) -> dict:
        t = T[tier]
        n = [4, 5, 7, 9][t]
        lo, hi = [(0, 1), (2, 3), (4, 6), (6, 30)][t]
        left = [f"A{i + 1}" for i in range(n)]
        right = [f"B{i + 1}" for i in range(n + 2)]
        best = None
        for _ in range(400):
            spec = {"left": left, "right": right, "channels": rng.shuffled(left),
                    "map": dict(zip(left, rng.sample(right, n)))}
            cr = _crossings(spec)
            ok = [p for p in left if lo <= cr[p] <= hi]
            if ok:
                best = (spec, rng.choice(ok), cr)
                break
        if best is None:
            raise Resample("no routing with the requested crossing count")
        spec, q, cr = best
        text = (f"Each wire runs from a left terminal to a right terminal. Wires that cross do not connect; there are "
                f"no junctions. The wire that starts at left terminal {q} ends at which right terminal? Answer with the "
                "terminal label." + EVIDENCE_PREFIX + "that right terminal's square pad.")
        spec.update({"question": {"text": text, "pin": q},
                     "knobs": {"n_wires": n, "edge_crossings": cr[q], "total_crossings": sum(cr.values()) // 2,
                               "colour_coded": int(t == 0)},
                     "style": {"font": [15, 14, 13, 13][t], "mono_colour": int(t >= 2)}})
        return spec

    def mutate(self, spec: dict, rng: Rng) -> tuple[dict, str]:
        q = spec["question"]["pin"]
        free = [r for r in spec["right"] if r not in spec["map"].values()]
        s = clone(spec)
        s["map"][q] = rng.choice(free)
        return s, f"wire from {q} retargeted: {spec['map'][q]} -> {s['map'][q]}"

    def solve(self, spec: dict) -> Solution:
        q = spec["question"]["pin"]
        return Solution("exact_string", spec["map"][q], f"pin.{spec['map'][q]}", hops=_crossings(spec)[q] + 1,
                        answer_space=list(spec["right"]))

    def render(self, spec: dict, ctx) -> Draft:
        sc = Scene(W, H)
        fs = spec["style"]["font"]
        _title(sc, "Harness routing sheet", "Crossing wires are not connected. Every wire has exactly two right-angle bends.")
        ly, ry, cx = _bus_geometry(spec)
        for i, p in enumerate(spec["left"]):
            if spec["style"]["mono_colour"]:
                col = "#1f2937"
            else:
                col = PALETTE[i % (len(PALETTE) if spec["knobs"]["colour_coded"] else 3)]
            pts = _wire(spec, p, ly, ry, cx)
            sc.cv.line(pts, col, 2.6, z=1)
            sc.edges.append({"source": p, "target": spec["map"][p], "crossings": _crossings(spec)[p]})
            poly = sc.cv.rect(172, ly[p] - 9, 18, 18, fill="#111827", z=2)
            sc.add(f"pin.{p}", "container", "mark", poly, fg="#111827", value=p)
            sc.label(f"pin.{p}.text", 160, ly[p], p, size=fs + 1, color=INK, ha="right", va="center", weight="mono")
        for r in spec["right"]:
            poly = sc.cv.rect(W - 190, ry[r] - 9, 18, 18, fill="#111827", z=2)
            sc.add(f"pin.{r}", "distractor", "mark", poly, fg="#111827", value=r,
                   evidence=g.rect_polygon(W - 196, ry[r] - 15, 30, 30))
            sc.label(f"pin.{r}.text", W - 160, ry[r], r, size=fs + 1, color=INK, ha="left", va="center", weight="mono")
        return sc.finish()


SUBTYPES: list[Subtype] = [ConditionalFlowchart(), DagPipeline(), CrossedBusRouting()]
