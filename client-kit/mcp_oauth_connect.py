#!/usr/bin/env python3
"""Connect an OAuth-protected remote MCP server on a *headless* box.

Hermes' built-in MCP OAuth client runs its callback listener on `127.0.0.1` inside
the Hermes process. On a client VPS that address is the *server's* loopback, so the
user's browser can never deliver the authorization code — the flow times out with no
explanation. This script does the same dance with a callback the user can actually
reach (the box's tailnet address), then writes the result into the exact files
Hermes' token storage reads, so the gateway picks the session up without a browser.

It is server-agnostic: give it a well-known metadata URL and a server name.

    python3 client-kit/mcp_oauth_connect.py \\
        --server fora \\
        --well-known https://api.fora.travel/.well-known/oauth-authorization-server \\
        --bind 100.84.48.74 --port 8791

Files written into `$HERMES_HOME/mcp-tokens/` (0600), matching Hermes:
    <server>.json         tokens   {access_token, token_type, refresh_token, expires_at, scope}
    <server>.client.json  client   {client_id, redirect_uris, ...}
    <server>.meta.json    metadata {issuer, authorization_endpoint, token_endpoint, ...}

Nothing is written until the code exchange succeeds.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def make_pkce() -> tuple[str, str]:
    """Return (verifier, S256 challenge) per RFC 7636."""
    verifier = b64url(secrets.token_bytes(48))
    challenge = b64url(hashlib.sha256(verifier.encode()).digest())
    return verifier, challenge


def http_json(url: str, payload: dict | None = None,
              headers: dict | None = None, timeout: int = 30) -> tuple[int, dict]:
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    if data:
        request.add_header("content-type", "application/json")
    for name, value in (headers or {}).items():
        request.add_header(name, value)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            body = resp.read().decode(errors="replace")
            try:
                return resp.status, json.loads(body or "{}")
            except json.JSONDecodeError:
                return resp.status, {"raw": body[:400]}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")
        try:
            return exc.code, json.loads(body or "{}")
        except json.JSONDecodeError:
            return exc.code, {"raw": body[:400]}
    except Exception as exc:  # network, DNS, timeout
        return 0, {"error": str(exc)}


def post_form(url: str, fields: dict, timeout: int = 30) -> tuple[int, dict]:
    data = urllib.parse.urlencode(fields).encode()
    request = urllib.request.Request(url, data=data, method="POST")
    request.add_header("content-type", "application/x-www-form-urlencoded")
    request.add_header("accept", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            body = resp.read().decode(errors="replace")
            try:
                return resp.status, json.loads(body or "{}")
            except json.JSONDecodeError:
                return resp.status, {"raw": body[:400]}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")
        try:
            return exc.code, json.loads(body or "{}")
        except json.JSONDecodeError:
            return exc.code, {"raw": body[:400]}
    except Exception as exc:
        return 0, {"error": str(exc)}


def discover(well_known: str) -> dict:
    status, meta = http_json(well_known)
    if status != 200 or "authorization_endpoint" not in meta:
        raise SystemExit(f"could not read OAuth metadata from {well_known}: HTTP {status} {meta}")
    for field in ("authorization_endpoint", "token_endpoint"):
        if not meta.get(field):
            raise SystemExit(f"metadata from {well_known} is missing {field}")
    return meta


def register_client(meta: dict, client_name: str, redirect_uri: str) -> dict:
    endpoint = meta.get("registration_endpoint")
    if not endpoint:
        raise SystemExit("this server does not support dynamic client registration; "
                         "pass --client-id from a manually registered app")
    status, body = http_json(endpoint, {
        "client_name": client_name,
        "redirect_uris": [redirect_uri],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    })
    if status not in (200, 201) or not body.get("client_id"):
        raise SystemExit(f"client registration failed: HTTP {status} {json.dumps(body)[:300]}")
    return body


def authorize_url(meta: dict, client_id: str, redirect_uri: str,
                  challenge: str, state: str, scope: str = "") -> str:
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
    }
    if scope:
        params["scope"] = scope
    return f"{meta['authorization_endpoint']}?{urllib.parse.urlencode(params)}"


def token_record(body: dict, previous: dict | None = None) -> dict:
    """Shape the exchange response the way Hermes' token storage expects."""
    record = {
        "access_token": body.get("access_token", ""),
        "token_type": body.get("token_type", "Bearer"),
        "scope": body.get("scope") or (previous or {}).get("scope") or "",
    }
    if body.get("refresh_token"):
        record["refresh_token"] = body["refresh_token"]
    elif previous and previous.get("refresh_token"):
        record["refresh_token"] = previous["refresh_token"]
    expires_in = body.get("expires_in")
    if isinstance(expires_in, (int, float)):
        record["expires_at"] = int(time.time() + expires_in)
        record["expires_in"] = int(expires_in)
    return record


def write_private(path: str, payload: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=1)
    os.replace(tmp, path)
    os.chmod(path, 0o600)


class CallbackHandler(BaseHTTPRequestHandler):
    server_version = "mcp-oauth"
    result: dict = {}
    done: threading.Event

    def log_message(self, format, *args):  # noqa: A002 — base-class signature
        return  # auth codes must never reach a log

    def do_GET(self):  # noqa: N802
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        code = (query.get("code") or [""])[0]
        state = (query.get("state") or [""])[0]
        error = (query.get("error") or [""])[0]
        if error:
            CallbackHandler.result = {"error": error,
                                      "detail": (query.get("error_description") or [""])[0]}
        else:
            CallbackHandler.result = {"code": code, "state": state}
        CallbackHandler.done.set()
        body = (b"<html><body style='font-family:sans-serif;padding:40px'>"
                b"<h2>Connected</h2><p>You can close this tab and go back to the chat.</p>"
                b"</body></html>")
        self.send_response(200)
        self.send_header("content-type", "text/html; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="OAuth-connect a remote MCP server on a headless box.")
    parser.add_argument("--server", required=True, help="token file name, e.g. fora")
    parser.add_argument("--well-known", required=True,
                        help="OAuth authorization-server metadata URL")
    parser.add_argument("--mcp-url", default="",
                        help="MCP endpoint, used for the post-auth tool check")
    parser.add_argument("--bind", default="127.0.0.1", help="callback bind address")
    parser.add_argument("--port", type=int, default=8791)
    parser.add_argument("--callback-path", default="/oauth/callback")
    parser.add_argument("--client-name", default="Pantheon")
    parser.add_argument("--client-id", default="", help="skip DCR with a pre-registered client")
    parser.add_argument("--scope", default="")
    parser.add_argument("--token-dir", default="",
                        help="default: $HERMES_HOME/mcp-tokens")
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--state-file", default="",
                        help="where to keep the PKCE verifier/state between runs")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    hermes_home = os.environ.get("HERMES_HOME") or os.path.expanduser("~/.hermes")
    token_dir = args.token_dir or os.path.join(hermes_home, "mcp-tokens")
    state_file = args.state_file or os.path.join(
        os.path.dirname(token_dir), "oauth-pending", f"{args.server}.json")

    meta = discover(args.well_known)
    redirect_uri = f"http://{args.bind}:{args.port}{args.callback_path}"

    verifier, challenge = make_pkce()
    state = secrets.token_urlsafe(24)
    client_id = args.client_id
    client_info = {"client_id": client_id} if client_id else {}
    if not client_id:
        client_info = register_client(meta, args.client_name, redirect_uri)
        client_id = client_info["client_id"]

    write_private(state_file, {"state": state, "verifier": verifier,
                               "redirect_uri": redirect_uri, "client_id": client_id})

    url = authorize_url(meta, client_id, redirect_uri, challenge, state, args.scope)
    print(f"AUTHORIZE {url}", flush=True)

    CallbackHandler.done = threading.Event()
    CallbackHandler.result = {}
    server = ThreadingHTTPServer((args.bind, args.port), CallbackHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"LISTEN {redirect_uri}", flush=True)

    if not CallbackHandler.done.wait(args.timeout):
        server.shutdown()
        raise SystemExit("timed out waiting for the browser callback — link still valid, re-run to retry")

    server.shutdown()
    result = CallbackHandler.result
    if result.get("error"):
        raise SystemExit(f"authorization failed: {result['error']} {result.get('detail', '')}")
    if result.get("state") != state:
        raise SystemExit("state mismatch — refusing the callback (possible CSRF)")

    status, body = post_form(meta["token_endpoint"], {
        "grant_type": "authorization_code",
        "code": result["code"],
        "redirect_uri": redirect_uri,
        "client_id": client_id,
        "code_verifier": verifier,
    })
    if status not in (200, 201) or not body.get("access_token"):
        raise SystemExit(f"token exchange failed: HTTP {status} {json.dumps(body)[:300]}")

    tokens = token_record(body)
    write_private(os.path.join(token_dir, f"{args.server}.json"), tokens)
    write_private(os.path.join(token_dir, f"{args.server}.client.json"),
                  {**client_info, "redirect_uris": [redirect_uri]})
    write_private(os.path.join(token_dir, f"{args.server}.meta.json"), meta)
    try:
        os.remove(state_file)
    except OSError:
        pass

    print(f"TOKENS {os.path.join(token_dir, args.server)}.json "
          f"expires_at={tokens.get('expires_at')}", flush=True)

    if args.mcp_url:
        status, body = http_json(args.mcp_url, {
            "jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            headers={"authorization": f"Bearer {tokens['access_token']}",
                     "accept": "application/json, text/event-stream"})
        tools = ((body or {}).get("result") or {}).get("tools") or []
        print(f"VERIFY http={status} tools={len(tools)}", flush=True)
        if tools:
            print("TOOL_SAMPLE " + ", ".join(t.get("name", "?") for t in tools[:12]), flush=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
