"""Python bridge to the native C++ ``open-source-parsers/jsoncpp`` bundle verifier."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
BUILD_DIR = ROOT / "native" / "jsoncpp_verifier" / "build"
BUILD_CMD = "cmake -S native/jsoncpp_verifier -B native/jsoncpp_verifier/build && cmake --build native/jsoncpp_verifier/build --config Release"


def find_binary() -> Path | None:
    """Locate the compiled ``verisight_jsoncpp_check`` binary if present."""
    env_bin = os.environ.get("VERISIGHT_JSONCPP_BIN")
    if env_bin:
        p = Path(env_bin)
        if p.is_file():
            return p

    candidates = [
        BUILD_DIR / "Release" / "verisight_jsoncpp_check.exe",
        BUILD_DIR / "Release" / "verisight_jsoncpp_check",
        BUILD_DIR / "Debug" / "verisight_jsoncpp_check.exe",
        BUILD_DIR / "verisight_jsoncpp_check.exe",
        BUILD_DIR / "verisight_jsoncpp_check",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def verify_bundle_jsoncpp(dataset_dir: Path) -> dict[str, Any]:
    """Run ``verisight_jsoncpp_check`` on ``dataset_dir`` if compiled, or return build instructions."""
    binary = find_binary()
    if binary is None:
        return {
            "available": False,
            "parser": "open-source-parsers/jsoncpp",
            "binary": None,
            "build_cmd": BUILD_CMD,
        }

    proc = subprocess.run(
        [str(binary), str(dataset_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        payload = {
            "ok": proc.returncode == 0,
            "parser": "open-source-parsers/jsoncpp",
            "problems": [proc.stderr.strip() or proc.stdout.strip() or f"exit code {proc.returncode}"],
        }
    payload["available"] = True
    payload["binary"] = str(binary)
    payload["returncode"] = proc.returncode
    return payload
