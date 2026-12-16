#!/usr/bin/env python3
"""Local OpenAI-compatible shim: last30days -> OpenCode Go.

Why this exists
---------------
last30days' reasoning layer (planner, rerank, FunJudge) speaks either Gemini, OpenAI
Responses, xAI or OpenRouter. None of those is our provider; OpenCode Go is. Pointing
last30days straight at OpenCode fails for one specific reason:

    HTTP 400 {"type":"error","error":{"type":"MissingSessionID",
              "message":"Request is missing x-opencode-session ..."}}

OpenCode routes chat/responses traffic per session and its own clients send that header.
last30days' HTTP client sends only `Authorization` and `Content-Type`, and we do not want
to patch the skill's `providers.py` on every upstream update. So this 200-line shim sits on
localhost and adds the header.

Wire-up (in ~/.config/last30days/.env):
    LAST30DAYS_REASONING_PROVIDER=openai
    OPENAI_BASE_URL=http://127.0.0.1:8660/v1
    OPENAI_API_KEY=local-proxy            # presence only; the real key lives in Hermes .env
    LAST30DAYS_PLANNER_MODEL=deepseek-v4.1-flash
    LAST30DAYS_RERANK_MODEL=deepseek-v4.1-flash

Routes:
    POST /v1/responses          -> https://opencode.ai/zen/go/v1/responses
    POST /v1/chat/completions   -> https://opencode.ai/zen/go/v1/chat/completions
    GET  /v1/models             -> https://opencode.ai/zen/go/v1/models
    GET  /health                -> local status

Model aliases: any model name not served by OpenCode (e.g. `hermes`, `gpt-5.1`) is rewritten
to OPENCODE_DEFAULT_MODEL so a stale pin cannot 404.

Run: systemd user unit `l30-opencode-proxy.service` (see pantheon/scripts/).
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

UPSTREAM = "https://opencode.ai/zen/go/v1"
DEFAULT_MODEL = os.environ.get("OPENCODE_DEFAULT_MODEL", "deepseek-v4.1-flash")
PORT = int(os.environ.get("L30_PROXY_PORT", "8660"))
HOST = os.environ.get("L30_PROXY_HOST", "127.0.0.1")
ENV_FILE = Path.home() / ".hermes" / ".env"
LOG_PATH = Path.home() / ".hermes" / "logs" / "l30-opencode-proxy.log"


def _api_key() -> str:
    """Hermes' OpenCode Go key: env first, then ~/.hermes/.env."""
    key = os.environ.get("OPENCODE_GO_API_KEY")
    if key:
        return key
    try:
        for raw in ENV_FILE.read_text(errors="replace").splitlines():
            line = raw.strip()
            if line.startswith("OPENCODE_GO_API_KEY=") and not line.startswith("#"):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def _log(fields: dict) -> None:
    record = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **fields}
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except OSError:
        pass


def _known_models() -> set[str]:
    """Model ids served by OpenCode Go; cached for a minute to keep the hot path cheap."""
    cache = getattr(_known_models, "_cache", None)
    if cache and time.time() - cache[0] < 60:
        return cache[1]
    key = _api_key()
    models: set[str] = {DEFAULT_MODEL}
    if key:
        req = urllib.request.Request(
            f"{UPSTREAM}/models",
            headers={"Authorization": f"Bearer {key}", "User-Agent": "l30-opencode-proxy/1.0"},
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                payload = json.loads(resp.read().decode())
            models |= {str(m.get("id")) for m in payload.get("data", []) if m.get("id")}
        except (urllib.error.URLError, json.JSONDecodeError, TimeoutError):
            pass
    _known_models._cache = (time.time(), models)  # type: ignore[attr-defined]
    return models


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "l30-opencode-proxy/1.0"

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003 - stdlib signature
        """Silence the default per-request stderr line; we log structured JSON instead."""

    # ── helpers ──────────────────────────────────────────────────────────────
    def _send(self, status: int, payload: bytes, ctype: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        try:
            self.wfile.write(payload)
        except BrokenPipeError:
            pass

    def _error(self, status: int, kind: str, message: str) -> None:
        self._send(status, json.dumps({"error": {"type": kind, "message": message}}).encode())

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def _forward(self, path: str, body: bytes, model: str = "") -> None:
        key = _api_key()
        if not key:
            self._error(503, "proxy_misconfigured", "OPENCODE_GO_API_KEY not found")
            return
        started = time.monotonic()
        request = urllib.request.Request(
            f"{UPSTREAM}{path}",
            data=body if body else None,
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                # The whole reason this shim exists.
                "x-opencode-session": f"l30-{uuid.uuid4().hex[:16]}",
                "User-Agent": "l30-opencode-proxy/1.0",
            },
            method="POST" if body else "GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as resp:
                payload = resp.read()
                status = resp.status
        except urllib.error.HTTPError as exc:
            payload = exc.read()
            status = exc.code
        except (urllib.error.URLError, TimeoutError) as exc:
            _log({"route": path, "model": model, "status": 504, "error": str(exc)[:200],
                  "elapsed_s": round(time.monotonic() - started, 2)})
            self._error(504, "upstream_unreachable", str(exc)[:300])
            return
        _log({"route": path, "model": model, "status": status,
              "elapsed_s": round(time.monotonic() - started, 2), "bytes": len(payload)})
        self._send(status, payload)

    # ── routes ───────────────────────────────────────────────────────────────
    def do_GET(self) -> None:  # noqa: N802 - stdlib signature
        if self.path.startswith("/health"):
            self._send(200, json.dumps({"ok": True, "upstream": UPSTREAM,
                                        "default_model": DEFAULT_MODEL}).encode())
            return
        if self.path.startswith("/v1/models"):
            self._forward("/models", b"")
            return
        self._error(404, "not_found", f"no route {self.path}")

    def do_POST(self) -> None:  # noqa: N802 - stdlib signature
        raw = self._read_body()
        try:
            payload = json.loads(raw or b"{}")
        except json.JSONDecodeError as exc:
            self._error(400, "invalid_json", str(exc))
            return
        model = str(payload.get("model") or "")
        if model and model not in _known_models():
            payload["model"] = DEFAULT_MODEL
            model = DEFAULT_MODEL
            raw = json.dumps(payload).encode()
        if self.path.startswith("/v1/responses"):
            self._forward("/responses", raw, model)
            return
        if self.path.startswith("/v1/chat/completions"):
            self._forward("/chat/completions", raw, model)
            return
        self._error(404, "not_found", f"no route {self.path}")


def main() -> int:
    if not _api_key():
        print("l30-opencode-proxy: OPENCODE_GO_API_KEY not found in env or ~/.hermes/.env",
              file=sys.stderr)
        return 1
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"l30-opencode-proxy listening on http://{HOST}:{PORT} -> {UPSTREAM} "
          f"(default model {DEFAULT_MODEL})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
