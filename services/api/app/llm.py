"""Optional adapter for a LOCALLY HOSTED language model exposing an OpenAI-compatible /v1/chat/completions endpoint (e.g. a self-hosted server).
Disabled unless LLM_BASE_URL is set. Only aggregated statistics are ever sent - never personal data. Output is always queued for human review."""
import json, urllib.request
from . import state


def enabled():
    return bool(state.cfg("LLM_BASE_URL"))


def narrate(facts, instruction="Write a concise, neutral summary for a government officer. Use only the facts given. Do not speculate or recommend sanctions."):
    if not enabled():
        return None
    body = {"model": state.cfg("LLM_MODEL", "local-model"), "temperature": 0.2, "messages": [{"role": "system", "content": instruction}, {"role": "user", "content": json.dumps(facts)[:6000]}]}
    req = urllib.request.Request(state.cfg("LLM_BASE_URL").rstrip("/") + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + state.cfg("LLM_API_KEY")} if state.cfg("LLM_API_KEY") else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())["choices"][0]["message"]["content"].strip()[:4000]
    except Exception:
        return None  # fall back to the deterministic summary
