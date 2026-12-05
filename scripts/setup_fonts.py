"""Download (if missing) and SHA-256 verify the bundled open-source fonts.

The three .ttf files are committed to the repo, so on a normal clone this
script only *verifies* them and never touches the network. Pinned digests make
a silently swapped font (which would shift every glyph box and therefore every
ground-truth polygon) a hard failure instead of a mystery.

    python scripts/setup_fonts.py            # verify, download what is missing
    python scripts/setup_fonts.py --offline  # verify only
"""
from __future__ import annotations

import argparse
import hashlib
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

FONT_DIR = Path(__file__).resolve().parents[1] / "assets" / "fonts"

INTER_ZIP = "https://github.com/rsms/inter/releases/download/v4.1/Inter-4.1.zip"
JB_RAW = "https://github.com/JetBrains/JetBrainsMono/raw/v2.304/fonts/ttf/JetBrainsMono-Regular.ttf"

# name -> (source url, member inside zip or None, pinned sha256)
FONTS: dict[str, tuple[str, str | None, str]] = {
    "Inter-Regular.ttf": (INTER_ZIP, "extras/ttf/Inter-Regular.ttf", "40d692fce188e4471e2b3cba937be967878f631ad3ebbbdcd587687c7ebe0c82"),
    "Inter-Bold.ttf": (INTER_ZIP, "extras/ttf/Inter-Bold.ttf", "288316099b1e0a47a4716d159098005eef7c0066921f34e3200393dbdb01947f"),
    "JetBrainsMono-Regular.ttf": (JB_RAW, None, "a0bf60ef0f83c5ed4d7a75d45838548b1f6873372dfac88f71804491898d138f"),
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "font-setup"})
    with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310 (pinned https urls)
        return resp.read()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="verify only, never download")
    args = ap.parse_args()

    FONT_DIR.mkdir(parents=True, exist_ok=True)
    blobs: dict[str, bytes] = {}
    ok = True
    for name, (url, member, pinned) in FONTS.items():
        path = FONT_DIR / name
        if not path.exists():
            if args.offline:
                print(f"MISSING  {name}")
                ok = False
                continue
            if url not in blobs:
                print(f"download {url}")
                blobs[url] = fetch(url)
            data = blobs[url]
            if member is not None:
                with zipfile.ZipFile(io.BytesIO(data)) as zf:
                    data = zf.read(member)
            if sha256(data) != pinned:
                print(f"REJECTED {name}: downloaded sha256 {sha256(data)} != pinned {pinned}")
                ok = False
                continue
            path.write_bytes(data)
        digest = sha256(path.read_bytes())
        if digest == pinned:
            print(f"OK       {name}  sha256={digest[:16]}…  {path.stat().st_size:,} bytes")
        else:
            print(f"MISMATCH {name}: sha256 {digest} != pinned {pinned}")
            ok = False
    print("fonts verified" if ok else "FONT SETUP FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
