"""Diagnostic evaluation report (Markdown + HTML) built ONLY from stored artefacts.

Inputs: the dataset (manifest, pairs), the response ledger (cache.db) and any optional result files
found next to them (blind_gate.json, cliff_*.json, remediation_*.json, human_baseline.json).
Every number is recomputed here from raw cached responses by the symbolic verifier. Sections with no
underlying data say so explicitly; nothing is estimated, imputed or hard-coded (Law 7).
"""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Optional

from verisight.core.schema import CounterfactualPair
from verisight.eval import cache as C
from verisight.eval.runner import collect_verdicts
from verisight.factory import load_manifest
from verisight.seeker.diversity import diversity_report
from verisight.verification.answer_verifier import mcnemar_exact, summarize
from verisight.verification.blind_gate import static_bound

METRICS = ("AA", "GA", "JGA", "CPC", "PFR")


def _pct(r: Optional[dict]) -> str:
    if not r or r["rate"] is None:
        return "-"
    return f"{r['rate'] * 100:.1f}% [{r['ci95'][0] * 100:.0f}-{r['ci95'][1] * 100:.0f}]"


def _table(headers: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


# A model is ranked only if it answered at least this share of the dataset's tasks; smaller runs are listed, not scored.
MIN_COVERAGE = 0.5


def models_in_ledger(ledger: C.ResponseCache) -> list[str]:
    rows = ledger.db.execute("SELECT model_id, COUNT(*) FROM responses WHERE status='OK' AND kind='task' GROUP BY model_id "
                             "ORDER BY model_id").fetchall()
    return [r[0] for r in rows]


def build_results(data_dir: str | Path, pairs: list[CounterfactualPair], cache_path: Optional[str | Path] = None,
                  models: Optional[list[str]] = None) -> dict:
    """Machine-readable results (also served to the UI). Pure function of the files on disk."""
    d = Path(data_dir)
    man = load_manifest(d)
    cache_path = Path(cache_path) if cache_path else d / "cache.db"
    res: dict = {"dataset": {"n_pairs": man["n_pairs"], "n_tasks": man["n_tasks"], "merkle_root": man["merkle_root"],
                             "seed": man.get("seed"), "audit_rejections": man["audit_rejections"],
                             "rejection_counts": man["rejection_counts"], "failed": len(man["failed"]),
                             "factory_version": man["factory_version"], "auditor_version": man["auditor_version"]},
                 "models": {}, "partial_runs": {}, "verdicts": {}, "significance": [], "static_blind": static_bound(pairs),
                 "diversity": diversity_report(d, pairs)}
    if cache_path.exists():
        ledger = C.ResponseCache(cache_path)
        try:
            for m in (models or models_in_ledger(ledger)):
                verdicts = collect_verdicts(pairs, ledger, m)
                if not verdicts:
                    continue
                if not models and len(verdicts) < MIN_COVERAGE * 2 * len(pairs):
                    res["partial_runs"][m] = len(verdicts)  # too few answers to rank (interrupted or quota-limited run)
                    continue
                res["models"][m] = summarize(pairs, verdicts)
                res["verdicts"][m] = {tid: v.model_dump(mode="json") for tid, v in verdicts.items()}
                lat = ledger.db.execute("SELECT AVG(latency_ms), SUM(prompt_tokens), SUM(completion_tokens), COUNT(*) FROM responses "
                                        "WHERE status='OK' AND kind='task' AND model_id=?", (m,)).fetchone()
                res["models"][m]["calls"] = {"ok": lat[3], "mean_latency_ms": round(lat[0], 1) if lat[0] else None,
                                             "prompt_tokens": lat[1], "completion_tokens": lat[2]}
        finally:
            ledger.close()
    names = sorted(res["models"])
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            va, vb = res["verdicts"][a], res["verdicts"][b]
            common = sorted(set(va) & set(vb))
            only_a = sum(1 for t in common if va[t]["jga"] and not vb[t]["jga"])
            only_b = sum(1 for t in common if vb[t]["jga"] and not va[t]["jga"])
            res["significance"].append({"a": a, "b": b, "n_common": len(common), "a_only": only_a, "b_only": only_b,
                                        "mcnemar_p": round(mcnemar_exact(only_a, only_b), 6)})
    for name in ("blind_gate.json", "human_baseline.json"):
        f = d / name
        res[name.split(".")[0]] = json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
    res["cliffs"] = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(d.glob("cliff_*.json"))]
    res["remediation"] = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(d.glob("remediation_*.json"))]
    return res


def render_markdown(res: dict) -> str:
    ds = res["dataset"]
    L = ["# VeriSight evaluation report", "",
         "All numbers below are recomputed from raw cached model responses by the symbolic verifier. "
         "No LLM generated, judged or summarised anything in this report. Intervals are 95% Wilson.", "",
         "## Dataset", "",
         f"- {ds['n_pairs']} counterfactual twin pairs / {ds['n_tasks']} images, seed {ds['seed']}, Merkle root `{ds['merkle_root'][:24]}...`",
         f"- Pixel auditor v{ds['auditor_version']}: {ds['audit_rejections']} renders rejected and resampled during generation "
         f"({ds['rejection_counts'] or 'none'}); {ds['failed']} pairs abandoned after 5 attempts",
         f"- Static blind bound: {'holds' if res['static_blind']['ok'] else 'VIOLATED'} for all pairs - twins share one prompt and "
         "differ in answer, so an image-blind policy scores CPC = 0 and AA <= 50%", ""]
    cov = res["diversity"]["coverage"]
    ph = res["diversity"]["perceptual_dhash64"]
    L += ["## Variation", "",
          f"- Coverage: {cov['domains']} domains, {cov['subtypes']} subtypes, {cov['tiers']} tiers, {cov['realism_presets']} realism presets, "
          f"{cov['distinct_cells']} distinct (domain, subtype, tier, realism) cells",
          f"- Perceptual dispersion (64-bit dHash Hamming): twins {ph['twin_hamming'].get('mean', '-')} vs strangers "
          f"{ph['stranger_hamming'].get('mean', '-')} (same subtype {ph['same_subtype_hamming'].get('mean', '-')}, "
          f"cross subtype {ph['cross_subtype_hamming'].get('mean', '-')})", "",
          _table(["subtype", "pairs", "mean spec distance", "distinct answers", "answer entropy (bits)"],
                 [[s, v["n_pairs"], v["mean_spec_distance"], v["distinct_answers"], v["answer_entropy_bits"]]
                  for s, v in res["diversity"]["structural"].items()]), ""]
    L += ["## Model results", ""]
    if not res["models"]:
        L += ["_No cached model responses for this dataset yet. Run `verisight benchmark --input <dir> --models ...` "
              "with at least one free-tier key; this section is filled only from real calls._", ""]
    else:
        rows = []
        for m, s in sorted(res["models"].items()):
            o = s["scopes"]["overall"]
            rows.append([f"`{m}`", o["n_tasks"]] + [_pct(o[k]) for k in METRICS] + [_pct(o["ungrounded_guess"]), _pct(o["parse_ok"]),
                                                                                    s["pairs_missing"]])
        L += [_table(["model", "tasks", "AA", "GA", "JGA", "CPC (pairs)", "PFR (pairs)", "ungrounded guesses", "valid JSON", "pairs missing"], rows), "",
              "AA answer accuracy; GA evidence point inside the target polygon; JGA both; CPC both twins JGA; "
              "PFR right on I, wrong on I' while repeating I's answer. Scores cover answered tasks only: a task with no "
              "usable reply (timeout, or the whole output budget spent on reasoning) is missing, not marked wrong, so a "
              "row with missing pairs is an upper bound.", ""]
        if res.get("partial_runs"):
            L += ["Not ranked (answered under half of the tasks): "
                  + ", ".join(f"`{m}` ({n} tasks)" for m, n in sorted(res["partial_runs"].items())) + ".", ""]
        for prefix, title in (("domain:", "By domain"), ("tier:", "By difficulty tier"), ("realism:", "By photometric realism"),
                              ("subtype:", "By subtype")):
            scopes = sorted({k for s in res["models"].values() for k in s["scopes"] if k.startswith(prefix)})
            if not scopes:
                continue
            L += [f"### {title} (JGA / CPC)", "",
                  _table(["model"] + [k[len(prefix):] for k in scopes],
                         [[f"`{m}`"] + [f"{_pct(s['scopes'].get(k, {}).get('JGA'))} / {_pct(s['scopes'].get(k, {}).get('CPC'))}" for k in scopes]
                          for m, s in sorted(res["models"].items())]), ""]
        if res["significance"]:
            L += ["### Pairwise significance (exact McNemar on per-task JGA)", "",
                  _table(["model A", "model B", "common tasks", "A-only correct", "B-only correct", "p"],
                         [[f"`{x['a']}`", f"`{x['b']}`", x["n_common"], x["a_only"], x["b_only"], x["mcnemar_p"]] for x in res["significance"]]), ""]
    L += ["## Blind-image prior gate (empirical)", ""]
    bgr = res.get("blind_gate")
    if bgr:
        for run in bgr if isinstance(bgr, list) else [bgr]:
            L.append(f"- `{run.get('model')}` on a {run.get('mode')} image: blind AA {_pct({'rate': run['blind_aa'], 'ci95': run['ci95']})} "
                     f"vs chance ceiling {run['chance_ceiling'] * 100:.1f}% over {run['n']} questions -> "
                     f"{'PASS' if run['passed'] else 'LEAK in ' + ', '.join(run['leaking_templates'])}")
    else:
        L.append("_Not run yet (needs one real model): `verisight blind-check --input <dir> --model <id>`._")
    L += ["", "## Failure cliffs", ""]
    if res["cliffs"]:
        for c in res["cliffs"]:
            L += [f"### {c['knob']} - `{c.get('model')}` - cliff at level: **{c['cliff_level'] or 'none detected'}**", "",
                  _table(["level", "pairs", "auditor refused", "AA", "JGA", "CPC"],
                         [[r["level"], r["generated_pairs"], r["auditor_refused_pairs"], _pct(r.get("AA")), _pct(r.get("JGA")), _pct(r.get("CPC"))]
                          for r in c["curve"]]), ""]
    else:
        L.append("_No sweep evaluated yet: `verisight seek-cliffs --knob edge_crossings --model <id> --out <dir>`._")
    L += ["", "## Crop-on-zoom remediation", ""]
    if res["remediation"]:
        for r in res["remediation"]:
            L.append(f"- `{r.get('model')}` ({r.get('mode')} crop, n={r['n']}): JGA {_pct(r['turn1_JGA'])} -> {_pct(r['turn2_JGA'])} "
                     f"(delta {r['delta_zoom_JGA'] * 100:+.1f} pts; {r['recovered']} recovered, {r['regressed']} regressed)")
    else:
        L.append("_Not run yet: `verisight remediate --input <dir> --model <id>`._")
    L += ["", "## Human calibration", ""]
    hb = res.get("human_baseline")
    if hb and hb.get("sessions"):
        for s in hb["sessions"]:
            L.append(f"- {s.get('participant', 'participant')}: {s['n']} tasks, AA {s['aa'] * 100:.1f}%, GA {s['ga'] * 100:.1f}%, JGA {s['jga'] * 100:.1f}%")
    else:
        L.append("_No human quiz session logged yet (Diagnostic Studio -> Human Calibration)._")
    return "\n".join(L) + "\n"


def render_html(markdown: str) -> str:
    """Minimal dependency-free Markdown subset -> HTML (headings, lists, tables, code spans, emphasis)."""
    import re

    def inline(s: str) -> str:
        s = html.escape(s)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
        return re.sub(r"(?<![\w*])_([^_]+)_(?![\w*])", r"<i>\1</i>", s)

    out, in_list, table = [], False, []

    def flush() -> None:
        nonlocal in_list, table
        if in_list:
            out.append("</ul>")
            in_list = False
        if table:
            head, body = table[0], table[2:]
            out.append("<div class='tw'><table><thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in head) + "</tr></thead><tbody>"
                       + "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in body) + "</tbody></table></div>")
            table = []

    for line in markdown.splitlines():
        if line.startswith("|"):
            if in_list:
                flush()
            table.append([c.strip() for c in line.strip().strip("|").split("|")])
            continue
        if table:
            flush()
        if line.startswith("#"):
            flush()
            n = len(line) - len(line.lstrip("#"))
            out.append(f"<h{n}>{inline(line[n:].strip())}</h{n}>")
        elif line.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{inline(line[2:])}</li>")
        elif line.strip():
            flush()
            out.append(f"<p>{inline(line)}</p>")
        else:
            flush()
    flush()
    css = (":root{--bg:#f6f7f9;--card:#fff;--ink:#111827;--mut:#4b5563;--line:#d1d5db}"
           "@media (prefers-color-scheme: dark){:root{--bg:#0b1220;--card:#111a2e;--ink:#e5e7eb;--mut:#a3b1c6;--line:#334155}}"
           "body{margin:0;padding:24px 16px;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,sans-serif}"
           "main{max-width:1100px;margin:0 auto}h1{font-size:26px}h2{margin-top:28px;border-bottom:1px solid var(--line);padding-bottom:4px}"
           ".tw{overflow-x:auto}table{border-collapse:collapse;margin:8px 0;font-size:13.5px;background:var(--card)}"
           "th,td{border:1px solid var(--line);padding:5px 9px;text-align:left;white-space:nowrap}"
           "code{font-family:ui-monospace,monospace;font-size:.92em}i{color:var(--mut)}")
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>VeriSight evaluation report</title><style>{css}</style></head><body><main>{''.join(out)}</main></body></html>")


def write_report(data_dir: str | Path, pairs: list[CounterfactualPair], out_md: str | Path, cache_path: Optional[str | Path] = None) -> dict:
    res = build_results(data_dir, pairs, cache_path)
    md = render_markdown(res)
    out_md = Path(out_md)
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text(md, encoding="utf-8", newline="\n")
    out_md.with_suffix(".html").write_text(render_html(md), encoding="utf-8", newline="\n")
    slim = {k: v for k, v in res.items() if k != "verdicts"}
    out_md.with_name("results.json").write_text(json.dumps(slim, indent=1, sort_keys=True), encoding="utf-8", newline="\n")
    return res
