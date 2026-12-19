#!/usr/bin/env python3
"""Cal.com booking webhook receiver → Twenty intake (booking_intake.apply_booking).

Listens on the Tailscale interface only (100.115.50.41:8095). Cal.com on relay-7
posts its BOOKING_CREATED / RESCHEDULED / CANCELLED webhooks here; nothing about
this surface is public.

    POST /calcom   Cal.com webhook envelope -> Twenty, then a photon push
    GET  /healthz  liveness
"""
import json
import os
import subprocess
import sys
import traceback
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from booking_intake import apply_booking, extract  # noqa: E402
from twenty_client import Twenty  # noqa: E402

BIND = os.environ.get("BOOKING_WEBHOOK_BIND", "100.115.50.41")
PORT = int(os.environ.get("BOOKING_WEBHOOK_PORT", "8095"))
LOG = os.path.expanduser("~/.hermes/booking-webhook.log")
# Dead-letter: if intake fails we still answer 200 (Cal.com must not retry into
# duplicates) so the payload has to survive somewhere for replay:
#   python3 booking_intake.py --replay-deadletter
DEADLETTER = os.path.expanduser("~/.hermes/booking-webhook-deadletter.jsonl")
# Booking push: one iMessage via `hermes send -t photon` after a successful intake.
HERMES_BIN = os.path.expanduser("~/.local/bin/hermes")
NOTIFY_TARGET = "photon"


def _deadletter(payload, error: str) -> None:
    """Append a failed webhook payload + error to the JSONL for later replay."""
    try:
        with open(DEADLETTER, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "error": error[:500],
                "payload": payload,
            }) + "\n")
    except Exception:
        pass


def _log(line: str) -> None:
    try:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write("%s %s\n" % (datetime.now(timezone.utc).isoformat(timespec="seconds"), line))
    except Exception:
        pass


def _notify(payload: dict, out: dict) -> None:
    """Push one iMessage after a successful booking intake (best effort only)."""
    try:
        b = extract(payload)
    except Exception as exc:  # never let a notification break intake
        _log("notify: extract failed: %s" % exc)
        return
    kind = str(out.get("kind") or "created")
    label = {"created": "New booking", "rescheduled": "Booking rescheduled",
             "cancelled": "Booking cancelled"}.get(kind, "Booking")
    when = str(b.get("start") or "").strip()
    who = b.get("name") or "?"
    email = b.get("email") or "?"
    etype = b.get("type") or "call"
    msg = "📅 Cal.com %s — %s <%s>\n%s @ %s%s" % (
        label, who, email, etype, when or "(no time)",
        ("\nsrc=%s" % b["src"]) if b.get("src") else "",
    )
    try:
        proc = subprocess.run(
            [HERMES_BIN, "send", "-t", NOTIFY_TARGET, "--", msg],
            capture_output=True, text=True, timeout=30,
        )
        if proc.returncode != 0:
            _log("notify: hermes send failed rc=%s %s" % (proc.returncode, (proc.stderr or "")[:200]))
        else:
            _log("notify: sent to %s" % NOTIFY_TARGET)
    except Exception as exc:
        _log("notify: hermes send error: %s" % exc)


class Handler(BaseHTTPRequestHandler):
    server_version = "booking-webhook/1.0"

    def _json(self, code: int, obj) -> None:
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.rstrip("/") == "/healthz":
            self._json(200, {"ok": True, "service": "booking-webhook"})
        else:
            self._json(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        if not self.path.startswith("/calcom"):
            self._json(404, {"ok": False, "error": "not found"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        raw_body = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw_body or b"{}")
        except Exception:
            self._json(400, {"ok": False, "error": "invalid json"})
            return
        try:
            out = apply_booking(Twenty(), payload)
        except Exception as exc:  # never 500 back to Cal.com; log the traceback
            _log("ERROR %s: %s\n%s" % (type(exc).__name__, exc, traceback.format_exc()))
            # Failed intake still answers 200 (a non-2xx would make Cal.com retry
            # into duplicate notes), so the payload is kept in the dead-letter for
            # replay: `python3 booking_intake.py --replay-deadletter`.
            _deadletter(payload, "%s: %s" % (type(exc).__name__, exc))
            self._json(200, {"ok": False, "error": str(exc)[:300]})
            return
        if not isinstance(out, dict) or not out.get("ok"):
            _deadletter(payload, str((out or {}).get("error") if isinstance(out, dict) else out)[:300])
        else:
            _notify(payload, out)
        _log("POST /calcom -> %s" % json.dumps(out)[:600])
        self._json(200, out)

    def log_message(self, format, *args):  # noqa: A002 - signature required by BaseHTTPRequestHandler
        pass


if __name__ == "__main__":
    _log("listening on %s:%s" % (BIND, PORT))
    ThreadingHTTPServer((BIND, PORT), Handler).serve_forever()
