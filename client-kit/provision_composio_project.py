#!/usr/bin/env python3
"""Provision a dedicated Composio project for one client.

Composio's own guidance for agencies is one project per client: projects scope
API keys, connected accounts, auth configs and webhooks, so a client's OAuth
grants cannot see or touch another client's. That is the shape Pantheon ships:

    operator org key  →  creates `travel-gem`  →  returns one `ak_…` key
    the ak_ key       →  lives only on that client's box (0600)
    the org key       →  NEVER leaves operator infrastructure

Run this on an operator machine, then hand the resulting key to the installer
(`COMPOSIO_API_KEY=ak_… bash install/install-pantheon.sh --client …`) or write it
straight into a client's bridge env with ``--write-env``.

Requires `COMPOSIO_ORG_API_KEY` (dashboard → Settings → Organization → API key).
Project management is the one Composio surface that uses `x-org-api-key`; every
other call uses the project key.

Usage:
    export COMPOSIO_ORG_API_KEY=...            # operator box only
    python3 client-kit/provision_composio_project.py --name travel-gem
    python3 client-kit/provision_composio_project.py --name travel-gem --write-env ~/out/travel-gem.env
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request

DEFAULT_API_BASE = "https://backend.composio.dev/api/v3.1"
ORG_KEY_ENV = "COMPOSIO_ORG_API_KEY"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", (value or "").strip().lower()).strip("-")
    return re.sub(r"-{2,}", "-", slug)[:63]


def api(url: str, org_key: str, payload: dict | None = None,
        timeout: int = 30) -> tuple[int, dict]:
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data=data,
                                     method="POST" if data else "GET")
    request.add_header("x-org-api-key", org_key)
    if data:
        request.add_header("content-type", "application/json")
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


def read_org_key(env_name: str) -> str:
    key = (os.environ.get(env_name) or "").strip()
    if not key:
        raise SystemExit(
            f"{env_name} is not set.\n"
            "Get it from the Composio dashboard: Settings -> Organization -> API key.\n"
            "Set it in the operator shell only — never on a client box:\n"
            f"  export {env_name}=...   # then re-run this command"
        )
    if len(key) < 12 or any(c.isspace() for c in key):
        raise SystemExit(f"{env_name} does not look like an API key (whitespace or too short).")
    return key


def create_project(api_base: str, org_key: str, name: str) -> tuple[str, str]:
    """Create the project; return (project_id, project_api_key)."""
    status, body = api(f"{api_base.rstrip('/')}/org/owner/project/new", org_key,
                       {"name": name, "should_create_api_key": True})
    if status in (200, 201):
        project_id = body.get("id") or body.get("project_id") or ""
        key = body.get("api_key") or body.get("apiKey") or ""
        if not key.startswith("ak_"):
            raise SystemExit(f"project created but no ak_ key came back: {json.dumps(body)[:300]}")
        return project_id, key
    if status in (401, 403):
        raise SystemExit(
            "Composio rejected the org key (401/403). Use the ORGANIZATION key from "
            "Settings -> Organization, not a project key.")
    if status == 409:
        raise SystemExit(
            f"a project named {name!r} already exists in this organization. "
            f"Pick another --name, or read its existing key from the dashboard.")
    raise SystemExit(f"could not create project: HTTP {status} {json.dumps(body)[:300]}")


def write_env(path: str, key: str) -> None:
    """Write just the bridge line, 0600, atomically — same shape the bridge reads."""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(f"COMPOSIO_API_KEY={key}\n")
    os.replace(tmp, path)
    os.chmod(path, 0o600)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create a Composio project dedicated to one client.")
    parser.add_argument("--name", required=True,
                        help="project name, e.g. travel-gem (lowercase, hyphens)")
    parser.add_argument("--api-base", default=os.environ.get("COMPOSIO_API_BASE", DEFAULT_API_BASE))
    parser.add_argument("--org-key-env", default=ORG_KEY_ENV,
                        help=f"name of the env var holding the org key (default {ORG_KEY_ENV})")
    parser.add_argument("--write-env", default=None,
                        help="write COMPOSIO_API_KEY=<key> to this file at 0600")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the request that would be made; touches nothing")
    args = parser.parse_args(argv)

    name = slugify(args.name)
    if not NAME_RE.match(name or ""):
        parser.error(f"--name {args.name!r} does not reduce to a valid project name")

    if args.dry_run:
        print(json.dumps({
            "method": "POST",
            "url": f"{args.api_base.rstrip('/')}/org/owner/project/new",
            "headers": {"x-org-api-key": f"<{args.org_key_env}>",
                        "content-type": "application/json"},
            "body": {"name": name, "should_create_api_key": True},
        }, indent=2))
        return 0

    org_key = read_org_key(args.org_key_env)
    project_id, key = create_project(args.api_base, org_key, name)

    if args.write_env:
        write_env(args.write_env, key)
        print(f"WROTE {args.write_env} (0600)")
        print(f"PROJECT {project_id} name={name} key={key[:6]}…{key[-4:]}")
        print("Install it on the client box from composio-bridge/.env, then restart the bridge.")
    else:
        print(json.dumps({"project_id": project_id, "name": name, "api_key": key}, indent=2))
        print("\nNext: put this key on the client's box only, e.g.\n"
              f"  COMPOSIO_API_KEY={key[:6]}… bash install/install-pantheon.sh --client --client-root /home/<client>\n"
              "or paste it into that client's Connect Accounts page.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
