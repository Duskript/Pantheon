#!/usr/bin/env python3
"""Thin REST client for the self-hosted Twenty CRM on the Pantheon box.

Why a hand-rolled client instead of the community plugin: this instance is
workspace-scoped and we only need a handful of operations (find-or-create
company, find-or-create person, opportunity, note, task). Zero dependencies
keeps it runnable from cron, from a systemd unit, and from inside an agent
turn without an install step.

Credentials resolve from the environment first, then `~/.hermes/.env`:
    TWENTY_BASE_URL   default http://100.115.50.41:3020
    TWENTY_API_KEY    required, `Authorization: Bearer <key>`

REST shapes follow Twenty's per-workspace API: `/rest/{objects}` with
`?filter=field[op]:"value"`, batch writes at `/rest/batch/{objects}`.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ENV_PATHS = (Path.home() / ".hermes" / ".env",)
DEFAULT_BASE = "http://100.115.50.41:3020"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) hermes-twenty-client/1.0"


class TwentyError(RuntimeError):
    """Any non-retryable failure talking to Twenty."""


def _first_list(data: object) -> list[dict]:
    """REST list payloads nest rows under the plural object name.

    Verified against v2.68.1: `GET /rest/people` returns
    `{"data": {"people": [...], "totalCount": n}}`. Older shapes return a bare
    list, so both are accepted.
    """
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if isinstance(data, dict):
        for value in data.values():
            if isinstance(value, list):
                return [row for row in value if isinstance(row, dict)]
    return []


def _first_record(data: object) -> dict:
    """REST write payloads nest the record under the mutation name.

    Verified against v2.68.1: `POST /rest/companies` returns
    `{"data": {"createCompany": {...}}}`. A bare record is also accepted.
    """
    if isinstance(data, dict):
        if isinstance(data.get("id"), str):
            return data
        for value in data.values():
            if isinstance(value, dict) and isinstance(value.get("id"), str):
                return value
        return data
    return {}


def load_env(paths: tuple[Path, ...] = ENV_PATHS) -> None:
    """Populate os.environ from Hermes env files without clobbering real env."""
    for path in paths:
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


class Twenty:
    def __init__(self, base: str | None = None, key: str | None = None) -> None:
        load_env()
        self.base = (base or os.environ.get("TWENTY_BASE_URL") or DEFAULT_BASE).rstrip("/")
        self.key = key or os.environ.get("TWENTY_API_KEY") or ""
        if not self.key:
            raise TwentyError("TWENTY_API_KEY is not set (env or ~/.hermes/.env)")

    # ---- transport -----------------------------------------------------
    def request(
        self,
        method: str,
        path: str,
        params: dict | None = None,
        body: dict | list | None = None,
        retries: int = 2,
        timeout: int = 30,
    ) -> dict:
        url = f"{self.base}{path}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {
            "Authorization": f"Bearer {self.key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        last_error = "unknown"
        for attempt in range(retries + 1):
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    raw = resp.read().decode("utf-8", errors="ignore")
                    return json.loads(raw) if raw.strip() else {}
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="ignore")
                last_error = f"{method} {path} -> HTTP {exc.code}: {detail[:600]}"
                if exc.code == 429 and attempt < retries:
                    time.sleep(2 * (attempt + 1))
                    continue
                raise TwentyError(last_error) from exc
            except urllib.error.URLError as exc:
                last_error = f"{method} {path} -> network error: {exc}"
                if attempt < retries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise TwentyError(last_error) from exc
        raise TwentyError(last_error)

    # ---- generic object helpers ---------------------------------------
    def list_objects(self, obj: str, params: dict | None = None) -> list[dict]:
        """Rows for `obj`, tolerating both nested and bare list payloads."""
        payload = self.request("GET", f"/rest/{obj}", params=params or {})
        return _first_list(payload.get("data"))

    def create(self, obj: str, data: dict) -> dict:
        """Create one record and return the unwrapped record."""
        payload = self.request("POST", f"/rest/{obj}", body=data)
        return _first_record(payload.get("data"))

    def update(self, obj: str, record_id: str, data: dict) -> dict:
        """Patch one record and return the unwrapped record."""
        payload = self.request("PATCH", f"/rest/{obj}/{record_id}", body=data)
        return _first_record(payload.get("data"))

    def first(self, obj: str, field: str, value: str, fields: str | None = None) -> dict | None:
        if not value:
            return None
        params = {"filter": f'{field}[eq]:"{value}"', "limit": 1}
        if fields:
            params["fields"] = fields
        rows = self.list_objects(obj, params)
        return rows[0] if rows else None

    # ---- domain helpers ------------------------------------------------
    def find_company(self, name: str | None, domain: str | None) -> dict | None:
        if domain:
            hit = self.first("companies", "domainName.primaryLinkUrl", _as_url(domain))
            if hit:
                return hit
            hit = self.first("companies", "domainName.primaryLinkUrl", domain)
            if hit:
                return hit
        if name:
            return self.first("companies", "name", name)
        return None

    def find_person(self, email: str | None, phone: str | None) -> dict | None:
        if email:
            hit = self.first("people", "emails.primaryEmail", email)
            if hit:
                return hit
        if phone:
            return self.first("people", "phones.primaryPhoneNumber", phone)
        return None

    def metadata_objects(self) -> list[dict]:
        payload = self.request("GET", "/rest/metadata/objects")
        return payload.get("data") or payload.get("objects") or []

    def metadata_fields(self, object_name: str) -> list[dict]:
        payload = self.request("GET", "/rest/metadata/fields", params={"objectName": object_name})
        return payload.get("data") or payload.get("fields") or []


def _as_url(domain: str) -> str:
    domain = domain.strip()
    if "://" in domain:
        return domain.rstrip("/")
    return f"https://{domain.strip('/')}"


def main() -> int:
    """`python3 twenty_client.py check` prints connectivity and object names."""
    action = sys.argv[1] if len(sys.argv) > 1 else "check"
    try:
        client = Twenty()
        if action == "check":
            objects = client.metadata_objects()
            names = sorted(
                name for name in (obj.get("nameSingular") for obj in objects) if name
            )
            print(json.dumps({"base": client.base, "objects": names[:40]}, indent=2))
            return 0
        if action == "fields":
            target = sys.argv[2]
            fields = client.metadata_fields(target)
            print(json.dumps([field.get("name") for field in fields], indent=2))
            return 0
        print(f"unknown action: {action}", file=sys.stderr)
        return 2
    except TwentyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
