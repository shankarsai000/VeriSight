"""Build the visual canary sheet (same as `verisight canary`).

    python scripts/build_canary_sheet.py data/canary [data/canary/canary_sheet.html]
"""
from __future__ import annotations

import sys
from pathlib import Path

from verisight.canary import build_canary_sheet

if __name__ == "__main__":
    src = Path(sys.argv[1])
    print(build_canary_sheet(src, Path(sys.argv[2]) if len(sys.argv) > 2 else src / "canary_sheet.html"))
