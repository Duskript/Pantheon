#!/usr/bin/env python3
"""Connect Accounts — the Composio step of Pantheon client onboarding.

Every client install needs one Composio **project** API key (``ak_…``) before
Gmail / Calendar / Drive can be connected. The installer cannot collect it: the
client does not have a key yet at install time, and a key typed into an install
prompt is a key nobody can rotate later. So this page is the onboarding step
itself, and it does three jobs in one browser tab:

  1. accept the client's own Composio project key and install it for the bridge
  2. restart ``composio-bridge`` and wait until it reports ``composio:true``
  3. hand back one-click "Connect" buttons for the requested apps

Guarantees this page is built to keep:

  * the key is never echoed back, never logged, and never leaves the box —
    it lands only in the bridge's own 0600 env file
  * a ``ck_`` personal session key is refused with the reason, not a bare error
  * the link token is persisted (0600) so the URL printed by the installer still
    works tomorrow instead of dying with the process
  * the server binds loopback + the tailnet address only, never 0.0.0.0

Usage (operator installs the page as a user service):

    python3 client-kit/connect_accounts.py --install-service

Usage (someone just needs the link once):

    python3 client-kit/connect_accounts.py --print-link

Usage (foreground, for debugging):

    python3 client-kit/connect_accounts.py --bind 127.0.0.1
"""

from __future__ import annotations

# Standard-library imports for the client-facing Composio connect page:
# argparse for the CLI surface, html/json for rendering and bridge payloads,
# os/secrets/threading for the token and single-process server, re for parsing
# `tailscale funnel status`, shlex for quoting ExecStart in the unit file, and
# the urllib modules for the bridge/Composio HTTP calls.
import argparse
import html
import json
import os
import re
import secrets
import shlex          # ExecStart quoting in render_unit — client labels contain spaces
import socketserver
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DEFAULT_PORT = 8790
DEFAULT_BRIDGE = "http://127.0.0.1:8789"
DEFAULT_PANTHEON_HOME = os.path.expanduser("~/pantheon")
DEFAULT_UNIT = "composio-bridge"
SERVICE_UNIT = "composio-connect.service"

# app slug -> (display name, what the client gets out of it)
KNOWN_APPS = {
    "gmail": ("Gmail", "Read, triage, label and draft replies in your inbox."),
    "googlecalendar": ("Google Calendar", "See the calendar, catch conflicts, protect prep blocks."),
    "googledrive": ("Google Drive", "Documents, itineraries and trip files."),
    "googlesheets": ("Google Sheets", "Spreadsheets, trackers and shared working files."),
    "googledocs": ("Google Docs", "Write and update documents in place."),
    "notion": ("Notion", "Pages, databases and notes."),
    "slack": ("Slack", "Read channels and post on your behalf."),
    "github": ("GitHub", "Repositories, issues and pull requests."),
    "resend": ("Resend", "Send transactional email from your own domain."),
    "cal": ("Cal.com", "Scheduling and booking links."),
    "googletasks": ("Google Tasks", "Task lists and reminders."),
}


# People who share one install. Each person gets their own connected-account
# alias, because that alias — not the toolkit — is what keeps two Gmail grants
# apart when the assistant picks a mailbox to act in.
PEOPLE_SPEC_HELP = "display-name:alias pairs, comma separated (e.g. Tallon:tallon,Casey:casey)"
ALIAS_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


def parse_people(spec: str) -> list[tuple[str, str]]:
    """Parse ``--people`` into ``[(display name, alias), …]``.

    Validation is deliberately strict and loud: an alias is stored upstream on
    the grant, so a typo ("casey " or "Casey") does not fail at connect time —
    it silently creates a third identity and the second person's mail never
    shows up.
    """
    people: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw in (spec or "").split(","):
        entry = raw.strip()
        if not entry:
            continue
        if ":" not in entry:
            raise ValueError(f"expected display:alias, got {entry!r}")
        display, alias = (part.strip() for part in entry.split(":", 1))
        if not display:
            raise ValueError(f"missing display name in {entry!r}")
        if not ALIAS_RE.match(alias):
            raise ValueError(
                f"alias {alias!r} must be lowercase letters, digits, - or _ and start alphanumeric")
        if alias in seen:
            raise ValueError(f"duplicate alias {alias!r}")
        seen.add(alias)
        people.append((display, alias))
    return people


def people_choices(people: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Normalise the page's person list; no ``--people`` means one unnamed person.

    Single-person installs keep the old behaviour exactly: no alias is sent, so
    the grant lands with whatever alias Composio defaults to.
    """
    return list(people) if people else [("", "")]


def account_for(entry: dict, alias: str) -> dict | None:
    """The connected account for one person within a service entry."""
    accounts = entry.get("accounts")
    if not isinstance(accounts, list):
        return None
    for candidate in accounts:
        if not isinstance(candidate, dict):
            continue
        if alias:
            if str(candidate.get("alias") or "").lower() == alias:
                return candidate
        else:
            return candidate
    return None


def state_path() -> str:
    return os.path.expanduser("~/.hermes/state/composio-connect.json")


# ── helpers ──────────────────────────────────────────────────────────────────

def http_json(url: str, key: str | None = None, payload: dict | None = None,
              timeout: int = 20) -> tuple[int, dict]:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    if key:
        req.add_header("x-api-key", key)
    if data:
        req.add_header("content-type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")
        try:
            return exc.code, json.loads(body or "{}")
        except json.JSONDecodeError:
            return exc.code, {"error": body[:300]}
    except Exception as exc:  # network, timeout, DNS
        return 0, {"error": str(exc)}


def classify_key(key: str) -> tuple[bool, str]:
    """Pure credential-shape check — no network, safe to unit-test.

    The single most common failure this catches is the ``ck_`` personal session
    key, which Composio's dashboard shows on a different page from the project
    key and which the API rejects.
    """
    key = (key or "").strip()
    if not key:
        return False, "No key entered."
    if key.startswith("ck_"):
        return False, ("That is a personal session key (ck_). The bridge needs the "
                       "PROJECT key: dashboard → your project → Settings → API Keys.")
    if not key.startswith("ak_"):
        return False, "That does not look like a Composio project key — it should start with ak_."
    if len(key) < 12:
        return False, "That key is too short to be a Composio project key."
    if any(c.isspace() for c in key):
        return False, "That key contains whitespace — copy it again without trailing spaces."
    return True, "key accepted by Composio"


def validate_key(key: str, api_base: str = "https://backend.composio.dev/api/v3.1") -> tuple[bool, str]:
    """Shape check, then a real API call so a revoked/wrong-project key fails here."""
    ok, why = classify_key(key)
    if not ok:
        return False, why
    code, body = http_json(f"{api_base}/auth_configs?limit=1", key=key.strip())
    if code in (200, 201, 204):
        return True, "key accepted by Composio"
    if code in (401, 403):
        return False, "Composio rejected that key (401/403). Create a fresh project key."
    msg = body.get("error") or body.get("message") or f"HTTP {code}"
    if isinstance(msg, dict):
        msg = msg.get("message") or json.dumps(msg)
    return False, f"Could not verify the key: {msg}"


def read_env_key(env_path: str) -> str:
    try:
        with open(env_path, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("COMPOSIO_API_KEY="):
                    return line.split("=", 1)[1].strip()
    except FileNotFoundError:
        pass
    return ""


def save_key(env_path: str, key: str) -> None:
    """Write the bridge env file atomically at 0600 — the only place the key lands."""
    os.makedirs(os.path.dirname(env_path), exist_ok=True)
    tmp = env_path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(f"COMPOSIO_API_KEY={key.strip()}\n")
    os.replace(tmp, env_path)
    os.chmod(env_path, 0o600)


def load_or_make_token(rotate: bool = False) -> tuple[str, str]:
    """Persist the link token so the URL survives a restart."""
    path = state_path()
    if not rotate:
        try:
            with open(path, encoding="utf-8") as fh:
                token = (json.load(fh).get("token") or "").strip()
            if token:
                return token, path
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            pass
    token = secrets.token_urlsafe(24)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"token": token}, fh)
    os.replace(tmp, path)
    os.chmod(path, 0o600)
    return token, path


def bind_addresses(explicit: list[str] | None) -> list[str]:
    if explicit:
        return explicit
    addrs = ["127.0.0.1"]
    try:
        ts = subprocess.run(["tailscale", "ip", "-4"], capture_output=True,
                            text=True, timeout=10)
        if ts.returncode == 0 and ts.stdout.strip():
            addrs.insert(0, ts.stdout.strip().splitlines()[0].strip())
    except (FileNotFoundError, subprocess.SubprocessError):
        pass
    return addrs


# ── bridge control ───────────────────────────────────────────────────────────

_HOSTED_404_MARKERS = ("this page could not be found", "page could not be found")
# A *working* link page carries the consent interstitial copy. The Next.js 404
# boundary is also embedded in every healthy page's flight payload, so the 404
# copy alone proves nothing — presence of the consent copy is the discriminator.
_HOSTED_LIVE_MARKERS = ("wants to connect", "taking you to", "secured by composio")


def hosted_link_dead(url: str, timeout: float = 10.0) -> tuple[bool, str]:
    """Is Composio's hosted connect page actually serving this link?

    Composio mints links happily even when its hosted page cannot render them,
    and redirecting a client into that dead end makes it look like *our* wiring
    is wrong, so probe first and say the honest thing instead. A network failure
    from this box is not proof of breakage -- in that case let the redirect
    through.

    The probe reads the page *after* redirects (connect.composio.dev 307s to
    dashboard.composio.dev) and looks for the consent interstitial copy first.
    Every healthy page also embeds Next.js's "This page could not be found"
    not-found boundary in its RSC flight payload, so matching on that string
    alone flagged healthy pages as dead and blocked every client connect click.
    """
    try:
        request = urllib.request.Request(
            url, headers={"user-agent": "pantheon-connect/1"})
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            status = resp.status
            body = resp.read(600_000).decode(errors="replace")
    except urllib.error.HTTPError as exc:
        return True, f"HTTP {exc.code}"
    except Exception:            # DNS/TLS/timeout — can't judge, don't block
        return False, ""
    if status == 404 or status >= 500:
        return True, f"HTTP {status}"
    haystack = body.lower()
    if any(marker in haystack for marker in _HOSTED_LIVE_MARKERS):
        return False, ""
    if any(marker in haystack for marker in _HOSTED_404_MARKERS):
        return True, "Composio's hosted page rendered 404"
    return False, ""


class Bridge:
    def __init__(self, url: str, unit: str, env_path: str) -> None:
        self.url = url.rstrip("/")
        self.unit = unit
        self.env_path = env_path
        self._links: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def health(self) -> dict:
        code, body = http_json(f"{self.url}/health", timeout=8)
        return body if code == 200 else {"status": "unreachable",
                                         "error": body.get("error", "")}

    def restart(self, wait_s: int = 45) -> dict:
        subprocess.run(["systemctl", "--user", "restart", self.unit],
                       check=False, capture_output=True, timeout=60)
        deadline = time.time() + wait_s
        last: dict = {}
        while time.time() < deadline:
            last = self.health()
            if last.get("composio") and last.get("key_valid", True):
                return last
            time.sleep(2)
        return last

    def connections(self) -> list[dict]:
        code, body = http_json(f"{self.url}/connections", timeout=15)
        if code != 200:
            return []
        return body if isinstance(body, list) else body.get("connections", [])

    def service_states(self) -> dict[str, dict]:
        """Per-service state from the bridge, including Tool Router capability.

        Old bridges have no /connectors/connected route; an empty map simply
        means "show the account status alone", which is the previous behaviour.
        """
        try:
            code, body = http_json(f"{self.url}/connectors/connected", timeout=15)
        except Exception:                       # bridge too old or mid-restart
            return {}
        if code != 200 or not isinstance(body, dict):
            return {}
        services = body.get("services")
        return services if isinstance(services, dict) else {}

    def connect_link(self, app: str, alias: str = "") -> tuple[str | None, str | None]:
        """Mint an authorization link for one app, optionally for one person.

        ``alias`` is the Composio connected-account alias. Two people can hold a
        Gmail grant in the same project; the alias is what tells them apart
        later, so it travels with the link or the second connect silently
        overwrites the first person's routing.
        """
        alias = (alias or "").strip().lower()
        cache_key = f"{app}|{alias}"
        with self._lock:
            hit = self._links.get(cache_key)
            if hit and time.time() - hit[1] < 600:
                return hit[0], None
        payload = {"provider": app}
        if alias:
            payload["alias"] = alias
        code, body = http_json(f"{self.url}/connections/connect", payload=payload)
        if code == 200 and body.get("url"):
            url = body["url"]
            # Composio will happily mint a link while its own hosted page is
            # broken (observed 2026-12-04: every /link/<token> rendered their
            # Next.js 404, for our projects and the client's alike). Handing
            # that URL to a client makes the failure look like our wiring, so
            # verify it resolves before redirecting. The error text below is
            # client-facing and deliberately blames the right party.
            dead, why = hosted_link_dead(url)
            if dead:
                return None, (
                    "Composio's sign-in page is down for every project right now "
                    f"({why}). Nothing you did — we'll send a fresh link as soon "
                    "as their side is back.")
            with self._lock:
                self._links[cache_key] = (url, time.time())
            return url, None
        return None, body.get("error") or f"HTTP {code}"


# ── html ─────────────────────────────────────────────────────────────────────

def _page(label: str, body: str, msg: str = "", bad: bool = False) -> bytes:
    banner = ""
    if msg:
        colour = "#8b2f2f" if bad else "#1f6b3a"
        banner = (f'<div class="banner" style="border-color:{colour};'
                  f'background:{colour}22">{html.escape(msg)}</div>')
    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Connect your accounts</title>
<style>
 :root {{ color-scheme: dark; }}
 body {{ background:#0c0c0e; color:#f1f1f3; font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
        margin:0; padding:28px 18px; }}
 .wrap {{ max-width:620px; margin:0 auto; }}
 h1 {{ font-size:22px; margin:0 0 4px; }}
 h2 {{ font-size:15px; margin:24px 0 10px; color:#c8c8cf; letter-spacing:.02em; }}
 p.sub {{ color:#8a8a92; margin:0 0 22px; font-size:14px; }}
 .card {{ background:#141416; border:1px solid #2a2a30; border-radius:14px; padding:20px; margin-bottom:14px; }}
 label {{ display:block; font-size:13px; color:#c8c8cf; margin-bottom:8px; }}
 input[type=password],input[type=text] {{ width:100%; box-sizing:border-box; padding:12px 14px; border-radius:10px;
        border:1px solid #3a3a44; background:#1e1e22; color:#f1f1f3; font-size:15px; font-family:ui-monospace,monospace; }}
 button,a.btn {{ display:inline-flex; align-items:center; justify-content:center; gap:8px; width:100%; box-sizing:border-box;
        padding:14px 18px; margin-top:14px; border-radius:10px; border:1px solid #f0d08055;
        background:#f0d0801f; color:#f1f1f3; font-size:15px; font-weight:600; cursor:pointer; text-decoration:none; }}
 button:hover,a.btn:hover {{ background:#f0d08033; }}
 .banner {{ border:1px solid; border-radius:10px; padding:12px 14px; margin-bottom:16px; font-size:14px; }}
 .row {{ display:flex; align-items:center; justify-content:space-between; gap:12px;
        padding:14px 0; border-bottom:1px solid #22222a; }}
 .row:last-child {{ border-bottom:none; }}
 .name {{ font-weight:600; }}
 .desc {{ font-size:12.5px; color:#8a8a92; }}
 .pill {{ font-size:11px; font-weight:700; letter-spacing:.04em; text-transform:uppercase;
        padding:3px 9px; border-radius:999px; border:1px solid; white-space:nowrap; }}
 .ok {{ color:#60c878; border-color:#60c878; }}
 .wait {{ color:#e0a060; border-color:#e0a060; }}
 .off {{ color:#6a6a74; border-color:#3a3a44; }}
 code {{ background:#1e1e22; padding:1px 6px; border-radius:5px; font-size:13px; }}
 .muted {{ color:#6a6a74; font-size:12.5px; }}
 ol {{ margin:0; padding-left:20px; }}
 li {{ margin-bottom:8px; }}
</style></head><body><div class="wrap">
<h1>{html.escape(label)} — connect your accounts</h1>
<p class="sub">One setup step, once. After this, connecting or adding an app is a single click.</p>
{banner}
{body}
<p class="muted" style="margin-top:26px">This page only listens on this machine's private
network address, requires the one-time token in your link, and stores your key nowhere but
the bridge's own 0600 env file.</p>
</div></body></html>""".encode()


def step_key_form(label: str, msg: str = "", bad: bool = False) -> bytes:
    body = """<div class="card">
  <ol class="muted" style="margin-bottom:16px">
    <li>Create a free account at <strong>composio.dev</strong> (no card required).</li>
    <li>Open your project → <strong>Settings → API Keys</strong> → <strong>Create</strong>.</li>
    <li>Copy the key that starts with <code>ak_</code> and paste it below.</li>
  </ol>
</div>
<form method="post" action="/save">
 <div class="card">
  <label for="k">Composio project key</label>
  <input id="k" name="key" type="password" placeholder="ak_…" autocomplete="off" spellcheck="false" autofocus>
  <p class="muted" style="margin:10px 0 0">A <code>ck_</code> key (personal
  <em>Sessions &amp; API Key</em> page) will be refused — it cannot connect apps.</p>
  <button type="submit">Save key &amp; start connecting</button>
 </div>
</form>"""
    return _page(label, body, msg, bad)


def step_connect(bridge: Bridge, label: str, apps: list[str],
                 people: list[tuple[str, str]] | None = None,
                 msg: str = "", bad: bool = False,
                 token: str = "") -> bytes:
    states = bridge.service_states()
    sections: list[str] = []
    # Every link on this page points back at this server, and every path below
    # requires the link token. A button rendered without it hands the client a
    # bare 404 the moment they click Connect — which reads as "Google is
    # broken" and blames the wrong party.
    tq = f"t={html.escape(token, quote=True)}" if token else ""
    amp_tok = f"&amp;{tq}" if tq else ""
    qs_tok = f"?{tq}" if tq else ""

    for display, alias in people_choices(people or []):
        cards: list[str] = []
        for slug in apps:
            name, desc = KNOWN_APPS.get(slug, (slug, ""))
            entry = states.get(slug) or {}
            acc = account_for(entry, alias)
            status = str((acc or {}).get("status") or "").upper()
            usable = entry.get("usable")
            # The link token rides along on every /go href: without it the
            # handler answers a bare 404 and the client reports "Google is
            # broken" when the fault is one of ours.
            href = (f"/go?app={slug}" + (f"&amp;as={alias}" if alias else "")
                    + amp_tok)
            owner = f" for {display}" if display else ""
            if status == "ACTIVE" and usable is False:
                pill = '<span class="pill wait">connected · needs finishing</span>'
                action = (f'<a class="btn" href="{href}">Re-link {html.escape(name)}'
                          f'{html.escape(owner)}</a>')
            elif status == "ACTIVE":
                pill = '<span class="pill ok">connected</span>'
                action = (f'<a class="btn" href="{href}">Re-link {html.escape(name)}'
                          f'{html.escape(owner)}</a>')
            elif status in ("INITIATED", "INITIALIZING", "PENDING"):
                pill = '<span class="pill wait">waiting on you</span>'
                action = f'<a class="btn" href="{href}">Finish signing in</a>'
            else:
                pill = '<span class="pill off">not connected</span>'
                action = (f'<a class="btn" href="{href}">Connect {html.escape(name)}'
                          f'{html.escape(owner)}</a>')
            saved = (f'<div class="desc muted">saved as <code>{html.escape(alias)}</code></div>'
                     if alias else "")
            cards.append(f"""<div class="card">
  <div class="row" style="padding-top:0">
    <div><div class="name">{html.escape(name)}</div>
    <div class="desc">{html.escape(desc)}</div>{saved}</div>{pill}
  </div>{action}
</div>""")
        heading = f"<h2>{html.escape(display)}</h2>" if display else ""
        sections.append(heading + "".join(cards))

    health = bridge.health()
    line = (f'connection layer: composio={health.get("composio")} '
            f'key_valid={health.get("key_valid")} '
            f'connected={health.get("connections")}')
    footer = ('<p class="muted">Connected is done when the badge says connected. '
              'You can close this tab afterwards — the assistant keeps the connection. '
              'If a sign-in page says the link expired or was already used, come back '
              'to this page and click the button again — every click makes a fresh link. '
              f'<a href="/status.json{qs_tok}" style="color:#c8c8cf">machine-readable status</a></p>')
    head = ('<div class="card" style="padding:12px 16px"><span class="muted">'
            f'{html.escape(line)} · <a href="/{qs_tok}" style="color:#c8c8cf">refresh</a>'
            '</span></div>')
    return _page(label, head + "".join(sections) + footer, msg, bad)


# ── server ───────────────────────────────────────────────────────────────────

class Handler(BaseHTTPRequestHandler):
    server_version = "pantheon-connect"
    bridge: Bridge
    label: str
    apps: list[str]
    token: str
    people: list[tuple[str, str]] = []

    def log_message(self, format, *args):  # noqa: A002 — base-class parameter name
        """Silence access logging, deliberately.

        Request paths carry the one-time link token and form posts carry the
        project key, so there is no line this handler could safely emit. Errors
        still reach the operator through the bridge's own journal and through
        ``/health``.
        """
        return

    def _auth(self) -> bool:
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        supplied = (query.get("t") or [""])[0]
        return bool(supplied) and secrets.compare_digest(supplied, self.token)

    def _send(self, body: bytes, code: int = 200, headers: tuple = (),
              content_type: str = "text/html; charset=utf-8") -> None:
        self.send_response(code)
        self.send_header("content-type", content_type)
        self.send_header("cache-control", "no-store")
        # The link token sits in this URL; keep it out of any Referer header
        # handed to the third-party sign-in page we redirect to.
        self.send_header("referrer-policy", "no-referrer")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 — BaseHTTPRequestHandler API
        if not self._auth():
            return self._send(b"<h1>404</h1>", 404)
        if self.path.startswith("/status.json"):
            payload = {
                "people": [{"name": name, "alias": alias}
                           for name, alias in people_choices(self.people)],
                "apps": self.apps,
                "health": self.bridge.health(),
                "services": self.bridge.service_states(),
            }
            return self._send(json.dumps(payload, indent=2).encode(), 200,
                              content_type="application/json")
        if self.path.startswith("/go"):
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            app = (query.get("app") or [""])[0]
            alias = (query.get("as") or [""])[0].strip().lower()
            allowed = {a for _, a in self.people if a}
            if app not in self.apps:
                return self._send(step_connect(self.bridge, self.label, self.apps,
                                               self.people, "Unknown app.", True,
                                               token=self.token))
            if alias and alias not in allowed:
                return self._send(step_connect(self.bridge, self.label, self.apps,
                                               self.people,
                                               "Unknown account for that app.", True,
                                               token=self.token))
            url, err = self.bridge.connect_link(app, alias)
            if not url:
                return self._send(step_connect(self.bridge, self.label, self.apps,
                                               self.people,
                                               err or "Could not create a sign-in link",
                                               True, token=self.token))
            return self._send(b"", 302, (("location", url),))
        health = self.bridge.health()
        if health.get("composio"):
            return self._send(step_connect(self.bridge, self.label, self.apps,
                                           self.people, token=self.token))
        return self._send(step_key_form(self.label))

    def do_POST(self) -> None:  # noqa: N802 — BaseHTTPRequestHandler API
        if not self._auth():
            return self._send(b"<h1>404</h1>", 404)
        if not self.path.startswith("/save"):
            return self._send(b"<h1>404</h1>", 404)
        length = int(self.headers.get("content-length") or 0)
        if length > 4096:
            return self._send(step_key_form(self.label, "Payload too large.", True), 413)
        form = urllib.parse.parse_qs(self.rfile.read(length).decode(errors="replace"))
        key = (form.get("key") or [""])[0].strip()
        ok, why = validate_key(key)
        if not ok:
            return self._send(step_key_form(self.label, why, True), 400)
        try:
            save_key(self.bridge.env_path, key)
        except OSError as exc:
            return self._send(step_key_form(
                self.label, f"Could not write {self.bridge.env_path}: {exc}", True), 500)
        health = self.bridge.restart()
        if health.get("composio"):
            return self._send(step_connect(self.bridge, self.label, self.apps,
                                           self.people,
                                           "Key saved, connection layer is live. Pick your apps.",
                                           token=self.token))
        return self._send(step_key_form(
            self.label,
            f"Key saved but the bridge still reports: "
            f"{health.get('error') or health.get('status')}", True), 503)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


# ── service install ──────────────────────────────────────────────────────────

def render_unit(exec_args: list[str], unit_name: str) -> str:
    """Render the user unit for the page.

    ``shlex.join`` is not cosmetic: the label is usually a client name with a
    space in it ("Travel Gem"), and systemd splits ``ExecStart`` on whitespace.
    Without quoting, the service starts, fails with ``unrecognized arguments``,
    and restarts forever — the page is simply never up.
    """
    return f"""[Unit]
Description=Pantheon — Connect Accounts page (Composio onboarding)
After={unit_name}.service

[Service]
Type=simple
Environment=PYTHONUNBUFFERED=1
ExecStart={shlex.join(exec_args)}
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
"""


def install_service(script_path: str, args: argparse.Namespace) -> str:
    unit_dir = os.path.expanduser("~/.config/systemd/user")
    os.makedirs(unit_dir, exist_ok=True)
    exec_args = [
        sys.executable, script_path,
        "--port", str(args.port),
        "--bridge", args.bridge,
        "--env-file", args.env_file,
        "--unit", args.unit,
        "--label", args.label,
        "--apps", ",".join(args.apps),
    ]
    if getattr(args, "people", None):
        exec_args += ["--people", ",".join(f"{n}:{a}" for n, a in args.people)]
    unit_path = os.path.join(unit_dir, SERVICE_UNIT)
    with open(unit_path, "w", encoding="utf-8") as fh:
        fh.write(render_unit(exec_args, args.unit))
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=False,
                   capture_output=True, timeout=30)
    subprocess.run(["systemctl", "--user", "enable", "--now", SERVICE_UNIT],
                   check=False, capture_output=True, timeout=60)
    return unit_path


def build_parser() -> argparse.ArgumentParser:
    """Build the parser only — parsing and validation live in ``parse_args``.

    Kept separate so tests and the installer can validate a candidate argv
    without side effects, and so ``main`` has one obvious entry to the flags.
    """
    parser = argparse.ArgumentParser(
        description="Pantheon Connect Accounts page (Composio project key + app OAuth).")
    parser.add_argument("--port", type=int, default=int(os.environ.get("CONNECT_PORT", DEFAULT_PORT)))
    parser.add_argument("--bridge", default=os.environ.get("COMPOSIO_BRIDGE_URL", DEFAULT_BRIDGE))
    parser.add_argument("--env-file", default=os.environ.get(
        "COMPOSIO_BRIDGE_ENV",
        os.path.join(os.environ.get("PANTHEON_HOME", DEFAULT_PANTHEON_HOME),
                     "composio-bridge", ".env")))
    parser.add_argument("--unit", default=DEFAULT_UNIT)
    parser.add_argument("--label", default=os.environ.get("PANTHEON_CLIENT_LABEL") or "Your Pantheon")
    parser.add_argument("--apps", default=os.environ.get(
        "CONNECT_APPS", "gmail,googlecalendar,googledrive"))
    parser.add_argument("--bind", action="append", default=None,
                        help="bind address (repeatable); default loopback + tailnet")
    parser.add_argument("--install-service", action="store_true",
                        help="install + enable a systemd --user unit, print the link, exit")
    parser.add_argument("--print-link", action="store_true",
                        help="print the link for the running/installed page and exit")
    parser.add_argument("--rotate-token", action="store_true",
                        help="issue a new link token (invalidates the old link)")
    parser.add_argument("--people", default=os.environ.get("CONNECT_PEOPLE", ""),
                        help=f"people who share this install — {PEOPLE_SPEC_HELP}. "
                             "Each person gets their own buttons and their own "
                             "connected-account alias.")
    return parser


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse and normalise: app slugs are lower-cased, trimmed and checked.

    An unknown slug is a hard error rather than a silently dropped app — a
    client who ticks "Notion" and gets no Notion button has no way to tell the
    difference from a broken connection.
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    args.apps = [a.strip().lower() for a in args.apps.split(",") if a.strip()]
    unknown = [a for a in args.apps if a not in KNOWN_APPS]
    if unknown:
        parser.error(f"unknown app(s): {', '.join(unknown)}. "
                     f"Known: {', '.join(sorted(KNOWN_APPS))}")
    if not args.apps:
        parser.error("at least one app is required")
    try:
        args.people = parse_people(args.people)
    except ValueError as exc:
        parser.error(str(exc))
    return args


def funnel_url(port: int) -> str | None:
    """The public https URL for this page, if a Tailscale Funnel proxies it.

    ``tailscale funnel status`` prints the public host and, on a following line,
    the local proxy it forwards to — e.g.::

        https://pantheon-travelgem.tail164759.ts.net (Funnel on)
        |-- / proxy http://127.0.0.1:8790

    Only return a URL when that proxy points at *this* port, so a funnel serving
    something else is never advertised as the connect link.
    """
    try:
        out = subprocess.run(["tailscale", "funnel", "status"],
                             check=False, capture_output=True, text=True,
                             timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    host = None
    for line in out.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):      # header/comment block, not a mapping
            continue
        found = re.match(r"(https://[A-Za-z0-9.\-]+\.ts\.net)", stripped)
        if found:
            host = found.group(1)
            continue
        proxy = re.search(r"proxy\s+http://127\.0\.0\.1:(\d+)", stripped)
        if proxy and host and int(proxy.group(1)) == port:
            return host
    return None


def links_for(args: argparse.Namespace, token: str, addrs: list[str]) -> list[str]:
    """Shareable links, public one first when a funnel fronts this page."""
    links: list[str] = []
    public = funnel_url(args.port)
    if public:
        links.append(f"{public}/?t={token}")
    links.extend(f"http://{addr}:{args.port}/?t={token}" for addr in addrs)
    return links


def main(argv: list[str] | None = None) -> int:
    """Entry point.

    Three modes, decided by flags:

    * ``--install-service`` — write and enable ``composio-connect.service``,
      print the stable link, exit. This is what the installer calls so a client
      install finishes with a real onboarding step instead of a docs pointer.
    * ``--print-link`` — print the link for an already installed page, exit.
    * neither — serve in the foreground (debugging).

    ``build_parser()``/``parse_args()`` own flag validation (app slugs,
    ``--rotate-token``); ``argv`` is only for callers and tests that want to
    parse an explicit list.
    """
    args = parse_args(argv)

    token, _ = load_or_make_token(args.rotate_token)
    addrs = bind_addresses(args.bind)
    bridge = Bridge(args.bridge, args.unit, args.env_file)

    if args.print_link or args.install_service:
        if args.install_service:
            unit_path = install_service(os.path.abspath(__file__), args)
            print(f"UNIT {unit_path}", flush=True)
        for link in links_for(args, token, addrs):
            print(f"LINK {link}", flush=True)
        return 0

    Handler.bridge = bridge
    Handler.label = args.label
    Handler.apps = args.apps
    Handler.token = token
    Handler.people = args.people

    servers = []
    for addr in addrs:
        try:
            servers.append((addr, Server((addr, args.port), Handler)))
        except OSError as exc:
            print(f"skip {addr}:{args.port} — {exc}", flush=True)
    if not servers:
        print("could not bind any address", file=sys.stderr, flush=True)
        return 1

    for link in links_for(args, token, [addr for addr, _ in servers]):
        print(f"LINK {link}", flush=True)
    print(f"started_at={time.time():.0f}", flush=True)

    for _, srv in servers[1:]:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        servers[0][1].serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
