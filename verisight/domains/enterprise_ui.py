"""Enterprise UI: RBAC permission matrices, merged-cell financial tables, SaaS billing dashboards.

Rendered as real HTML/CSS in headless Chromium; entity boxes come from
getBoundingClientRect() (see render/html.py). Answers come from the spec.
"""
from __future__ import annotations

import html
import json

from verisight.core.rng import Rng
from verisight.domains.base import EVIDENCE_PREFIX, Resample, Solution, Subtype, clone, fmt_num
from verisight.render.canvas import Draft

T = {"easy": 0, "medium": 1, "hard": 2, "adversarial": 3}
W, H = 1280, 800

THEMES = {
    "light": {"bg": "#f8fafc", "panel": "#ffffff", "ink": "#0f172a", "muted": "#475569", "line": "#cbd5e1",
              "head": "#e2e8f0", "accent": "#2563eb", "off": "#64748b", "knob": "#ffffff", "zebra": "#f1f5f9"},
    "dark": {"bg": "#0b1220", "panel": "#111a2e", "ink": "#e5e7eb", "muted": "#a3b1c6", "line": "#334155",
             "head": "#1e293b", "accent": "#3b82f6", "off": "#7c8aa0", "knob": "#0b1220", "zebra": "#16213a"},
}


def vs(eid: str, role: str = "label", kind: str = "text", value=None, fg: str | None = None, bg: str | None = None,
       pad: float | None = None) -> str:
    a = f" data-vs-id='{html.escape(eid, quote=True)}' data-vs-role='{role}' data-vs-kind='{kind}'"
    if value is not None:
        a += f" data-vs-value='{html.escape(json.dumps(value), quote=True)}'"
    if fg:
        a += f" data-vs-fg='{fg}'"
    if bg:
        a += f" data-vs-bg='{bg}'"
    if pad:
        a += f" data-vs-pad='{pad}'"
    return a


def esc(s: object) -> str:
    return html.escape(str(s))


def base_css(th: dict, fs: int) -> str:
    return (f"body{{background:{th['bg']};color:{th['ink']};font-size:{fs}px;padding:22px 28px}}"
            f"h1{{font-size:{fs + 7}px;font-weight:700;display:inline-block}}"
            f".sub{{color:{th['muted']};margin:4px 0 14px;display:block;width:fit-content}}"
            f".panel{{background:{th['panel']};border:1px solid {th['line']};border-radius:10px;overflow:hidden}}"
            f"table{{border-collapse:collapse;width:100%}}th,td{{border-bottom:1px solid {th['line']};text-align:left}}"
            f"th{{background:{th['head']};font-weight:700}}span.t{{display:inline-block}}")


def money(v: float) -> str:
    s = f"{abs(v):,.2f}"
    return f"({s})" if v < 0 else s


# =========================================================================== RBAC matrix
ROLES = ["Analyst L1", "Analyst L2", "Vendor A", "Vendor B", "Auditor EU", "Auditor US", "Ops Tier 1", "Ops Tier 2",
         "Contractor", "Partner"]
PERMS = ["View invoices", "Export CSV", "Edit budgets", "Approve POs", "Manage keys", "Delete records", "Invite users",
         "Run payroll"]


class RbacPermissionMatrix(Subtype):
    domain, name = "enterprise_ui", "rbac_permission_matrix"

    def build(self, rng: Rng, tier: str) -> dict:
        t = T[tier]
        roles, perms = rng.sample(ROLES, [4, 5, 7, 9][t]), rng.sample(PERMS, [4, 5, 6, 8][t])
        grid = {r: {p: rng.chance(0.5) for p in perms} for r in roles}
        role = rng.choice(roles)
        kind = "count" if (t >= 1 and rng.chance(0.6)) else "cell"
        perm = rng.choice(perms)
        if kind == "count":
            text = (f"In the permission matrix, how many permissions are switched ON for the role '{role}'? "
                    "Answer with a number." + EVIDENCE_PREFIX + f"anywhere inside the '{role}' row.")
        else:
            text = (f"In the permission matrix, is '{perm}' switched ON for the role '{role}'? Answer yes or no."
                    + EVIDENCE_PREFIX + "that exact toggle switch.")
        return {"roles": roles, "perms": perms, "grid": grid,
                "question": {"text": text, "kind": kind, "role": role, "perm": perm},
                "knobs": {"n_roles": len(roles), "n_perms": len(perms), "clutter_count": len(roles) * len(perms),
                          "qkind": kind, "monochrome_toggles": int(t == 3)},
                "style": {"font": [15, 14, 13, 12][t], "theme": "light" if t < 2 else rng.choice(["light", "dark"]),
                          "badges": {r: rng.choice(["SSO", "MFA", "API", ""]) for r in roles}}}

    def mutate(self, spec: dict, rng: Rng) -> tuple[dict, str]:
        q = spec["question"]
        perm = q["perm"] if q["kind"] == "cell" else rng.choice(spec["perms"])
        s = clone(spec)
        s["grid"][q["role"]][perm] = not spec["grid"][q["role"]][perm]
        return s, f"toggle '{perm}' for role '{q['role']}': {'ON' if spec['grid'][q['role']][perm] else 'OFF'} -> " \
                  f"{'ON' if s['grid'][q['role']][perm] else 'OFF'}"

    def solve(self, spec: dict) -> Solution:
        q = spec["question"]
        ri = spec["roles"].index(q["role"])
        if q["kind"] == "count":
            n = sum(1 for v in spec["grid"][q["role"]].values() if v)
            return Solution("numeric_tolerance", str(n), f"row.{ri}", hops=len(spec["perms"]), numeric_value=float(n), abs_tol=0.01)
        on = spec["grid"][q["role"]][q["perm"]]
        return Solution("boolean", "yes" if on else "no", f"tg.{ri}.{spec['perms'].index(q['perm'])}", hops=2,
                        answer_space=["yes", "no"])

    def render(self, spec: dict, ctx) -> Draft:
        st = spec["style"]
        th, fs = THEMES[st["theme"]], st["font"]
        mono = spec["knobs"]["monochrome_toggles"]
        on_c = th["muted"] if mono else th["accent"]
        rowh = min(52, int(560 / (len(spec["roles"]) + 1)))
        css = base_css(th, fs) + (
            f"th,td{{padding:0 14px;height:{rowh}px}}th.p,td.p{{text-align:center}}"
            f".tg{{display:inline-block;width:38px;height:20px;border-radius:10px;position:relative;vertical-align:middle}}"
            f".tg i{{position:absolute;top:3px;width:14px;height:14px;border-radius:7px;background:{th['knob']}}}"
            f".tg.on{{background:{on_c}}}.tg.on i{{left:21px}}.tg.off{{background:{th['off']}}}.tg.off i{{left:3px}}"
            f".bd{{display:inline-block;margin-left:8px;padding:1px 7px;border-radius:9px;border:1px solid {th['line']};"
            f"color:{th['ink']};font-size:{fs - 2}px}}")
        rows = ""
        for ri, r in enumerate(spec["roles"]):
            badge = st["badges"][r]
            cells = ""
            for pi, p in enumerate(spec["perms"]):
                on = spec["grid"][r][p]
                cells += (f"<td class='p'><span class='tg {'on' if on else 'off'}'"
                          f"{vs(f'tg.{ri}.{pi}', 'distractor', 'mark', on, fg=on_c if on else th['off'], pad=5)}><i></i></span></td>")
            b = f"<span class='bd'{vs(f'badge.{ri}')}>{badge}</span>" if badge else ""
            bg = th["zebra"] if ri % 2 else th["panel"]
            rows += (f"<tr style='background:{bg}'{vs(f'row.{ri}', 'distractor', 'region', r)}>"
                     f"<td><span class='t' style='font-weight:700'{vs(f'role.{ri}')}>{esc(r)}</span>{b}</td>{cells}</tr>")
        heads = "".join(f"<th class='p'><span class='t'{vs(f'perm.{pi}')}>{esc(p)}</span></th>" for pi, p in enumerate(spec["perms"]))
        body = (f"<h1{vs('title')}>Access control - role permissions</h1>"
                f"<span class='sub'{vs('subtitle')}>A switch with its knob on the right is ON; knob on the left is OFF.</span>"
                f"<div class='panel'><table><tr><th><span class='t'{vs('head.role')}>Role</span></th>{heads}</tr>{rows}</table></div>")
        return ctx.html.render(body, css, W, H)


# =========================================================================== financial table
SEGMENTS = ["Northern Hub", "Coastal Unit", "Metro Desk", "Inland Ops", "Harbor Group"]
ITEMS = ["Accruals", "Transfers", "Adjustments", "Reserves", "Net flows"]
QUARTERS = ["Q1", "Q2", "Q3"]


def _transpose_digits(v: float, rng: Rng) -> float | None:
    s = f"{abs(v):.2f}"
    idx = [i for i in range(len(s) - 1) if s[i].isdigit() and s[i + 1].isdigit() and s[i] != s[i + 1]]
    if not idx:
        return None
    i = rng.choice(idx)
    out = float(s[:i] + s[i + 1] + s[i] + s[i + 2:])
    return out if v >= 0 else -out


class FinancialMergedTable(Subtype):
    domain, name = "enterprise_ui", "financial_merged_table"

    def build(self, rng: Rng, tier: str) -> dict:
        t = T[tier]
        groups = ["FY2024", "FY2025"] if t < 3 else ["FY2023", "FY2024", "FY2025"]
        segs, items = rng.sample(SEGMENTS, [2, 2, 3, 4][t]), rng.sample(ITEMS, [2, 3, 3, 3][t])
        cols = [f"{gp}.{q}" for gp in groups for q in QUARTERS]
        cells = {s: {i: {c: round((rng.randint(10_000, 999_999) / 100) * (-1 if rng.chance(0.4) else 1), 2) for c in cols}
                     for i in items} for s in segs}
        seg, item, gp = rng.choice(segs), rng.choice(items), rng.choice(groups)
        kind = "delta" if (t >= 2 and rng.chance(0.5)) else "lookup"
        if kind == "lookup":
            q2 = rng.choice(QUARTERS)
            text = (f"In the table, what is the value of '{item}' for the segment '{seg}' in {gp} {q2}? Parentheses mean "
                    "a negative amount. Answer with a signed number." + EVIDENCE_PREFIX + "that table cell.")
            qd = {"text": text, "kind": kind, "seg": seg, "item": item, "col": f"{gp}.{q2}"}
        else:
            q1, q2 = rng.choice([("Q1", "Q2"), ("Q2", "Q3"), ("Q1", "Q3")])
            text = (f"In the table, for '{item}' of the segment '{seg}', what is the {gp} {q2} value minus the {gp} {q1} "
                    "value? Parentheses mean a negative amount. Answer with a signed number."
                    + EVIDENCE_PREFIX + f"the {gp} {q2} cell of that row.")
            qd = {"text": text, "kind": kind, "seg": seg, "item": item, "col": f"{gp}.{q2}", "col0": f"{gp}.{q1}"}
        return {"groups": groups, "segments": segs, "items": items, "cells": cells, "question": qd,
                "knobs": {"n_rows": len(segs) * len(items), "n_cols": len(cols), "clutter_count": len(segs) * len(items) * len(cols),
                          "qkind": kind, "edit": "digits" if t >= 2 else "sign"},
                "style": {"font": [15, 14, 13, 12][t], "theme": "light" if t < 2 else rng.choice(["light", "dark"]),
                          "footnotes": int(t >= 2)}}

    def mutate(self, spec: dict, rng: Rng) -> tuple[dict, str]:
        q = spec["question"]
        old = spec["cells"][q["seg"]][q["item"]][q["col"]]
        new = _transpose_digits(old, rng) if spec["knobs"]["edit"] == "digits" else None
        if new is None:
            new = -old
        s = clone(spec)
        s["cells"][q["seg"]][q["item"]][q["col"]] = new
        return s, f"cell {q['seg']} / {q['item']} / {q['col']}: {money(old)} -> {money(new)}"

    def solve(self, spec: dict) -> Solution:
        q = spec["question"]
        row = spec["cells"][q["seg"]][q["item"]]
        v = round(row[q["col"]] - (row[q["col0"]] if q["kind"] == "delta" else 0), 2)
        tid = f"cell.{spec['segments'].index(q['seg'])}.{spec['items'].index(q['item'])}.{q['col']}"
        return Solution("numeric_tolerance", fmt_num(v), tid, hops=3 if q["kind"] == "lookup" else 5, numeric_value=float(v),
                        abs_tol=0.005, aliases=[money(v)])

    def render(self, spec: dict, ctx) -> Draft:
        st = spec["style"]
        th, fs = THEMES[st["theme"]], st["font"]
        n_rows = len(spec["segments"]) * len(spec["items"])
        rowh = min(46, int(520 / (n_rows + 2)))
        css = base_css(th, fs) + (
            f"th,td{{padding:0 10px;height:{rowh}px;border-right:1px solid {th['line']}}}"
            "td.n,th.n{text-align:right;font-family:'JetBrains Mono'}th.g{text-align:center}"
            f"td.seg{{font-weight:700;vertical-align:middle;background:{th['head']}}}"
            f".fn{{color:{th['muted']};margin-top:10px;font-size:{fs - 1}px;display:block;width:fit-content}}"
            f"sup{{font-size:{fs - 3}px}}")
        cols = [f"{gp}.{q}" for gp in spec["groups"] for q in QUARTERS]
        h1 = (f"<tr><th rowspan='2'><span class='t'{vs('head.seg')}>Segment</span></th>"
              f"<th rowspan='2'><span class='t'{vs('head.item')}>Line item</span></th>"
              + "".join(f"<th class='g' colspan='3'><span class='t'{vs(f'head.{gp}')}>{gp}</span></th>" for gp in spec["groups"]) + "</tr>")
        h2 = "<tr>" + "".join(f"<th class='n'><span class='t'{vs(f'head.{c}')}>{c.split('.')[1]}</span></th>" for c in cols) + "</tr>"
        body_rows = ""
        for si, s in enumerate(spec["segments"]):
            for ii, it in enumerate(spec["items"]):
                tds = ""
                for c in cols:
                    v = spec["cells"][s][it][c]
                    mark = "<sup>1</sup>" if (st["footnotes"] and (si + ii + cols.index(c)) % 7 == 3) else ""
                    tds += (f"<td class='n'{vs(f'cell.{si}.{ii}.{c}', 'distractor', 'region', v)}>"
                            f"<span class='t'{vs(f'val.{si}.{ii}.{c}')}>{money(v)}</span>{mark}</td>")
                seg_td = (f"<td class='seg' rowspan='{len(spec['items'])}'><span class='t'{vs(f'seg.{si}')}>{esc(s)}</span></td>"
                          if ii == 0 else "")
                body_rows += f"<tr>{seg_td}<td><span class='t'{vs(f'item.{si}.{ii}')}>{esc(it)}</span></td>{tds}</tr>"
        fn = (f"<span class='fn'{vs('footnote')}>1 Restated after the mid-year ledger migration. Amounts in thousands; "
              "parentheses denote negative amounts.</span>") if st["footnotes"] else ""
        body = (f"<h1{vs('title')}>Segment ledger - quarterly movements</h1>"
                f"<span class='sub'{vs('subtitle')}>Amounts in thousands. Parentheses denote negative amounts.</span>"
                f"<div class='panel'><table>{h1}{h2}{body_rows}</table></div>{fn}")
        return ctx.html.render(body, css, W, H)


# =========================================================================== billing dashboard
STATUSES = ["Active", "Suspended", "Past due", "Trial"]
PILL = {"light": {"Active": ("#dcfce7", "#166534"), "Suspended": ("#fee2e2", "#991b1b"), "Past due": ("#fef3c7", "#92400e"),
                  "Trial": ("#dbeafe", "#1e40af")},
        "dark": {"Active": ("#14532d", "#bbf7d0"), "Suspended": ("#7f1d1d", "#fecaca"), "Past due": ("#78350f", "#fde68a"),
                 "Trial": ("#1e3a8a", "#bfdbfe")}}
PLANS = ["Starter", "Team", "Scale", "Enterprise"]


class SaasBillingDashboard(Subtype):
    domain, name = "enterprise_ui", "saas_billing_dashboard"

    def build(self, rng: Rng, tier: str) -> dict:
        t = T[tier]
        n = [5, 7, 9, 12][t]
        ids: list[str] = []
        base = rng.randint(1000, 9999)
        while len(ids) < n:
            if t >= 2 and ids and rng.chance(0.5):  # confusable near-duplicate IDs
                d = list(rng.choice(ids)[4:])
                i = rng.randint(0, 2)
                d[i], d[i + 1] = d[i + 1], d[i]
                cand = "ACC-" + "".join(d)
            else:
                cand = f"ACC-{rng.randint(1000, 9999)}"
            if cand not in ids:
                ids.append(cand)
        accounts = {a: {"plan": rng.choice(PLANS), "seats": rng.randint(3, 480), "balance": rng.randint(0, 990_000) / 100,
                        "status": rng.choice(STATUSES), "alerts": rng.randint(0, 19)} for a in ids}
        acc = rng.choice(ids)
        kind = "alerts" if (t >= 1 and rng.chance(0.4)) else "status"
        if kind == "status":
            text = (f"In the accounts table, what is the status shown for account {acc}? Answer with the status text."
                    + EVIDENCE_PREFIX + "that account's status pill.")
        else:
            text = (f"In the accounts table, how many unread alerts does account {acc} show (the number in its round "
                    "badge)? Answer with a number." + EVIDENCE_PREFIX + "that account's alert badge.")
        return {"accounts": accounts, "order": ids,
                "kpis": {"MRR": f"${rng.randint(120, 980)}.{rng.randint(0, 9)}k", "Seats": str(base),
                         "Open invoices": str(rng.randint(11, 98)), "Net churn": f"{rng.randint(1, 9)}.{rng.randint(0, 9)}%"},
                "question": {"text": text, "kind": kind, "account": acc},
                "knobs": {"n_rows": n, "clutter_count": n * 6 + 8, "qkind": kind, "neutral_pills": int(t == 3),
                          "confusable_ids": int(t >= 2)},
                "style": {"font": [15, 14, 13, 12][t], "theme": "light" if t < 1 else rng.choice(["light", "dark"]),
                          "bell": rng.randint(2, 30)}}

    def mutate(self, spec: dict, rng: Rng) -> tuple[dict, str]:
        q = spec["question"]
        s = clone(spec)
        a = s["accounts"][q["account"]]
        if q["kind"] == "status":
            old = a["status"]
            a["status"] = rng.choice([x for x in STATUSES if x != old])
            return s, f"status of {q['account']}: {old} -> {a['status']}"
        old = a["alerts"]
        a["alerts"] = rng.choice([x for x in range(0, 20) if x != old])
        return s, f"alert badge of {q['account']}: {old} -> {a['alerts']}"

    def solve(self, spec: dict) -> Solution:
        q = spec["question"]
        i = spec["order"].index(q["account"])
        a = spec["accounts"][q["account"]]
        if q["kind"] == "status":
            return Solution("exact_string", a["status"], f"status.{i}", hops=2, answer_space=list(STATUSES))
        return Solution("numeric_tolerance", str(a["alerts"]), f"alert.{i}", hops=2, numeric_value=float(a["alerts"]), abs_tol=0.01)

    def render(self, spec: dict, ctx) -> Draft:
        st = spec["style"]
        th, fs, theme = THEMES[st["theme"]], st["font"], st["theme"]
        n = len(spec["order"])
        rowh = min(44, int(470 / (n + 1)))
        css = base_css(th, fs) + (
            f"th,td{{padding:0 14px;height:{rowh}px}}.top{{display:flex;justify-content:space-between;align-items:center}}"
            f".kpis{{display:flex;gap:14px;margin:10px 0 12px}}.kpi{{flex:1;padding:10px 14px}}"
            f".kpi b{{display:block;font-size:{fs + 8}px;width:fit-content}}.kpi span{{color:{th['muted']}}}"
            f".chips{{display:flex;gap:8px;margin-bottom:10px}}.chip{{padding:3px 12px;border-radius:14px;border:1px solid {th['line']};"
            f"color:{th['ink']}}}.chip.sel{{background:{th['accent']};color:#ffffff;border-color:{th['accent']}}}"
            f".pill{{display:inline-block;padding:2px 11px;border-radius:11px;font-weight:700;font-size:{fs - 1}px}}"
            f".al{{display:inline-block;min-width:24px;height:24px;line-height:24px;border-radius:12px;text-align:center;"
            f"background:{th['accent']};color:#ffffff;font-weight:700;font-size:{fs - 1}px;padding:0 6px}}"
            f".bell{{display:inline-block;padding:3px 10px;border-radius:12px;background:#b91c1c;color:#ffffff;font-weight:700}}"
            "td.m{font-family:'JetBrains Mono'}td.r,th.r{text-align:right}")
        kp = "".join(f"<div class='panel kpi'><span class='t'{vs(f'kpi.{i}.name')}>{esc(k)}</span>"
                     f"<b{vs(f'kpi.{i}.val', 'distractor', 'text', v)}>{esc(v)}</b></div>" for i, (k, v) in enumerate(spec["kpis"].items()))
        chips = "".join(f"<span class='chip{' sel' if i == 0 else ''}'{vs(f'chip.{i}')}>{c}</span>"
                        for i, c in enumerate(["All accounts", "Needs review", "Annual", "Monthly"]))
        rows = ""
        for i, acc in enumerate(spec["order"]):
            a = spec["accounts"][acc]
            pbg, pfg = (th["head"], th["ink"]) if spec["knobs"]["neutral_pills"] else PILL[theme][a["status"]]
            bg = th["zebra"] if i % 2 else th["panel"]
            rows += (f"<tr style='background:{bg}'><td class='m'><span class='t'{vs(f'acc.{i}', 'label', 'text', acc)}>{acc}</span></td>"
                     f"<td><span class='t'{vs(f'plan.{i}')}>{a['plan']}</span></td>"
                     f"<td class='r m'><span class='t'{vs(f'seats.{i}')}>{a['seats']}</span></td>"
                     f"<td class='r m'><span class='t'{vs(f'bal.{i}')}>${a['balance']:,.2f}</span></td>"
                     f"<td><span class='pill' style='background:{pbg};color:{pfg}'"
                     f"{vs(f'status.{i}', 'distractor', 'text', a['status'], pad=4)}>{a['status']}</span></td>"
                     f"<td><span class='al'{vs(f'alert.{i}', 'distractor', 'text', a['alerts'], pad=5)}>{a['alerts']}</span></td></tr>")
        heads = "".join(f"<th class='{c}'><span class='t'{vs(f'head.{i}')}>{h}</span></th>" for i, (h, c) in enumerate(
            [("Account", ""), ("Plan", ""), ("Seats", "r"), ("Balance", "r"), ("Status", ""), ("Alerts", "")]))
        body = (f"<div class='top'><h1{vs('title')}>Billing console - accounts</h1>"
                f"<span class='bell'{vs('bell', 'distractor', 'text', st['bell'])}>Inbox {st['bell']}</span></div>"
                f"<div class='kpis'>{kp}</div><div class='chips'>{chips}</div>"
                f"<div class='panel'><table><tr>{heads}</tr>{rows}</table></div>")
        return ctx.html.render(body, css, W, H)


SUBTYPES: list[Subtype] = [RbacPermissionMatrix(), FinancialMergedTable(), SaasBillingDashboard()]
_ = Resample  # re-exported for symmetry with the other domain modules
