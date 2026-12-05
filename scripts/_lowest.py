"""Dev tool: among accepted pairs under a preset, save the image whose measured text contrast is lowest."""
import sys
from pathlib import Path
from PIL import Image
from verisight.core.schema import RealismConfig
from verisight.domains import registry
from verisight.domains.base import RenderContext
from verisight.factory import GenerationError, compile_pair

out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
with RenderContext() as ctx:
    for preset in ("scan_print", "glare_jpeg", "phone_capture"):
        best = None
        for st in registry.all_subtypes():
            for seed in (5, 6):
                try:
                    cp = compile_pair(st, "p", seed, "adversarial", RealismConfig(preset=preset), ctx)
                except GenerationError:
                    continue
                m = cp.pair.original.audit_receipt.measurements["min_post_realism_contrast"]
                if best is None or m < best[0]:
                    best = (m, st.name, cp.images["p.o"])
        print(preset, best[0], best[1])
        Image.fromarray(best[2]).save(out / f"lowest_{preset}.png")
