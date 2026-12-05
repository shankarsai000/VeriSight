"""Visual canary sheet: every twin pair with its ground-truth geometry drawn on top.

Green  = target evidence polygon (what a model must point inside)
Yellow = audited text labels
The overlay is an SVG in normalized [0, 1000] space stretched over the image, i.e. it
exercises exactly the coordinates a verifier will use. Open it before spending any VLM quota.
"""
from __future__ import annotations

import html
import os
from pathlib import Path

from verisight.factory import load_manifest, load_pairs


def _overlay(task) -> str:
    polys = []
    for e in task.scene_graph.entities:
        if e.kind == "text":
            pts = " ".join(f"{x},{y}" for x, y in e.polygon_norm)
            polys.append(f"<polygon points='{pts}' class='lab'/>")
    pts = " ".join(f"{x},{y}" for x, y in task.question.target_polygon_norm)
    polys.append(f"<polygon points='{pts}' class='tgt'/>")
    return f"<svg viewBox='0 0 1000 1000' preserveAspectRatio='none'>{''.join(polys)}</svg>"


def build_canary_sheet(data_dir: str | Path, out_html: str | Path, limit: int = 0) -> Path:
    data_dir, out_html = Path(data_dir), Path(out_html)
    man = load_manifest(data_dir)
    pairs = load_pairs(data_dir)
    if limit:
        pairs = pairs[:limit]
    rel = os.path.relpath(data_dir, out_html.parent).replace("\\", "/")
    cards = []
    for p in pairs:
        cells = []
        for t in (p.original, p.counterfactual):
            q, r = t.question, t.audit_receipt
            tol = f" &plusmn; {q.numeric_tolerance:g}" if q.numeric_tolerance else ""
            m = r.measurements
            cells.append(
                f"<figure><div class='im'><img src='{rel}/{t.image_path}' loading='lazy'>{_overlay(t)}</div>"
                f"<figcaption><b>{t.twin_role}</b> &middot; answer <code>{html.escape(q.expected_answer)}{tol}</code> "
                f"&middot; target <code>{html.escape(q.target_entity_id)}</code> &middot; P(random point grounded) = {q.chance_grounding:.2%}"
                f"<br><span class='au'>audit {'PASS' if r.passed else 'FAIL'} &middot; text CR &ge; {m.get('min_text_contrast')} "
                f"&middot; mark CR &ge; {m.get('min_mark_contrast')} &middot; post-realism CR &ge; {m.get('min_post_realism_contrast')} "
                f"&middot; twin &Delta; {m.get('twin_delta_px')}px &middot; attempt {r.attempt} &middot; sha {r.image_sha256[:12]}</span>"
                "</figcaption></figure>")
        tier = p.original.scene_graph.difficulty_tier
        cards.append(
            f"<section><h2>{html.escape(p.pair_id)}</h2>"
            f"<p class='meta'><span class='tag'>{p.domain}</span><span class='tag'>{p.subtype}</span><span class='tag'>{tier}</span>"
            f"<span class='tag'>realism: {p.original.realism_applied.get('preset')}</span> edit: {html.escape(p.edit_description)}</p>"
            f"<p class='q'>{html.escape(p.original.question.prompt_text)}</p><div class='row'>{''.join(cells)}</div></section>")
    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>VeriSight canary sheet</title><style>
:root{{--bg:#f6f7f9;--card:#fff;--ink:#111827;--mut:#4b5563;--line:#d1d5db}}
@media (prefers-color-scheme: dark){{:root{{--bg:#0b1220;--card:#111a2e;--ink:#e5e7eb;--mut:#a3b1c6;--line:#334155}}}}
body{{margin:0;padding:20px;background:var(--bg);color:var(--ink);font:14px/1.45 system-ui,sans-serif}}
h1{{margin:0 0 4px;font-size:22px}}h2{{margin:0;font-size:15px;font-family:ui-monospace,monospace}}
section{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px;margin:14px 0}}
.row{{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:12px}}figure{{margin:0}}
.im{{position:relative;line-height:0;border:1px solid var(--line)}}.im img{{width:100%;height:auto}}
.im svg{{position:absolute;inset:0;width:100%;height:100%}}
.tgt{{fill:rgba(0,200,0,.10);stroke:#00c000;stroke-width:3;vector-effect:non-scaling-stroke}}
.lab{{fill:none;stroke:#eab308;stroke-width:1;vector-effect:non-scaling-stroke}}
.meta,.au{{color:var(--mut)}}.q{{margin:6px 0 10px}}.tag{{display:inline-block;border:1px solid var(--line);border-radius:10px;padding:0 8px;margin-right:6px}}
figcaption{{padding-top:6px;line-height:1.4}}code{{font-family:ui-monospace,monospace}}
</style></head><body><h1>VeriSight canary sheet</h1>
<p class="meta">{len(pairs)} twin pairs &middot; {2 * len(pairs)} images &middot; seed {man.get('seed', (man.get('sweep') or {}).get('seed'))} &middot; realism {man['realism']['preset']}
&middot; auditor rejections during generation: {man['audit_rejections']} {html.escape(str(man['rejection_counts']))}
&middot; merkle {man['merkle_root'][:16]}<br>Check: every <b style="color:#00a000">green</b> polygon hugs the true visual target
(also on tilted images), and every question is answerable by a person.</p>{''.join(cards)}</body></html>"""
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(doc, encoding="utf-8", newline="\n")
    return out_html
