"""Core-200 golden benchmark: generate (if missing) and evaluate the committed bundle with real models.

    python scripts/run_core200.py --resume                       # every model whose provider key is in .env
    python scripts/run_core200.py --models gemini-2.5-flash,openrouter:qwen/qwen2.5-vl-72b-instruct:free

100 counterfactual pairs (25 per domain, all four tiers, mixed realism) = 200 images.
Responses land in data/golden_bundle/cache.db; re-running costs nothing for what is already answered.
A provider that runs out of free quota is checkpointed (PENDING_QUOTA) and picked up on the next run.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "data" / "golden_bundle"
SEED = 2026
# One default model per provider; override with --models once `verisight providers --probe` shows what is live.
DEFAULTS = {"gemini": "gemini-2.5-flash", "openrouter": "qwen/qwen2.5-vl-72b-instruct:free",
            "groq": "meta-llama/llama-4-scout-17b-16e-instruct", "github": "gpt-4o-mini"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default=None)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    cli = [sys.executable, "-m", "verisight.cli"]
    if not (BUNDLE / "manifest.json").exists():
        rc = subprocess.call(cli + ["generate", "--count-per-domain", "25", "--seed", str(SEED), "--realism", "enterprise_mix",
                                    "--out", str(BUNDLE), "--quiet"], cwd=str(ROOT))
        if rc:
            return rc
    models = args.models
    if not models:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
        from verisight.eval.providers import PROVIDERS

        models = ",".join(m for name, m in DEFAULTS.items() if PROVIDERS[name].available())
    if not models:
        print("No provider key found in .env (GEMINI_API_KEY / OPENROUTER_API_KEY / GROQ_API_KEY / GITHUB_TOKEN).\n"
              "The bundle is generated and verified, but no model was evaluated - and no numbers are made up in its place.")
        return 2
    cmd = cli + ["benchmark", "--input", str(BUNDLE), "--models", models, "--resume"]
    if args.limit:
        cmd += ["--limit", str(args.limit)]
    rc = subprocess.call(cmd, cwd=str(ROOT))
    subprocess.call(cli + ["report", "--input", str(BUNDLE)], cwd=str(ROOT))
    return rc


if __name__ == "__main__":
    sys.exit(main())
