"""Dev tool: time a few real tasks on a local Ollama vision model, with thinking off and on.

    OLLAMA_HOST=http://127.0.0.1:11435 python scripts/ollama_probe.py qwen3.6:35b-a3b-mtp-q4_K_M [data/golden_bundle]

Prints latency, token counts and the symbolic verdict for each call. Nothing is written to the ledger.
"""
from __future__ import annotations

import base64
import os
import sys
import time

import httpx

from verisight.eval.providers import SYSTEM_PROMPT
from verisight.factory import load_pairs
from verisight.verification.answer_verifier import verify_response


def main() -> None:
    model = sys.argv[1]
    bundle = sys.argv[2] if len(sys.argv) > 2 else "data/golden_bundle"
    host = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
    pairs = load_pairs(bundle)
    picks = [pairs[0].original, pairs[len(pairs) // 3].original, pairs[2 * len(pairs) // 3].counterfactual]
    for think, tasks in ((False, picks), (True, picks[:1])):
        for t in tasks:
            img = base64.b64encode(open(os.path.join(bundle, t.image_path), "rb").read()).decode()
            body = {"model": model, "stream": False, "think": think, "options": {"temperature": 0, "num_predict": 2048},
                    "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                                 {"role": "user", "content": t.question.prompt_text, "images": [img]}]}
            t0 = time.time()
            r = httpx.post(f"{host}/api/chat", json=body, timeout=900)
            dt = time.time() - t0
            d = r.json()
            msg = d.get("message") or {}
            content = msg.get("content") or ""
            v = verify_response(t, model, content)
            print(f"think={think!s:5} {t.scene_graph.subtype:24s} {dt:6.1f}s http={r.status_code} in={d.get('prompt_eval_count')} "
                  f"out={d.get('eval_count')} thinking_chars={len(msg.get('thinking') or '')} AA={v.aa} GA={v.ga_strict} "
                  f"expected={t.question.expected_answer!r} | {content[:100]!r} {str(d.get('error', ''))[:160]}")


if __name__ == "__main__":
    main()
