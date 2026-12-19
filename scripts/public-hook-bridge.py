#!/usr/bin/env python3
"""Public hook bridge — verifies provider signatures Hermes can't check directly,
then re-signs and forwards to the local Hermes webhook routes.

Reachable only from relay-7's Caddy (private Tailscale interface):

    POST /api/hooks/twenty              Twenty CRM webhooks (X-Twenty-Webhook-*)
    POST /api/hooks/gumroad/<token>     Gumroad Ping (form-encoded, path token)
    POST /api/hooks/gmail-push/<token>  Gmail Cloud Pub/Sub push -> gmail_hub.py
    GET  /healthz

Config lives in ~/.hermes/state/hook-bridge.json (re-read on every request so
secrets can rotate without a restart):

    {
      "listen_host": "100.115.50.41", "listen_port": 8096,
      "hermes_base": "http://127.0.0.1:8644",
      "twenty":  {"secret": "...", "route": "twenty-crm",   "route_secret": "..."},
      "gumroad": {"path_token": "...", "route": "gumroad-sales", "route_secret": "..."}
    }
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CONFIG_PATH = Path.home() / ".hermes" / "state" / "hook-bridge.json"
LOG_PATH = Path.home() / ".hermes" / "logs" / "public-hook-bridge.log"
DEFAULT_HOST = "100.115.50.41"
DEFAULT_PORT = 8096
DEFAULT_HERMES = "http://127.0.0.1:8644"
UPSTREAM_TIMEOUT = 30


def _log(line: str) -> None:
    """Append one timestamped line to the bridge log (never raises)."""
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write("%s %s\n" % (datetime.now(timezone.utc).isoformat(timespec="seconds"), line))
    except OSError:
        pass


def _load_config() -> dict:
    """Read the bridge config fresh on each request."""
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def _hmac_hex(secret: str, data: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), data, hashlib.sha256).hexdigest()


def _forward_to_hermes(route_cfg: dict, hermes_base: str, body: bytes) -> tuple[int, bytes]:
    """Re-sign the body with the Hermes route's HMAC V2 scheme and POST it."""
    ts = str(int(time.time()))
    sig = _hmac_hex(route_cfg["route_secret"], ts.encode("utf-8") + b"." + body)
    url = hermes_base.rstrip("/") + "/webhooks/" + route_cfg["route"]
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json", "X-Webhook-Timestamp": ts,
                 "X-Webhook-Signature-V2": sig},
    )
    try:
        with urllib.request.urlopen(req, timeout=UPSTREAM_TIMEOUT) as resp:
            return resp.status, resp.read()[:500]
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()[:500]
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return 502, json.dumps({"status": "error", "detail": f"hermes unreachable: {exc}"}).encode()


def _verify_twenty(secret: str, timestamp: str, signature: str, body: bytes) -> bool:
    """Twenty signs hex HMAC-SHA256 of '<timestamp>:<json body>'."""
    if not (secret and timestamp and signature):
        return False
    expected = _hmac_hex(secret, timestamp.encode("utf-8") + b":" + body)
    return hmac.compare_digest(expected, signature.strip().lower())


def _gumroad_payload(form: dict) -> dict:
    """Shape a Gumroad Ping form into the flat JSON the route prompt expects."""
    def first(key: str) -> str:
        value = form.get(key)
        return value[0].strip() if isinstance(value, list) and value else ""

    price_raw = first("price")
    amount = price_raw
    if price_raw.isdigit():
        cents = int(price_raw)
        amount = ("$%.2f" % (cents / 100.0)) if cents < 100000 else ("$%.0f" % (cents / 100.0))
    resource = first("resource_name") or "ping"
    return {
        "event_type": "gumroad." + resource,
        "resource": resource,
        "product": first("product_name") or first("product_permalink") or "(unknown product)",
        "amount": amount or "(amount n/a)",
        "currency": first("currency") or first("currency_code") or "",
        "email": first("email") or "(no email)",
        "sale_id": first("sale_id") or first("purchase_id") or "(no id)",
        "quantity": first("quantity") or "1",
        "variants": first("variants"),
    }


def _json_response(handler: "Handler", code: int, obj: dict) -> None:
    body = json.dumps(obj).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class Handler(BaseHTTPRequestHandler):
    server_version = "public-hook-bridge/1.0"

    def do_GET(self):
        if self.path.rstrip("/") == "/healthz":
            _json_response(self, 200, {"status": "ok", "service": "public-hook-bridge"})
        else:
            _json_response(self, 404, {"status": "error", "detail": "not found"})

    def do_POST(self):
        try:
            config = _load_config()
        except (OSError, json.JSONDecodeError) as exc:
            _log("config error: %s" % exc)
            _json_response(self, 500, {"status": "error", "detail": "bridge config unavailable"})
            return
        hermes_base = str(config.get("hermes_base") or DEFAULT_HERMES)
        path = urllib.parse.urlsplit(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length > 0 else b""

        if path == "/api/hooks/twenty":
            self._handle_twenty(config, hermes_base, body)
        elif path.startswith("/api/hooks/gumroad/"):
            token = path.rsplit("/", 1)[-1]
            self._handle_gumroad(config, hermes_base, token, body)
        elif path.startswith("/api/hooks/gmail-push/"):
            token = path.rsplit("/", 1)[-1]
            self._handle_gmail_push(config, token, body)
        else:
            _json_response(self, 404, {"status": "error", "detail": "unknown hook path"})

    def _handle_twenty(self, config: dict, hermes_base: str, body: bytes) -> None:
        """Verify Twenty's signature, forward raw payload to Hermes."""
        twenty = config.get("twenty") or {}
        ok = _verify_twenty(str(twenty.get("secret") or ""),
                            self.headers.get("X-Twenty-Webhook-Timestamp") or "",
                            self.headers.get("X-Twenty-Webhook-Signature") or "", body)
        if not ok:
            _log("twenty: invalid signature (%d bytes)" % len(body))
            _json_response(self, 401, {"status": "error", "detail": "invalid signature"})
            return
        try:
            parsed = json.loads(body)
            event = (parsed or {}).get("eventName") or "?"
            if isinstance(parsed, dict) and event != "?":
                # Tag the event type so the Hermes gateway log + route filters see it.
                parsed["event_type"] = event
                body = json.dumps(parsed, ensure_ascii=False).encode("utf-8")
        except (json.JSONDecodeError, UnicodeDecodeError, AttributeError):
            event = "?"
        code, resp = _forward_to_hermes(twenty, hermes_base, body)
        _log("twenty event=%s -> hermes %s %s" % (event, code, resp[:160].decode("utf-8", "replace")))
        _json_response(self, code, {"status": "forwarded", "hermes_status": code,
                                    "event": event, "hermes": resp[:200].decode("utf-8", "replace")})

    def _handle_gumroad(self, config: dict, hermes_base: str, token: str, body: bytes) -> None:
        """Check the shared path token, normalise the form ping, forward to Hermes."""
        gumroad = config.get("gumroad") or {}
        expected = str(gumroad.get("path_token") or "")
        if not expected or not hmac.compare_digest(expected, token):
            _log("gumroad: bad path token")
            _json_response(self, 404, {"status": "error", "detail": "not found"})
            return
        try:
            form = urllib.parse.parse_qs(body.decode("utf-8"), keep_blank_values=True)
            payload = _gumroad_payload(form)
        except (UnicodeDecodeError, ValueError) as exc:
            _log("gumroad: unparseable body: %s" % exc)
            _json_response(self, 400, {"status": "error", "detail": "cannot parse body"})
            return
        out = json.dumps(payload).encode("utf-8")
        code, resp = _forward_to_hermes(gumroad, hermes_base, out)
        _log("gumroad event=%s product=%s -> hermes %s" % (payload["event_type"], payload["product"][:60], code))
        _json_response(self, code, {"status": "forwarded", "hermes_status": code,
                                    "event": payload["event_type"]})

    def _handle_gmail_push(self, config: dict, token: str, body: bytes) -> None:
        """Check the path token, hand the Pub/Sub push body to gmail_hub.py ingest.

        Google Pub/Sub cannot sign Hermes' HMAC route scheme (it authenticates
        with an OIDC bearer token instead), so the verified path token is what
        admits the push here; the hub accepts the body only if it decodes to a
        known mailbox. A 200 acknowledges the push; 5xx makes Pub/Sub retry.
        """
        gp = config.get("gmail_push") or {}
        expected = str(gp.get("path_token") or "")
        if not expected or not hmac.compare_digest(expected, token):
            _log("gmail_push: bad path token")
            _json_response(self, 404, {"status": "error", "detail": "not found"})
            return
        hub = str(gp.get("hub_script") or "")
        py = str(gp.get("python") or "/usr/bin/python3")
        if not hub:
            _log("gmail_push: hub_script missing from bridge config")
            _json_response(self, 500, {"status": "error", "detail": "hub not configured"})
            return
        try:
            proc = subprocess.run([py, hub, "ingest"], input=body,
                                  capture_output=True, timeout=120)
        except subprocess.TimeoutExpired:
            _log("gmail_push: hub ingest timed out")
            _json_response(self, 504, {"status": "error", "detail": "hub timeout"})
            return
        out = (proc.stdout or b"").decode("utf-8", "replace")[:300]
        if proc.returncode == 0:
            _log("gmail_push -> hub ok: %s" % out[:200])
            _json_response(self, 200, {"status": "ok", "hub": out[:200]})
        else:
            err = (proc.stderr or b"").decode("utf-8", "replace")[:300]
            _log("gmail_push -> hub rc=%s out=%s err=%s" % (proc.returncode, out[:160], err[:160]))
            _json_response(self, 500, {"status": "error", "detail": "hub ingest failed"})

    def log_message(self, format, *args):  # noqa: A002 - signature required by BaseHTTPRequestHandler
        """Silence per-request access logging (state goes to the bridge log)."""
        return


def main() -> int:
    host = os.environ.get("HOOK_BRIDGE_HOST", DEFAULT_HOST)
    port = int(os.environ.get("HOOK_BRIDGE_PORT", DEFAULT_PORT))
    _log("listening on %s:%s" % (host, port))
    ThreadingHTTPServer((host, port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
