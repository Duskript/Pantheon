#!/usr/bin/env python3
"""
Wrapper: run extract-entities.py for the pre-Hades cron job.

Why this wrapper exists:
1. The .env historically had MINIMAX_API_KEY set to a bogus value, and
   extract-entities.py prioritises that over OPENCODE_GO_API_KEY — so it
   tried MiniMax and failed with 401. We neutralise MINIMAX_API_KEY.
2. OPENCODE_GO_API_KEY was MOVED OUT of ~/.hermes/.env into the Hermes
   credential pool (~/.hermes/auth.json -> credential_pool.opencode-go).
   extract-entities.py still only reads .env, so we source the key from
   the pool (priority 0 / last_status ok) and inject it as an env var
   (OPENCODE_GO_API_KEY is in the script's _ENV_OVERRIDES, so our value
   wins over anything in .env).
3. OPENCODE_GO_BASE_URL must be the FULL endpoint URL for extract-entities.py:
   it POSTs to LLM_API_URL directly with no path appended, so it needs
   ".../v1/chat/completions". The credential pool stores the bare base
   (https://opencode.ai/zen/go/v1) — we normalize it.
4. Model overrides: .env had "gemma4:31b-cloud" (an Ollama model) which
   does not exist on OpenCode Go. Pin OpenCode Go-compatible models.

Runs as a no_agent cron script — no Hermes LLM session needed.
"""

import json
import os
import pathlib
import subprocess
import sys

# NOTE: must NOT use $HOME — cron/profile sessions may set HOME to the profile
# home (e.g. ~/.hermes/profiles/thoth/home). Resolve the real user home like
# extract-entities.py does with _REAL_HOME = os.path.expanduser("~").
_REAL_HOME = os.path.expanduser("~")
_SCRIPT = pathlib.Path(_REAL_HOME) / "athenaeum" / "scripts" / "extract-entities.py"
_AUTH_JSON = pathlib.Path(_REAL_HOME) / ".hermes" / "auth.json"


def _pool_key() -> tuple[str, str] | None:
    """Return (access_token, base_url) for the best opencode-go pool entry.

    Selection: entries with last_status == 'ok' preferred, then priority
    ascending. Never prints the secret.
    """
    try:
        data = json.loads(_AUTH_JSON.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    pool = data.get("credential_pool", {}).get("opencode-go", [])
    if not isinstance(pool, list):
        return None
    ok_entries = [e for e in pool if isinstance(e, dict) and e.get("access_token") and e.get("last_status") == "ok"]
    entries = ok_entries or [e for e in pool if isinstance(e, dict) and e.get("access_token")]
    if not entries:
        return None
    best = min(entries, key=lambda e: e.get("priority", 99))
    token = best["access_token"].strip()
    base = (best.get("base_url") or "https://opencode.ai/zen/go/v1").strip()
    return (token, base)


def _normalize_endpoint(url: str) -> str:
    """extract-entities.py POSTs to LLM_API_URL directly — it needs the FULL
    endpoint URL, not the bare base. The credential pool stores the base
    (https://opencode.ai/zen/go/v1); append /chat/completions if missing."""
    url = url.strip().rstrip("/")
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    return url


def main():
    env = os.environ.copy()

    # 1. Neutralise bogus MiniMax / Ollama keys so the script routes to OpenCode Go
    env["MINIMAX_API_KEY"] = ""       # empties so extract-entities.py skips the minimax branch
    env.pop("OLLAMA_API_KEY", None)   # not configured — skip ollama branch too

    # 2. Source OPENCODE_GO_API_KEY: env var first (explicit override), else credential pool
    if not env.get("OPENCODE_GO_API_KEY"):
        picked = _pool_key()
        if picked:
            token, base = picked
            env["OPENCODE_GO_API_KEY"] = token
            env["OPENCODE_GO_BASE_URL"] = _normalize_endpoint(base)
            print(f"OPENCODE_GO_API_KEY sourced from auth.json credential pool ({len(token)} chars)", flush=True)
        else:
            print("WARNING: no OPENCODE_GO_API_KEY in env or credential pool", flush=True)
    else:
        # Key already in env — still make sure the endpoint is the full URL
        if env.get("OPENCODE_GO_BASE_URL"):
            env["OPENCODE_GO_BASE_URL"] = _normalize_endpoint(env["OPENCODE_GO_BASE_URL"])

    # 3. Model overrides — .env has an Ollama model name that won't work on OpenCode Go
    env["ATHENAEUM_EXTRACT_MODEL"] = "deepseek-v4-flash"
    env["ATHENAEUM_EXTRACT_MODEL_FALLBACK"] = "qwen3.5-plus"
    env["PYTHONUNBUFFERED"] = "1"

    # 4. Build args — pass through any CLI flags, default --workers 2
    args = list(sys.argv[1:])
    if not any(a.startswith("--workers") for a in args):
        args.extend(["--workers", "2"])

    # 5. Run
    cmd = [sys.executable, str(_SCRIPT)] + args
    print(f"Running: {' '.join(str(c) for c in cmd)}", flush=True)
    print(f"MINIMAX_API_KEY cleared: will route to OPENCODE_GO_API_KEY", flush=True)
    print(f"Model: {env.get('ATHENAEUM_EXTRACT_MODEL', '(default deepseek-v4-flash)')}", flush=True)
    print(f"Endpoint: {env.get('OPENCODE_GO_BASE_URL', '(default)')}", flush=True)
    print("---", flush=True)

    result = subprocess.run(cmd, env=env, capture_output=False, text=True)
    sys.exit(result.returncode)


if __name__ == "__main__":
    main()
