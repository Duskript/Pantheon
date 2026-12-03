"""Contract tests for the operator-side Composio project provisioner.

PURE UNIT TESTS — a local stub HTTP server stands in for Composio. No real API
calls, no systemd, no writes outside pytest's tmp dirs.

What these pin: the org key goes in `x-org-api-key` and nowhere else, a project
is created with `should_create_api_key` so one call yields the client's key, and
the key lands on disk at 0600 in the shape the bridge reads.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


def _load(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def prov():
    root = pathlib.Path(__file__).resolve().parents[1]
    return _load("provision_composio_project",
                 root / "client-kit" / "provision_composio_project.py")


class _Stub:
    def __init__(self, status=200, body=None):
        self.status = status
        self.body = body if body is not None else {
            "id": "proj_test123", "name": "travel-gem", "api_key": "ak_returned0123456789"}
        self.requests: list[dict] = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("content-length") or 0)
                stub.requests.append({
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": json.loads(self.rfile.read(length) or b"{}"),
                })
                payload = json.dumps(stub.body).encode()
                self.send_response(stub.status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}/api/v3.1"

    def close(self):
        self.server.shutdown()


@pytest.fixture()
def stub():
    s = _Stub()
    yield s
    s.close()


def test_creates_a_project_and_returns_the_client_key(prov, stub):
    project_id, key = prov.create_project(stub.base, "org-key-123456", "travel-gem")

    assert project_id == "proj_test123"
    assert key == "ak_returned0123456789"
    request = stub.requests[0]
    assert request["path"] == "/api/v3.1/org/owner/project/new"
    assert request["headers"]["x-org-api-key"] == "org-key-123456"
    assert "x-api-key" not in request["headers"], "a project key must never stand in for the org key"
    assert request["body"] == {"name": "travel-gem", "should_create_api_key": True}


def test_a_project_key_rejection_names_the_organization_key(prov):
    rejecting = _Stub(status=401, body={"error": {"message": "Invalid x-org-api-key"}})
    try:
        with pytest.raises(SystemExit) as exc:
            prov.create_project(rejecting.base, "ak_project_key_not_org", "travel-gem")
        assert "ORGANIZATION" in str(exc.value)
    finally:
        rejecting.close()


def test_duplicate_project_name_is_reported_not_retried(prov):
    dup = _Stub(status=409, body={"error": {"message": "exists"}})
    try:
        with pytest.raises(SystemExit) as exc:
            prov.create_project(dup.base, "org-key-123456", "travel-gem")
        assert "already exists" in str(exc.value)
        assert len(dup.requests) == 1, "must not retry a duplicate create"
    finally:
        dup.close()


def test_a_missing_ak_key_in_the_response_is_an_error(prov):
    odd = _Stub(body={"id": "proj_x", "name": "travel-gem"})
    try:
        with pytest.raises(SystemExit):
            prov.create_project(odd.base, "org-key-123456", "travel-gem")
    finally:
        odd.close()


def test_write_env_is_0600_and_one_line(prov, tmp_path):
    env = tmp_path / "client" / ".env"
    prov.write_env(str(env), "ak_written0123456789")

    assert env.read_text() == "COMPOSIO_API_KEY=ak_written0123456789\n"
    assert oct(env.stat().st_mode)[-3:] == "600"
    assert sorted(p.name for p in env.parent.iterdir()) == [".env"]


def test_name_is_slugified(prov):
    assert prov.slugify("Travel Gem!") == "travel-gem"
    assert prov.slugify("  Travel   Gem  ") == "travel-gem"


def test_missing_org_key_explains_where_to_get_it(prov, monkeypatch):
    monkeypatch.delenv("COMPOSIO_ORG_API_KEY", raising=False)
    with pytest.raises(SystemExit) as exc:
        prov.read_org_key("COMPOSIO_ORG_API_KEY")
    assert "Settings -> Organization" in str(exc.value)


def test_main_end_to_end_writes_the_env_file(prov, stub, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("COMPOSIO_ORG_API_KEY", "org-key-123456")
    env = tmp_path / ".env"
    code = prov.main(["--name", "Travel Gem", "--api-base", stub.base,
                      "--write-env", str(env)])

    assert code == 0
    assert env.read_text() == "COMPOSIO_API_KEY=ak_returned0123456789\n"
    out = capsys.readouterr().out
    assert "WROTE" in out
    assert "ak_returned0123456789" not in out, "the full key must not be echoed into logs"
    assert stub.requests[0]["body"]["name"] == "travel-gem"


def test_dry_run_sends_nothing(prov, capsys):
    code = prov.main(["--name", "travel-gem", "--dry-run",
                      "--api-base", "http://127.0.0.1:9/api/v3.1"])
    assert code == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["body"] == {"name": "travel-gem", "should_create_api_key": True}
    assert printed["headers"]["x-org-api-key"] == "<COMPOSIO_ORG_API_KEY>"
