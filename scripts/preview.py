"""Dev tool: render one clean twin pair per subtype with entity overlays, no audit, no realism.

    python scripts/preview.py OUT_DIR [domain] [seed] [tier]
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from verisight.core.rng import Rng
from verisight.domains import registry
from verisight.domains.base import RenderContext, edit_distance


def overlay(draft, target_id: str) -> Image.Image:
    im = Image.fromarray(draft.image).convert("RGB")
    d = ImageDraw.Draw(im)
    for e in draft.entities:
        col = (0, 170, 0) if e.entity_id == target_id else ((230, 180, 0) if e.kind == "text" else (150, 150, 255))
        poly = [tuple(p) for p in (e.evidence if (e.entity_id == target_id and e.evidence) else e.polygon)]
        d.polygon(poly, outline=col, width=3 if e.entity_id == target_id else 1)
    return im


def main() -> None:
    out = Path(sys.argv[1])
    dom = sys.argv[2] if len(sys.argv) > 2 else None
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    tier = sys.argv[4] if len(sys.argv) > 4 else "medium"
    out.mkdir(parents=True, exist_ok=True)
    with RenderContext() as ctx:
        for st in registry.all_subtypes():
            if dom and st.domain != dom and st.name != dom:
                continue
            rng = Rng(seed, st.domain, st.name, tier)
            spec = st.build(rng.child("build"), tier)
            spec2, desc = st.mutate(spec, rng.child("mutate"))
            s1, s2 = st.solve(spec), st.solve(spec2)
            print(f"{st.name:26s} A={s1.expected!r:12} A'={s2.expected!r:12} edit={edit_distance(spec, spec2)} | {desc}")
            print("   Q:", spec["question"]["text"])
            a, b = overlay(st.render(spec, ctx), s1.target_entity_id), overlay(st.render(spec2, ctx), s2.target_entity_id)
            both = Image.fromarray(np.hstack([np.asarray(a), np.asarray(b)]))
            both.save(out / f"{st.name}_{tier}_{seed}.png")


if __name__ == "__main__":
    main()
