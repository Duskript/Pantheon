#!/usr/bin/env python3
"""Steady-state accuracy sampling: judge fresh conversation turns with Jev (shadow only).

Tier A only emits events when extraction actually fires, so an idle fleet would leave the
48h accuracy watch with no data. This sampler pulls the newest turns out of
~/.hermes/ichor/raw_turns.sqlite, skips anything already judged, and asks Jev the same
admission question the gate asks — logging to ~/.hermes/logs/jev-gate-shadow.jsonl with
type "turn".

Ground truth is the turn role:
  tool / system   must NOT become a memory  -> a "drop" is correct
  assistant / user narrative turns          -> a "keep" is correct
Prompt wrappers (cron preamble, injected context blocks, tool-result envelopes) are
excluded up front so the sample is not gamed by obvious text.

Usage:
    python3 scripts/jev-turn-sample.py                # balanced sample (default 6 + 6)
    python3 scripts/jev-turn-sample.py --per-role 10
    python3 scripts/jev-turn-sample.py --reset-seen    # forget the dedupe memory
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ENV_FILE = Path.home() / ".hermes" / ".env"
RAW_DB = Path.home() / ".hermes" / "ichor" / "raw_turns.sqlite"
SEEN_FILE = Path.home() / ".hermes" / "state" / "jev-turns-seen.json"
SEEN_CAP = 1000

# Text that is instruction scaffolding, not conversation content.
EXCLUDE_SQL = (
    "content not like '[IMPORTANT: You are running as a scheduled cron job%' "
    "and content not like '<ichor-context%' "
    "and content not like '%[OUT-OF-BAND USER MESSAGE%' "
    "and content not like '%<memory-context>%' "
    "and content not like '[Triggering message id:%'"
)


def load_env() -> None:
    if not ENV_FILE.exists():
        return
    for raw in ENV_FILE.read_text(errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def turn_hash(content: str) -> str:
    return hashlib.sha1(content.strip()[:4000].encode("utf-8", "replace")).hexdigest()


def load_seen() -> set[str]:
    try:
        data = json.loads(SEEN_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        return set()
    return set(data) if isinstance(data, list) else set()


def save_seen(seen: set[str]) -> None:
    try:
        SEEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        SEEN_FILE.write_text(json.dumps(sorted(seen)[-SEEN_CAP:]))
    except OSError:
        pass


def pick_turns(per_role: int, seen: set[str]) -> list[tuple[str, str]]:
    """(role, content) pairs: newest unjudged tool/system and narrative turns."""
    if not RAW_DB.exists():
        return []
    con = sqlite3.connect(f"file:{RAW_DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    picked: list[tuple[str, str]] = []
    for roles, lo, hi in (("('tool','system')", 200, 6000), ("('assistant','user')", 500, 6000)):
        query = (f"select role, content from ichor_raw_turns where role in {roles} "
                 f"and length(content) between {lo} and {hi} and {EXCLUDE_SQL} "
                 f"order by created_at desc limit 80")
        count = 0
        for row in con.execute(query):
            content = str(row["content"])
            if turn_hash(content) in seen:
                continue
            picked.append((str(row["role"]), content))
            seen.add(turn_hash(content))
            count += 1
            if count >= per_role:
                break
    con.close()
    return picked


def main() -> int:
    load_env()
    args = sys.argv[1:]
    per_role = 6
    if "--per-role" in args:
        per_role = int(args[args.index("--per-role") + 1])
    if "--reset-seen" in args and SEEN_FILE.exists():
        SEEN_FILE.unlink()

    from lib import jev_shadow  # noqa: PLC0415 - after env load

    if not jev_shadow.enabled():
        print("JEV_GATE is off — turn sampling skipped (set JEV_GATE=1).")
        return 0

    seen = load_seen()
    turns = pick_turns(per_role, seen)
    if not turns:
        print("turn sampling: nothing new to judge")
        return 0

    judged = 0
    for role, content in turns:
        if jev_shadow.shadow_turn(role, content, source="raw_turn"):
            judged += 1
    save_seen(seen)
    print(f"turn sampling: {judged} judgments ({len(turns)} candidates, {per_role}/role cap), "
          f"calls this run {jev_shadow.pending_calls()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
