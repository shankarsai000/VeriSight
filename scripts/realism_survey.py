"""Dev tool: for every (preset, subtype, tier) report whether a pair survives the auditor and why not.

    python scripts/realism_survey.py [OUT_DIR_FOR_SAMPLE_IMAGES]
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

from verisight.core.schema import RealismConfig
from verisight.domains import registry
from verisight.domains.base import RenderContext
from verisight.factory import GenerationError, compile_pair


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if out:
        out.mkdir(parents=True, exist_ok=True)
    fails = total = 0
    with RenderContext() as ctx:
        for preset in ("phone_capture", "scan_print", "glare_jpeg"):
            for st in registry.all_subtypes():
                for tier in ("easy", "adversarial"):
                    total += 1
                    try:
                        cp = compile_pair(st, "p", 5, tier, RealismConfig(preset=preset), ctx)
                        rej, ok = cp.rejections, "ok  "
                        m = cp.pair.original.audit_receipt.measurements
                        info = f"text>={m['min_post_realism_contrast']} mark={m.get('post_realism_target_mark_contrast')}"
                        if out and tier == "adversarial":
                            Image.fromarray(cp.images["p.o"]).save(out / f"{preset}_{st.name}.png")
                    except GenerationError as ex:
                        rej, ok, info = ex.rejections, "FAIL", ""
                        fails += 1
                    a = [r for r in rej if r["stage"] == "audit"]
                    print(f"{preset:14s} {st.name:26s} {tier:11s} {ok} {info} audit_rej={len(a)} {(a[-1]['detail'][:140] if a else '')}")
    print(f"\n{fails} of {total} combinations failed")


if __name__ == "__main__":
    main()
