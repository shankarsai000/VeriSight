"""Dev tool: one tiny text request per Gemini model to see which ones this key can call right now.

    python scripts/gemini_probe.py [model ...]

Prints HTTP status, the reply, thinking-token use and - on a quota error - the metric and limit Google names.
Costs a handful of tokens per model. Nothing is written to the ledger.
"""
from __future__ import annotations

import os
import re
import sys
import time

import httpx
from dotenv import load_dotenv

DEFAULT = ["gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite",
           "gemini-3.1-pro-preview", "gemini-pro-latest", "gemini-4-neon", "gemini-4-argon", "gemini-4-carbon", "gemini-4-hydrogen",
           "gemma-4-31b-it"]


def main() -> None:
    load_dotenv(".env")
    key = os.environ["GEMINI_API_KEY"]
    for m in sys.argv[1:] or DEFAULT:
        try:
            r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent", headers={"x-goog-api-key": key},
                           json={"contents": [{"role": "user", "parts": [{"text": "Reply with the single word OK."}]}],
                                 "generationConfig": {"maxOutputTokens": 512, "temperature": 0}}, timeout=60)
        except httpx.HTTPError as ex:
            print(f"{m:26s} {type(ex).__name__}")
            continue
        if r.status_code == 200:
            d = r.json()
            c = d["candidates"][0]
            txt = "".join(p.get("text", "") for p in c.get("content", {}).get("parts", []) if not p.get("thought"))
            u = d.get("usageMetadata", {})
            print(f"{m:26s} 200 text={txt.strip()[:12]!r} finish={c.get('finishReason')} thoughts={u.get('thoughtsTokenCount')}")
        else:
            msg = r.json().get("error", {}).get("message", r.text)
            quota = re.findall(r"metric: ([^,\n]+), limit: (\d+)", msg)
            print(f"{m:26s} {r.status_code} {quota or msg[:140]!r}")
        time.sleep(1.0)


if __name__ == "__main__":
    main()
