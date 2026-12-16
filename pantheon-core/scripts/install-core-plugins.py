#!/usr/bin/env python3
"""Install and enable the Ichor memory-provider plugin in every profile.

Run by install-pantheon.sh after the MCP wiring step, and safe to re-run by hand.

Why this is a separate step from the MCP wiring: the MCP gives an agent the
ichor_store / ichor_retrieve *tools*; the plugin is what injects recall on every
turn (on_turn_start) and persists on session end. Tools without the provider means
memory exists but is only ever consulted if the model thinks to ask — which is not
memory, it is a search engine.

Per profile it does three things, each idempotent:
  1. link <pantheon>/plugins/ichor into <profile>/plugins/ichor
     (Hermes scans the PROFILE plugin dir, not the shared one)
  2. add `- ichor` to plugins.enabled
  3. set memory.provider: ichor

Every write is backed up and re-parsed before it replaces the original; a profile
that already looks correct is left untouched.

Usage:
    install-core-plugins.py [--hermes-home DIR] [--pantheon-home DIR] [--dry-run]
Exit: 0 when every profile ends up with the plugin enabled and selected.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
from pathlib import Path

PLUGIN = "ichor"
STAMP = time.strftime("%Y%m%dT%H%M%SZ")


def profile_homes(hermes_home: Path) -> list[Path]:
    """Root profile home plus every named profile directory with a config."""
    homes = []
    if (hermes_home / "config.yaml").is_file():
        homes.append(hermes_home)
    profiles = hermes_home / "profiles"
    if profiles.is_dir():
        homes.extend(sorted(p for p in profiles.iterdir()
                            if p.is_dir() and (p / "config.yaml").is_file()))
    return homes


def link_plugin(home: Path, source: Path, dry_run: bool) -> str:
    """Point the profile's plugin dir at the canonical plugin checkout."""
    target = home / "plugins" / PLUGIN
    if target.exists() or target.is_symlink():
        return "plugin already linked"
    if dry_run:
        return "would link plugin"
    (home / "plugins").mkdir(parents=True, exist_ok=True)
    os.symlink(source, target)
    return "plugin linked"


def enable_plugin(text: str) -> str:
    """Add `- ichor` under plugins.enabled, creating the block if needed."""
    if "\n    - %s\n" % PLUGIN in text or text.startswith("    - %s\n" % PLUGIN):
        return text
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.strip() == "enabled:" and line.startswith("  ") and not line.startswith("    "):
            lines.insert(index + 1, "    - %s" % PLUGIN)
            return "\n".join(lines) + ("\n" if text.endswith("\n") else "")
    suffix = "" if text.endswith("\n") else "\n"
    return text + suffix + "\nplugins:\n  enabled:\n    - %s\n  disabled: []\n" % PLUGIN


def select_provider(text: str) -> str:
    """Ensure memory.provider is ichor."""
    if "provider: %s" % PLUGIN in text:
        return text
    suffix = "" if text.endswith("\n") else "\n"
    return text + suffix + (
        "\nmemory:\n"
        "  # Ichor memory provider (plugin in this profile's plugins/ dir).\n"
        "  provider: %s\n" % PLUGIN)


def main() -> int:
    import yaml

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hermes-home", default=str(Path.home() / ".hermes"))
    parser.add_argument("--pantheon-home", default=str(Path.home() / "pantheon"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    hermes_home = Path(args.hermes_home).expanduser()
    source = Path(args.pantheon_home).expanduser() / "plugins" / PLUGIN
    if not (source / "plugin.yaml").is_file():
        print("FAIL helper plugin not found at %s" % source)
        return 2

    failures = 0
    for home in profile_homes(hermes_home):
        name = "<root>" if home == hermes_home else home.name
        print("== %s" % name)
        print("   %s" % link_plugin(home, source, args.dry_run))

        path = home / "config.yaml"
        original = path.read_text(encoding="utf-8")
        updated = select_provider(enable_plugin(original))
        if updated == original:
            print("   config already enabled + provider selected")
            continue

        parsed = yaml.safe_load(updated) or {}
        enabled = (parsed.get("plugins") or {}).get("enabled") or []
        provider = (parsed.get("memory") or {}).get("provider")
        if PLUGIN not in enabled or provider != PLUGIN:
            print("FAIL   validation saw enabled=%s provider=%s" % (enabled, provider))
            failures += 1
            continue
        if args.dry_run:
            print("   would update config (enabled=%s provider=%s)" % (enabled, provider))
            continue
        backups = home / "backups"
        backups.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backups / ("config.yaml." + STAMP + ".bak"))
        path.write_text(updated, encoding="utf-8")
        print("   config updated (enabled=%s provider=%s)" % (enabled, provider))

    print("\n%s: %d failure(s)" % ("FAIL" if failures else "PASS", failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
