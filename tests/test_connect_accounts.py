"""Contract tests for the Connect Accounts page (Composio onboarding step).

PURE UNIT TESTS — no Composio API calls, no systemd, no writes outside pytest's
tmp dirs.

Why these exist: the Composio step failed silently for a real client install.
The bridge started, reported ``composio:false``, and the only next step was a
docs pointer — so "connect Gmail and Calendar" never happened. These tests pin
the three behaviours the onboarding page must never lose:

  * a ``ck_`` personal key is refused *with the reason*, before any write
  * the key lands only in the bridge's env file, mode 0600, one line
  * the link is token-gated, and the token is stable across restarts so the URL
    the installer prints still works the next day
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import re
import shlex
import threading
import urllib.error
import urllib.request

import pytest


def _load(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def ca():
    root = pathlib.Path(__file__).resolve().parents[1]
    return _load("connect_accounts", root / "client-kit" / "connect_accounts.py")


# ── credential shape, before any network call ────────────────────────────────

def test_ck_personal_session_key_is_refused_with_the_reason(ca):
    ok, why = ca.classify_key("ck_live_abc123def456")
    assert ok is False
    assert "ck_" in why and "PROJECT" in why.upper()


@pytest.mark.parametrize("bad", ["", "   ", "sk_live_abc123", "ak_", "ak_short", "ak_has space in it"])
def test_junk_keys_are_refused(ca, bad):
    ok, _ = ca.classify_key(bad)
    assert ok is False


def test_a_project_key_shape_is_accepted(ca):
    ok, why = ca.classify_key("ak_" + "a1b2c3d4e5f6g7h8")
    assert ok is True
    assert "accepted" in why


# ── the key lands in exactly one place, at 0600 ───────────────────────────────

def test_save_key_writes_one_line_at_0600_and_round_trips(ca, tmp_path):
    env = tmp_path / "composio-bridge" / ".env"
    ca.save_key(str(env), "ak_testkey0123456789")

    assert env.read_text() == "COMPOSIO_API_KEY=ak_testkey0123456789\n"
    assert oct(env.stat().st_mode)[-3:] == "600"
    assert ca.read_env_key(str(env)) == "ak_testkey0123456789"


def test_save_key_is_atomic_and_leaves_no_temp_file(ca, tmp_path):
    env = tmp_path / ".env"
    ca.save_key(str(env), "ak_first0123456789")
    ca.save_key(str(env), "ak_second0123456789")

    assert sorted(p.name for p in tmp_path.iterdir()) == [".env"]
    assert ca.read_env_key(str(env)) == "ak_second0123456789"


# ── the link is gated, and the token survives a restart ──────────────────────

def test_token_is_stable_across_restarts_and_rotatable(ca, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    first, path = ca.load_or_make_token()
    again, _ = ca.load_or_make_token()
    rotated, _ = ca.load_or_make_token(rotate=True)

    assert first == again, "a restart must not invalidate the link the installer printed"
    assert rotated and rotated != first
    assert oct(pathlib.Path(path).stat().st_mode)[-3:] == "600"
    assert json.loads(pathlib.Path(path).read_text())["token"] == rotated


def _serve(ca, tmp_path, token="test-token", apps=("gmail", "googlecalendar")):
    ca.Handler.bridge = ca.Bridge("http://127.0.0.1:9", "composio-bridge", str(tmp_path / ".env"))
    ca.Handler.label = "Test Client"
    ca.Handler.apps = list(apps)
    ca.Handler.token = token
    server = ca.Server(("127.0.0.1", 0), ca.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def test_page_is_refused_without_the_token(ca, tmp_path):
    server, base = _serve(ca, tmp_path)
    try:
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(f"{base}/", timeout=5)
        assert exc.value.code == 404
    finally:
        server.shutdown()


def test_page_renders_the_key_step_with_the_token(ca, tmp_path):
    server, base = _serve(ca, tmp_path)
    try:
        with urllib.request.urlopen(f"{base}/?t=test-token", timeout=5) as resp:
            body = resp.read().decode()
        assert resp.status == 200
        assert "Test Client — connect your accounts" in body
        assert "Composio project key" in body
        assert "Settings → API Keys" in body
    finally:
        server.shutdown()


def test_bad_key_post_never_writes_the_env_file(ca, tmp_path):
    env = tmp_path / ".env"
    server, base = _serve(ca, tmp_path)
    try:
        request = urllib.request.Request(
            f"{base}/save?t=test-token",
            data=b"key=ck_personal_session_key",
            method="POST")
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(request, timeout=5)
        assert exc.value.code == 400
        assert not env.exists(), "a refused key must not reach disk"
    finally:
        server.shutdown()


# ── configuration surface ────────────────────────────────────────────────────

def test_service_unit_quotes_a_client_label_with_a_space(ca):
    """systemd splits ExecStart on whitespace; an unquoted label kills the unit.

    This is the exact failure dogfooding caught: `--label Travel Gem` became two
    arguments, the service exited 2, and the client's page never came up.
    """
    unit = ca.render_unit(
        ["/usr/bin/python3", "/home/client/.local/bin/connect_accounts.py",
         "--label", "Travel Gem", "--apps", "gmail,googlecalendar"],
        "composio-bridge")
    exec_line = next(line for line in unit.splitlines() if line.startswith("ExecStart="))
    argv = shlex.split(exec_line.split("=", 1)[1])
    assert argv[-2:] == ["--label", "Travel Gem"] or "Travel Gem" in argv
    assert argv[argv.index("--label") + 1] == "Travel Gem"
    assert "After=composio-bridge.service" in unit
    assert "Restart=on-failure" in unit


def test_unknown_app_is_a_parser_error(ca):
    with pytest.raises(SystemExit):
        ca.parse_args(["--apps", "gmail,myunknownapp"])


def test_apps_and_label_come_from_flags(ca, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    args = ca.parse_args([
        "--apps", "gmail, googleCalendar ,notion",
        "--label", "Travel Gem", "--print-link", "--bind", "127.0.0.1"])
    assert args.apps == ["gmail", "googlecalendar", "notion"]
    assert args.label == "Travel Gem"
    assert args.print_link is True


# ── two people on one install (Tallon + Casey, 2026-12-06) ───────────────────
# The alias is stored upstream on the grant: if it is wrong or duplicated the
# second person's mailbox silently never appears, so it is validated here.

class _FakeBridge:
    """Minimal stand-in for the bridge: no HTTP, no Composio."""

    def health(self):
        return {"composio": True, "key_valid": True, "connections": 1}

    def service_states(self):
        return {
            "gmail": {"usable": True, "accounts": [
                {"id": "ca_1", "alias": "tallon", "status": "ACTIVE"},
                {"id": "ca_2", "alias": "casey", "status": "INITIATED"},
            ]},
            "googlecalendar": {"usable": True, "accounts": []},
            "notion": {"usable": False, "accounts": [
                {"id": "ca_3", "alias": "casey", "status": "ACTIVE"},
            ]},
        }


def test_two_people_render_two_sets_of_buttons(ca):
    body = ca.step_connect(_FakeBridge(), "Tallon", ["gmail", "notion"],
                           [("Tallon", "tallon"), ("Casey", "casey")]).decode()
    assert "<h2>Tallon</h2>" in body and "<h2>Casey</h2>" in body
    assert "as=tallon" in body and "as=casey" in body
    # Tallon's Gmail is live, Casey's is mid-flight, Casey's Notion is live.
    assert body.count("connected</span>") == 2
    assert "waiting on you" in body
    assert body.count('class="btn"') == 4


def test_one_person_keeps_the_single_account_behaviour(ca):
    """No --people must not start sending an alias nobody chose."""
    body = ca.step_connect(_FakeBridge(), "Solo", ["gmail"], []).decode()
    assert "as=" not in body
    assert "/go?app=gmail" in body


def test_every_self_link_carries_the_token(ca):
    """Clicking a button must never land on a bare 404.

    The handler requires the link token on *every* path, so a rendered href
    without it answers ``<h1>404</h1>``. A client reads that as "Gmail is
    broken" and the bug gets chased upstream — which is exactly what happened
    on 2026-12-04, when the reported Google outage was this page 404ing its
    own Connect button.
    """
    body = ca.step_connect(_FakeBridge(), "Solo", ["gmail", "googlecalendar"],
                           [], token="TOK123").decode()
    assert "/go?app=gmail&amp;t=TOK123" in body
    assert "/status.json?t=TOK123" in body
    assert 'href="/?t=TOK123"' in body
    self_links = [h for h in re.findall(r'href="([^"]+)"', body)
                  if h.startswith("/")]
    assert self_links, "expected at least one self link"
    missing = [h for h in self_links if "t=TOK123" not in h]
    assert not missing, f"self links without the token 404 the client: {missing}"


def test_people_spec_parses_and_validates(ca):
    assert ca.parse_people("Tallon:tallon, Casey:casey") == [
        ("Tallon", "tallon"), ("Casey", "casey")]
    assert ca.parse_people("") == []
    for bad in ("Tallon", "Tallon:", ":tallon", "Tallon:Tallon",
                "Tallon:tallon,Casey:tallon", "Tallon:ta llon"):
        with pytest.raises(ValueError):
            ca.parse_people(bad)


def test_people_flag_reaches_the_parsed_args(ca):
    args = ca.parse_args(["--apps", "gmail,googlecalendar,notion",
                          "--people", "Tallon:tallon,Casey:casey",
                          "--print-link", "--bind", "127.0.0.1"])
    assert args.people == [("Tallon", "tallon"), ("Casey", "casey")]


def test_connect_link_carries_the_alias(ca, monkeypatch):
    """The alias must reach the bridge payload, or the second grant overwrites."""
    sent = {}

    def fake_http(url, key=None, payload=None, timeout=20):
        sent.update(payload or {})
        return 200, {"url": "https://composio.example/auth/abc", "id": "ca_x"}

    monkeypatch.setattr(ca, "http_json", fake_http)
    monkeypatch.setattr(ca, "hosted_link_dead", lambda url, timeout=10: (False, ""))
    bridge = ca.Bridge("http://127.0.0.1:9", "composio-bridge", "/tmp/none")
    url, err = bridge.connect_link("gmail", "Casey")
    assert err is None and url
    assert sent == {"provider": "gmail", "alias": "casey"}
