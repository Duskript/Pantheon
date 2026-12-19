#!/usr/bin/env python3
"""Kill switch for the TheoForge IG-DM outreach loop (Mercer's autonomous run).

## Purpose

Turn the system on and off without touching cron:

    outreach_switch.py status
    outreach_switch.py on
    outreach_switch.py off --reason "pause for now"

## Store

`~/athenaeum/Codex-God-Mercer/outreach/state.json` (override `$OUTREACH_STATE_PATH`):

    {"enabled": true, "changed_at": "2026-12-18T04:30:00Z",
     "changed_by": "konan", "reason": ""}

Missing file = enabled (the loop is on by default). The cron prompt reads
`status` first and stops when `enabled` is false.
"""

from __future__ import annotations

import argparse
import json
import os
import pwd
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_STATE = Path(
    os.environ.get("OUTREACH_STATE_PATH")
    or "/home/konan/athenaeum/Codex-God-Mercer/outreach/state.json"
)


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _path() -> Path:
    p = Path(os.environ.get("OUTREACH_STATE_PATH") or DEFAULT_STATE)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def read_state() -> dict:
    path = _path()
    if not path.is_file():
        return {"enabled": True, "changed_at": "", "changed_by": "", "reason": ""}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"enabled": True, "changed_at": "", "changed_by": "", "reason": ""}
    data.setdefault("enabled", True)
    return data


def write_state(enabled: bool, reason: str = "") -> dict:
    try:
        who = pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        who = os.environ.get("USER", "unknown")
    state = {"enabled": bool(enabled), "changed_at": _now(), "changed_by": who,
             "reason": reason or ""}
    path = _path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(path)
    return state


def main() -> int:
    parser = argparse.ArgumentParser(description="TheoForge IG outreach switch")
    parser.add_argument("action", choices=("on", "off", "status"))
    parser.add_argument("--reason", default="")
    args = parser.parse_args()

    if args.action == "status":
        print(json.dumps(read_state(), indent=2))
        return 0
    state = write_state(args.action == "on", reason=args.reason)
    print(json.dumps(state, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
