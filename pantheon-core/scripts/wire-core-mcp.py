#!/usr/bin/env python3
"""Wire every Hermes profile on a Pantheon install to the core Pantheon MCP.

Companion to verify-core-mcp.py. Idempotent and safe to re-run.

For each profile home (root + profiles/*):
  * if `mcp_servers.pantheon` is missing, insert it as TEXT — under an existing
    `mcp_servers:` block, or as a new block at end of file. A yaml.safe_load ->
    dump round-trip is avoided on purpose: it reflows hand-maintained configs and
    drops comments.
  * timestamped backup before each write, and the candidate document is re-parsed
    and asserted before it replaces the original.

For each runtime environment under installs/*/environments/*/venv:
  * ensure the pinned `mcp` package is installed (uv pip install mcp==<pin>),
    because a profile cannot speak MCP without it. This is the failure that made
    every MCP server on TravelGem park at connect time.

Usage:
    wire-core-mcp.py [--hermes-home DIR] [--install-dir DIR] [--port 8010]
                     [--skip-deps] [--dry-run]

Exit: 0 when every profile has the entry (and deps are present or skipped).
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ENTRY_NAME = "pantheon"


def entry_block(port: str) -> str:
    """The YAML fragment to insert, indented for a top-level mcp_servers map."""
    return (
        "  pantheon:\n"
        "    url: http://127.0.0.1:%s/mcp\n"
        "    timeout: 120\n"
        "    connect_timeout: 30\n" % port
    )


def has_entry(text: str) -> bool:
    """True when a pantheon MCP entry is already present."""
    return ("\n  %s:\n" % ENTRY_NAME) in text or text.startswith("  %s:\n" % ENTRY_NAME)


def insert_entry(text: str, port: str) -> tuple[str, str]:
    """Return (new_text, how) with the entry inserted; raises ValueError if impossible."""
    if has_entry(text):
        return text, "already-present"
    block = entry_block(port)
    if "\nmcp_servers:\n" in text:
        return text.replace("\nmcp_servers:\n", "\nmcp_servers:\n" + block, 1), "under-existing"
    if text.startswith("mcp_servers:\n"):
        return "mcp_servers:\n" + block + text[len("mcp_servers:\n"):], "under-existing"
    suffix = "" if text.endswith("\n") else "\n"
    return text + suffix + "\nmcp_servers:\n" + block, "new-block"


def validate(text: str, port: str) -> bool:
    """Parse the candidate and confirm the entry is really there."""
    try:
        import yaml
    except ImportError:
        return ("http://127.0.0.1:%s/mcp" % port) in text
    try:
        data = yaml.safe_load(text) or {}
    except Exception:  # noqa: BLE001
        return False
    servers = data.get("mcp_servers") or {}
    entry = servers.get(ENTRY_NAME) if isinstance(servers, dict) else None
    return isinstance(entry, dict) and str(entry.get("url", "")).endswith(
        ":%s/mcp" % port)


def profile_homes(hermes_home: Path) -> list[Path]:
    """Root profile home plus every named profile directory."""
    homes = []
    if (hermes_home / "config.yaml").is_file():
        homes.append(hermes_home)
    profiles = hermes_home / "profiles"
    if profiles.is_dir():
        homes.extend(sorted(p for p in profiles.iterdir()
                            if p.is_dir() and (p / "config.yaml").is_file()))
    return homes


def pin_version(install_dir: Path) -> str | None:
    """Read the mcp==<ver> pin from the upstream pyproject."""
    import re
    pyproject = install_dir / "pyproject.toml"
    if not pyproject.is_file():
        return None
    match = re.search(r'"mcp==([0-9][^"]*)"',
                      pyproject.read_text(encoding="utf-8", errors="replace"))
    return match.group(1) if match else None


def ensure_env(python: Path, pin: str | None, dry_run: bool) -> str:
    """Install the pinned mcp into one runtime env; return a status line."""
    probe = ("import importlib.metadata as m;print(m.version('mcp'))")
    done = subprocess.run([str(python), "-c", probe], capture_output=True, text=True, timeout=60)
    if done.returncode == 0:
        return "ok %s" % done.stdout.strip()
    if not pin:
        return "missing mcp and no pin found"
    if dry_run:
        return "would install mcp==%s" % pin
    uv = shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv")
    if not Path(uv).exists():
        return "missing mcp; uv not found"
    install = subprocess.run([uv, "pip", "install", "--python", str(python),
                              "mcp==%s" % pin], capture_output=True, text=True, timeout=600)
    if install.returncode != 0:
        return "install failed: %s" % (install.stderr or "").strip().splitlines()[-1:]
    recheck = subprocess.run([str(python), "-c", probe], capture_output=True, text=True, timeout=60)
    return ("installed mcp==%s" % pin) if recheck.returncode == 0 else "install did not stick"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hermes-home", default=str(Path.home() / ".hermes"))
    parser.add_argument("--install-dir", default=str(Path.home() / "hermes-upstream"))
    parser.add_argument("--port", default="8010")
    parser.add_argument("--skip-deps", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    hermes_home = Path(args.hermes_home).expanduser()
    install_dir = Path(args.install_dir).expanduser()
    stamp = time.strftime("%Y%m%dT%H%M%SZ")
    failures = 0

    print("== profiles ==")
    for home in profile_homes(hermes_home):
        name = "<root>" if home == hermes_home else home.name
        path = home / "config.yaml"
        text = path.read_text(encoding="utf-8")
        updated, how = insert_entry(text, args.port)
        if how == "already-present":
            print("SKIP %-12s entry present" % name)
            continue
        if not validate(updated, args.port):
            print("FAIL %-12s candidate did not validate; file untouched" % name)
            failures += 1
            continue
        if args.dry_run:
            print("PLAN %-12s would insert (%s)" % (name, how))
            continue
        backup_dir = home / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup_dir / ("config.yaml." + stamp + ".bak"))
        path.write_text(updated, encoding="utf-8")
        print("FIX  %-12s inserted (%s)" % (name, how))

    if not args.skip_deps:
        pin = pin_version(install_dir)
        print("\n== runtime environments (pin: %s) ==" % (pin or "unknown"))
        for venv in sorted(hermes_home.glob("installs/*/environments/*/venv")):
            python = venv / "bin" / "python"
            if not python.exists():
                continue
            status = ensure_env(python, pin, args.dry_run)
            ok = status.startswith("ok") or status.startswith("installed") \
                or status.startswith("would")
            print("%s %-40s %s" % ("PASS" if ok else "FAIL", venv.parts[-3][:40], status))
            if not ok:
                failures += 1

    print("\n%s: %d failure(s)" % ("FAIL" if failures else "PASS", failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
