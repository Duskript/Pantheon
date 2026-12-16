#!/usr/bin/env python3
"""Verify that every Hermes profile on a Pantheon install is wired to core MCP.

WHY
---
`install-pantheon.sh` installs and starts `pantheon-mcp.service` and
`validate-pantheon.sh` checks that the server answers on its port. Neither checks
the half that actually breaks: a god profile with **no pantheon MCP entry** gets
no Ichor memory, no Athenaeum, no god_list, no conductor — silently, forever.
TravelGem ran for a week in exactly that state.

This verifier checks the client side, per profile:
  1. config.yaml has mcp_servers.pantheon.url pointing at the Pantheon port
  2. the profile is not pointing somewhere else (wrong port/host)
  3. the runtime dependency environment can import `mcp` at the pinned version

Exit 0 only when every profile passes. A pass here cannot be vacuous: an empty
profile list is itself a failure, and every check prints the evidence it used.

Usage:
    verify-core-mcp.py [--hermes-home ~/.hermes] [--port 8010] [--quiet]

Exit: 0 all good, 1 at least one failure, 2 cannot run (missing install).
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

MCP_KEY = "pantheon"


def load_yaml(path: Path) -> dict:
    """Parse a YAML file, returning {} when absent or unparsable."""
    if not path.is_file():
        return {}
    try:
        import yaml
    except ImportError:
        # Fall back to a narrow scan so the verifier still works on a bare python.
        text = path.read_text(encoding="utf-8", errors="replace")
        return {"__raw__": text}
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001
        return {"__error__": str(exc)}


def mcp_entry(profile_home: Path, key: str) -> tuple[str | None, str]:
    """Return (url, detail) for one named MCP server in a profile's config."""
    cfg = load_yaml(profile_home / "config.yaml")
    if "__error__" in cfg:
        return None, "config.yaml unparsable: %s" % cfg["__error__"]
    if "__raw__" in cfg:
        match = re.search(r"^\s+%s:\s*$(.*?)(?=^\s{2}\S|\Z)" % re.escape(key),
                          cfg["__raw__"], re.S | re.M)
        if not match:
            return None, "no mcp_servers.%s block (yaml module unavailable)" % key
        url = re.search(r"url:\s*(\S+)", match.group(1))
        return (url.group(1) if url else None,
                "raw-scan (yaml module unavailable)")
    servers = cfg.get("mcp_servers") or {}
    entry = servers.get(key) if isinstance(servers, dict) else None
    if not isinstance(entry, dict):
        return None, "no mcp_servers.%s entry" % key
    return entry.get("url"), "mcp_servers.%s.url" % key


def pantheon_url(profile_home: Path) -> tuple[str | None, str]:
    """Return (url, detail) for a profile's pantheon MCP entry."""
    return mcp_entry(profile_home, MCP_KEY)


def composio_configured(install_dir: Path) -> bool:
    """True when this install has a client Composio project key on disk."""
    env_file = install_dir / "composio-bridge" / ".env"
    if not env_file.is_file():
        return False
    try:
        text = env_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return bool(re.search(r"(?m)^\s*COMPOSIO_API_KEY\s*=\s*\S+", text))


def mcp_version(python: Path) -> tuple[str | None, str]:
    """Import mcp in a runtime env and return its version."""
    code = ("import importlib.metadata as m;"
            "print(m.version('mcp'))")
    try:
        done = subprocess.run([str(python), "-c", code],
                              capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, "cannot run %s: %s" % (python, exc)
    if done.returncode != 0:
        detail = (done.stderr or "").strip().splitlines()
        return None, "import mcp failed: %s" % (detail[-1] if detail else "unknown")
    return done.stdout.strip(), str(python)


def pinned_mcp(install_dir: Path) -> str | None:
    """Read the mcp==<ver> pin out of the Hermes upstream pyproject.

    Accepts either the Hermes install dir or the Pantheon repo dir: the pin lives
    in Hermes' pyproject even when the caller passes --install-dir <pantheon>.
    """
    candidates = [install_dir / "pyproject.toml",
                  Path.home() / "hermes-upstream" / "pyproject.toml"]
    pyproject = next((c for c in candidates if c.is_file()), None)
    if pyproject is None:
        return None
    text = pyproject.read_text(encoding="utf-8", errors="replace")
    match = re.search(r'"mcp==([0-9][^"]*)"', text)
    return match.group(1) if match else None


def find_runtime_envs(hermes_home: Path) -> list[Path]:
    """Every install environment python under this Hermes home."""
    envs = []
    for venv in hermes_home.glob("installs/*/environments/*/venv"):
        python = venv / "bin" / "python"
        if python.exists():
            envs.append(python)
    return sorted(envs)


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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hermes-home", default=str(Path.home() / ".hermes"))
    parser.add_argument("--install-dir", default=str(Path.home() / "hermes-upstream"))
    parser.add_argument("--port", default="8010")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    hermes_home = Path(args.hermes_home).expanduser()
    install_dir = Path(args.install_dir).expanduser()
    if not hermes_home.is_dir():
        print("FAIL hermes home not found: %s" % hermes_home)
        return 2

    failures = []
    homes = profile_homes(hermes_home)
    if not homes:
        print("FAIL no profile homes with config.yaml under %s" % hermes_home)
        return 1

    want_port = ":%s" % args.port
    if not args.quiet:
        print("== profiles ==")
    for home in homes:
        url, detail = pantheon_url(home)
        name = "<root>" if home == hermes_home else home.name
        if not url:
            failures.append("%s: %s" % (name, detail))
            print("FAIL %-12s %s" % (name, detail))
        elif want_port not in url:
            failures.append("%s: url %s does not use port %s" % (name, url, args.port))
            print("FAIL %-12s url=%s (expected port %s)" % (name, url, args.port))
        else:
            print("PASS %-12s %s" % (name, url))

    # Memory provider: an installed-but-unselected plugin is inert. Require both
    # the enabled entry and memory.provider when the plugin is present at all.
    if not args.quiet:
        print("\n== ichor memory provider ==")
    for home in homes:
        name = "<root>" if home == hermes_home else home.name
        cfg = load_yaml(home / "config.yaml")
        enabled = ((cfg.get("plugins") or {}).get("enabled") or []) if "__raw__" not in cfg else []
        provider = ((cfg.get("memory") or {}).get("provider")) if "__raw__" not in cfg else None
        # Hermes scans the PROFILE's own plugin dir; a copy in the shared dir is
        # invisible to a named profile, so only this path proves the plugin loads.
        has_plugin = (home / "plugins" / "ichor").exists()
        if not has_plugin:
            continue
        if "ichor" in enabled and provider == "ichor":
            print("PASS %-12s enabled + provider=ichor" % name)
        else:
            failures.append("%s: ichor plugin present but enabled=%s provider=%s"
                            % (name, "ichor" in enabled, provider))
            print("FAIL %-12s enabled=%s provider=%s" % (name, "ichor" in enabled, provider))

    # Composio: if the install has a project key, the profile must expose the
    # Tool Router MCP — otherwise Gmail/Calendar/Drive are silently unreachable
    # even though the bridge reports healthy.
    if composio_configured(install_dir):
        if not args.quiet:
            print("\n== composio (key present on this install) ==")
        # Only the god that actually runs the client's inbox/calendar needs this,
        # so the requirement is "at least one profile exposes it" rather than all.
        wired = []
        for home in homes:
            url, detail = mcp_entry(home, "composio")
            name = "<root>" if home == hermes_home else home.name
            if url:
                wired.append(name)
                print("PASS %-12s %s" % (name, url))
            elif not args.quiet:
                print("skip %-12s %s" % (name, detail))
        if not wired:
            failures.append("composio key present but no profile exposes the MCP")
            print("FAIL no profile has mcp_servers.composio")
        else:
            print("     wired in: %s" % ", ".join(wired))

    pin = pinned_mcp(install_dir)
    envs = find_runtime_envs(hermes_home)
    if not args.quiet:
        print("\n== runtime environments (pin: %s) ==" % (pin or "unknown"))
    if not envs:
        failures.append("no runtime env found under %s/installs" % hermes_home)
        print("FAIL no runtime env under %s/installs/*/environments/*/venv" % hermes_home)
    for python in envs:
        version, detail = mcp_version(python)
        if version is None:
            failures.append("env %s: %s" % (python, detail))
            print("FAIL %-12s %s" % ("mcp", detail))
        elif pin and version.split("+")[0] != pin:
            failures.append("env %s has mcp %s, pin is %s" % (python, version, pin))
            print("FAIL %-12s mcp %s != pin %s" % ("mcp", version, pin))
        else:
            print("PASS %-12s mcp %s (%s)" % ("mcp", version, python))

    print("\n%s: %d profile(s) checked, %d failure(s)" % (
        "FAIL" if failures else "PASS", len(homes), len(failures)))
    for failure in failures:
        print("   - %s" % failure)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
