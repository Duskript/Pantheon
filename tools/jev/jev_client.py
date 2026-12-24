"""Minimal Jev / System One decision client for Pantheon.

Endpoint: https://opencode.ai/inference/go/systemone/v1/systemone (OpenCode Go key)
Docs: https://opencode.ai/docs/console/models#jev
Types: noul (yes/no probability), choice (softmax over criteria keys),
       score (rubric position over criteria list).
No tools, no reasoning, no chat — returns typed values only.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

BASE_URL = os.environ.get(
    "JEV_BASE_URL", "https://opencode.ai/inference/go/systemone/v1/systemone"
)
USER_AGENT = "pantheon-jev/1.0"
DEFAULT_MODEL = os.environ.get("JEV_MODEL", "jev-1.14")


def _pool_key() -> str:
    """Highest-priority healthy opencode-go key from the Hermes credential pool.

    The Go key in ``~/.hermes/.env`` goes stale whenever the subscription is
    renewed/rotated — a stale key answers 403 "subscription has ended" and
    silently zeroes the Jev shadow. The pool is the rotating source of truth,
    so prefer it and treat the env var as a fallback only.
    """
    try:
        auth_path = os.path.expanduser("~/.hermes/auth.json")
        with open(auth_path) as fh:
            pool = json.load(fh).get("credential_pool", {})
        entries = [e for e in (pool.get("opencode-go") or []) if isinstance(e, dict)]
    except (OSError, json.JSONDecodeError, AttributeError):
        return ""
    entries.sort(key=lambda e: int(e.get("priority") or 99))
    for e in entries:
        if e.get("last_error_code") in (401, 403):
            continue
        tok = e.get("access_token") or e.get("api_key") or ""
        if tok:
            return tok
    return ""


def _key() -> str:
    key = _pool_key() or os.environ.get("OPENCODE_GO_API_KEY") or os.environ.get("OPENCODE_API_KEY")
    if not key:
        raise RuntimeError("OPENCODE_GO_API_KEY not set")
    return key


def decide(state, questions, model: str = DEFAULT_MODEL, timeout: int = 90) -> dict:
    """Send one System One request. Returns {answers, usage, latency_s}."""
    body = {"model": model, "state": state, "questions": questions}
    data = json.dumps(body).encode()
    req = urllib.request.Request(
        BASE_URL,
        data=data,
        headers={
            "Authorization": f"Bearer {_key()}",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    started = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode()[:800]
        raise RuntimeError(f"jev HTTP {exc.code}: {detail}") from exc
    payload["latency_s"] = round(time.monotonic() - started, 3)
    return payload


def noul(text: str) -> dict:
    return {"type": "noul", "instructions": text}


def choice(text: str, criteria: dict) -> dict:
    return {"type": "choice", "instructions": text, "criteria": criteria}


def score(text: str, criteria: list) -> dict:
    return {"type": "score", "instructions": text, "criteria": list(criteria)}


def answer_text(payload: dict, qid: str) -> object:
    """Collapse one answer for `qid` into the most useful scalar or label.

    choice answers arrive as {"choice": "<key>", "confidence": .., "probabilities": {..},
    "legend": {..}}; score answers as a normalized 0..1 rubric position.
    """
    ans = payload["answers"][qid]
    kind = ans.get("type")
    if kind == "noul":
        return ans.get("noul")
    if kind == "choice":
        label = ans.get("choice")
        if isinstance(label, str):
            return label
        probs: dict = ans.get("probabilities") or {}
        return max(probs, key=lambda k: probs[k]) if probs else None
    if kind == "score":
        return ans.get("score")
    return ans


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1:
        state = " ".join(sys.argv[1:])
        out = decide(state, {"probe": noul("Is this urgent?")})
        print(json.dumps(out, indent=2))
    else:
        print("usage: python jev_client.py <state text>")
