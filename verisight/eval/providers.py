"""Zero-cost VLM provider registry and wire formats.

Every provider here has a free tier; none requires a paid plan. Limits below are
deliberately conservative client-side throttles (requests per minute / per day,
concurrency), not promises about the providers' quotas - those change, so the
runner also honours 429 / Retry-After and checkpoints on quota exhaustion.

Model ids drift faster than code. `verisight providers --probe` lists what each
configured key can actually call today; any id can be forced with the explicit
form  provider:model-id  (e.g.  openrouter:qwen/qwen2.5-vl-72b-instruct:free).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Optional

PROMPT_VERSION = "v1.0"

SYSTEM_PROMPT = """You are being evaluated on visual precision. Inspect the attached image carefully.
Return ONLY a single valid JSON object with no markdown fences or extra commentary:
{
  "answer": "<exact concise answer string or number with unit if asked>",
  "evidence_point": [x, y],
  "confidence": <float between 0.0 and 1.0>,
  "reasoning_brief": "<one short sentence citing what you observed>"
}
Coordinate specification:
- "evidence_point" MUST be a 2-element integer array [x, y] in normalized [0, 1000] coordinates,
  where [0, 0] is the top-left corner of the image and [1000, 1000] is the bottom-right corner,
  pointing directly inside the primary visual element that justifies your answer."""


@dataclass(frozen=True)
class Provider:
    name: str
    kind: str  # openai | gemini | ollama
    base_url: str
    env_key: Optional[str]
    rpm: int
    rpd: int
    concurrency: int
    models: tuple[str, ...] = field(default_factory=tuple)

    def api_key(self) -> Optional[str]:
        return os.environ.get(self.env_key) if self.env_key else None

    def available(self) -> bool:
        return self.kind == "ollama" or bool(self.api_key())


def _lim(provider: str, field_name: str, default: int) -> int:
    """Client-side limit, overridable per provider: VERISIGHT_<PROVIDER>_<RPM|RPD|CONCURRENCY> (paid tiers allow more)."""
    return int(os.environ.get(f"VERISIGHT_{provider.upper()}_{field_name}", default))


PROVIDERS: dict[str, Provider] = {
    "gemini": Provider("gemini", "gemini", "https://generativelanguage.googleapis.com/v1beta", "GEMINI_API_KEY",
                       _lim("gemini", "RPM", 10), _lim("gemini", "RPD", 1000), _lim("gemini", "CONCURRENCY", 2),
                       # verified live on a new free-tier key on 2026-11-30 (the blueprint's gemini-2.5-* ids return 404 for new users)
                       ("gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemma-4-31b-it", "gemma-4-26b-a4b-it")),
    "openrouter": Provider("openrouter", "openai", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", 12, 900, 2,
                           ("qwen/qwen2.5-vl-72b-instruct:free", "qwen/qwen2.5-vl-32b-instruct:free", "google/gemma-3-27b-it:free",
                            "mistralai/pixtral-12b:free", "meta-llama/llama-3.2-11b-vision-instruct:free")),
    "groq": Provider("groq", "openai", "https://api.groq.com/openai/v1", "GROQ_API_KEY", 20, 900, 2,
                     ("meta-llama/llama-4-scout-17b-16e-instruct",)),
    "github": Provider("github", "openai", "https://models.inference.ai.azure.com", "GITHUB_TOKEN", 8, 140, 1,
                       ("gpt-4o-mini", "gpt-4o", "Phi-4-multimodal-instruct")),
    "ollama": Provider("ollama", "ollama", os.environ.get("OLLAMA_HOST", "http://localhost:11434"), None, 600, 10 ** 9, 1,
                       ("qwen2.5vl:7b", "minicpm-v")),
}


def resolve(model_id: str) -> tuple[Provider, str]:
    """model id -> (provider, wire model name). Accepts 'provider:model' or a bare known id."""
    head, _, rest = model_id.partition(":")
    if head in PROVIDERS and rest:
        p = PROVIDERS[head]
        if p.name == "ollama":  # re-read so OLLAMA_HOST set after import is honoured
            p = Provider(p.name, p.kind, os.environ.get("OLLAMA_HOST", p.base_url), None, p.rpm, p.rpd, p.concurrency, p.models)
        return p, rest
    for p in PROVIDERS.values():
        if model_id in p.models:
            return resolve(f"{p.name}:{model_id}")
    if model_id.endswith(":free") or "/" in model_id:
        return PROVIDERS["openrouter"], model_id
    raise KeyError(f"unknown model '{model_id}': use provider:model (providers: {', '.join(PROVIDERS)})")


def build_request(p: Provider, model: str, user_text: str, image_png_b64: Optional[str], temperature: float, max_tokens: int,
                  system: str = SYSTEM_PROMPT) -> tuple[str, dict, dict]:
    """-> (url, headers, json_body) for one multimodal chat call."""
    key = p.api_key()
    if p.kind == "openai":
        content: list[dict] = [{"type": "text", "text": user_text}]
        if image_png_b64:
            content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_png_b64}"}})
        body = {"model": model, "temperature": temperature, "max_tokens": max_tokens,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]}
        return f"{p.base_url}/chat/completions", {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, body
    if p.kind == "gemini":
        parts: list[dict] = [{"text": user_text}]
        if image_png_b64:
            parts.append({"inline_data": {"mime_type": "image/png", "data": image_png_b64}})
        body = {"contents": [{"role": "user", "parts": parts}],
                "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens}}
        if model.startswith("gemma"):  # Gemma endpoints reject systemInstruction: fold it into the user turn
            parts.insert(0, {"text": system})
        else:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        return f"{p.base_url}/models/{model}:generateContent", {"x-goog-api-key": key or "", "Content-Type": "application/json"}, body
    if p.kind == "ollama":
        msg: dict = {"role": "user", "content": user_text}
        if image_png_b64:
            msg["images"] = [image_png_b64]
        # think=False: measured on qwen3.6:35b (2026-11-30) - with thinking on, the model spent the whole 2048-token
        # budget reasoning and returned no answer. Local models are therefore evaluated with thinking disabled.
        body = {"model": model, "stream": False, "think": False, "options": {"temperature": temperature, "num_predict": max_tokens},
                "messages": [{"role": "system", "content": system}, msg]}
        return f"{p.base_url.rstrip('/')}/api/chat", {"Content-Type": "application/json"}, body
    raise ValueError(p.kind)


def parse_response(p: Provider, data: dict) -> tuple[str, Optional[int], Optional[int]]:
    """-> (text, prompt_tokens, completion_tokens). Raises ValueError when the payload carries no text."""
    try:
        if p.kind == "openai":
            msg = data["choices"][0]["message"]["content"]
            if isinstance(msg, list):
                msg = "".join(part.get("text", "") for part in msg if isinstance(part, dict))
            u = data.get("usage") or {}
            text, pt, ct = msg, u.get("prompt_tokens"), u.get("completion_tokens")
        elif p.kind == "gemini":
            parts = data["candidates"][0]["content"]["parts"]
            u = data.get("usageMetadata") or {}
            # parts flagged `thought` are the model's reasoning trace, not its answer
            text = "".join(x.get("text", "") for x in parts if not x.get("thought"))
            pt, ct = u.get("promptTokenCount"), u.get("candidatesTokenCount")
        else:
            text, pt, ct = data["message"]["content"], data.get("prompt_eval_count"), data.get("eval_count")
    except (KeyError, IndexError, TypeError) as ex:
        raise ValueError(f"no text in provider response: {str(data)[:300]}") from ex
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"empty text in provider response: {str(data)[:300]}")
    return text, pt, ct
