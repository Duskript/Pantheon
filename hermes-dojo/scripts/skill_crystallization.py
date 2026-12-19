#!/usr/bin/env python3
"""Hermes Dojo Skill Crystallization — candidate scanner (standalone).

Finds recent COMPLEX COMPLETED TASKS and proposes them as candidates for the
agent to evaluate for crystallization into reusable skills.

Design note (2026-09-19 rewrite): the previous version imported a package
(`hermes_dojo.scripts.skill_crystallization`) that does not exist — the package
dir is `hermes-dojo` (dash), which is not importable — so it printed
"Using fallback mode" and `sys.exit(0)` doing nothing. A later variant queried
ichor_events for non-existent `key`/`content` columns and crashed. Both caused
the agent to improvise junk skills.

Source of truth: the Hermes session store (`~/.hermes/state.db`). A "complex
completed task" is a recent session that used many tools. This is a far better
signal than the ichor_events stream, which in this deployment is 100%
regex-derived (source='tier_a') and therefore noisy.

This script only PROPOSES candidates. It never creates skills — that is the
agent's job via `skill_manage`.

Usage:
    python3 skill_crystallization.py [--days N] [--min-tools N] [--limit N] [--json] [--log]
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone

STATE_DB = os.environ.get("HERMES_STATE_DB", "/home/konan/.hermes/state.db")
DOJO_LOG = os.environ.get("DOJO_CRYSTALLIZATION_LOG", "/home/konan/.hermes/dojo/crystallizations.jsonl")

# Cron runs are machine-driven, not human tasks worth crystallizing.
EXCLUDE_SOURCES = ("cron",)


def processed_ids(log_path: str = DOJO_LOG) -> set[str]:
    """Return the session ids the dojo has already ruled on.

    Why this exists (root cause of the 140-cohort zero-output stall):
    the scanner orders candidates by ``tool_call_count DESC`` and takes the
    top ``limit`` (15). The heaviest sessions of the last 3 days never leave
    the window, so every hourly cohort proposes the *same* 15 ids. The agent
    prompt forbids re-deriving the same facts, so it blanket-skips all 15 with
    ``created=0`` forever and genuine new sessions (e.g. 5 unseen ids in the
    current 3-day window) never surface. Filtering out ids already recorded in
    the dojo log turns the queue into a cursor: new candidates surface, and
    once everything qualifying has been ruled on the scanner honestly prints
    ``CANDIDATES: 0``.

    Sources of "already ruled on" in ``crystallizations.jsonl``:
    ``skipped_ids`` (list, written by the hourly cohorts) plus the singular
    ``candidate_id`` / ``source_session`` fields (evaluation entries).
    Malformed lines are ignored — the log is append-only and historical
    entries do not all share a schema.
    """
    seen: set[str] = set()
    if not os.path.isfile(log_path):
        return seen
    try:
        with open(log_path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                ids = rec.get("skipped_ids")
                if isinstance(ids, list):
                    seen.update(str(x) for x in ids)
                for key in ("candidate_id", "source_session"):
                    val = rec.get(key)
                    if val:
                        seen.add(str(val))
    except OSError:
        return seen
    return seen


def find_candidates(days: int, min_tools: int, limit: int, exclude: set[str] | None = None) -> list[dict]:
    """Return qualifying sessions, skipping ids in ``exclude`` (already ruled on)."""
    if not os.path.isfile(STATE_DB):
        return []
    exclude = exclude or set()
    con = sqlite3.connect(f"file:{STATE_DB}?mode=ro", uri=True, timeout=20)
    con.row_factory = sqlite3.Row
    try:
        placeholders = ", ".join("?" for _ in EXCLUDE_SOURCES)
        extra = ""
        params: list = [f"-{int(days)} day", int(min_tools), *EXCLUDE_SOURCES]
        if exclude:
            extra = " AND id NOT IN (" + ", ".join("?" for _ in exclude) + ")"
            params.extend(sorted(exclude))
        rows = con.execute(
            f"""
            -- ## Candidate display fields (why these columns)
            -- The hourly cohort agent used to query `state.db` itself to learn
            -- whether a candidate is `archived`, when it `ended_at`, and when it
            -- last moved — and guessed a non-existent `created_at` column about
            -- once per two runs. Printing the three fields on the CANDIDATE line
            -- (`sessions.archived`, `sessions.ended_at`,
            -- `sessions.last_activity_at`) removes that ad-hoc SQL entirely.
            SELECT id, source, title, message_count, tool_call_count,
                   archived, ended_at,
                   CAST(last_activity_at AS INTEGER) AS last_activity_at
            FROM sessions
            WHERE last_activity_at > strftime('%s','now', ?)
              AND tool_call_count >= ?
              AND source NOT IN ({placeholders}){extra}
            ORDER BY tool_call_count DESC
            LIMIT ?
            """,
            (*params, int(limit)),
        ).fetchall()
    finally:
        con.close()
    out = []
    for r in rows:
        title = (r["title"] or "").strip() or "(untitled session)"
        # ## Extra display fields
        # `sessions.archived`, `sessions.ended_at` and `sessions.last_activity_at`
        # let the agent judge "still live vs finished" straight from the
        # CANDIDATE line instead of running ad-hoc SQL against `state.db`
        # (the recurring `no such column: created_at` guess in the cohort job).
        out.append({
            "id": r["id"],
            "source": r["source"],
            "title": title,
            "message_count": r["message_count"],
            "tool_call_count": r["tool_call_count"],
            "archived": r["archived"],
            "ended_at": r["ended_at"],
            "last_activity_at": r["last_activity_at"],
        })
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Hermes Dojo crystallization candidate scanner")
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--min-tools", type=int, default=15)
    ap.add_argument("--limit", type=int, default=15)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--log", action="store_true", help="append a run summary to the crystallization log")
    # ## --all: include sessions the dojo log already ruled on
    # Default is a *cursor*: `processed_ids()` filters out ids from
    # `crystallizations.jsonl`, so the queue advances instead of re-proposing
    # the same heaviest 15 sessions every hour (`140` zero-output cohorts in
    # a row, streak since `2026-12-12`). Pass `--all` to audit the raw pool.
    ap.add_argument(
        "--all",
        action="store_true",
        help="ignore the dojo log and include already-ruled-on sessions (default: skip them)",
    )
    args = ap.parse_args()

    exclude = set() if args.all else processed_ids()
    candidates = find_candidates(args.days, args.min_tools, args.limit, exclude=exclude)

    if args.json:
        print(json.dumps({
            "count": len(candidates),
            "excluded_already_ruled_on": len(exclude),
            "candidates": candidates,
        }, indent=2))
    elif not candidates:
        print(
            f"CANDIDATES: 0 (no unevaluated sessions with >= {args.min_tools} tool calls "
            f"in the last {args.days}d; {len(exclude)} already ruled on)"
        )
    else:
        print(f"CANDIDATES: {len(candidates)}")
        for c in candidates:
            # ## CANDIDATE line shape
            # Keep the prefix identical (`CANDIDATE <id>: <title> (<source>, N
            # tool calls, M messages)`) and append a bracketed suffix carrying
            # `archived`, `ended_at` and `last_activity_at` in UTC, so the cohort
            # agent can tell a finished session from a still-live one without
            # querying `state.db` at all.
            ended = c.get("ended_at")
            ended_s = (
                datetime.fromtimestamp(float(ended), timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
                if ended else "None"
            )
            act = c.get("last_activity_at")
            act_s = (
                datetime.fromtimestamp(float(act), timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
                if act else "None"
            )
            print(
                f"CANDIDATE {c['id']}: {c['title']} "
                f"({c['source']}, {c['tool_call_count']} tool calls, {c['message_count']} messages) "
                f"[archived={c.get('archived')}, ended_at={ended_s}, last_activity={act_s}]"
            )

    if args.log:
        try:
            os.makedirs(os.path.dirname(DOJO_LOG), exist_ok=True)
            with open(DOJO_LOG, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "kind": "scan",
                    "days": args.days,
                    "min_tools": args.min_tools,
                    "count": len(candidates),
                    "candidate_ids": [c["id"] for c in candidates],
                }) + "\n")
        except OSError as exc:
            print(f"WARN: could not write crystallization log: {exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
