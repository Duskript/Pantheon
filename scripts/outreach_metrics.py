#!/usr/bin/env python3
"""Outreach metrics for TheoForge IG-DM cold openers (A/B test + funnel).

## Purpose

An append-only event log + a per-variant funnel report, so opener variants can
be compared on reply rate, positive reply rate and booked rate.

    outreach_metrics.py log --event sent     --handle landmarktattoo --variant A [--text '...']
    outreach_metrics.py log --event followup --handle landmarktattoo [--text '...']
    outreach_metrics.py log --event reply    --handle landmarktattoo --sentiment positive [--text '...']
    outreach_metrics.py report [--json]
    outreach_metrics.py quota            # today's outreach count vs the 10/day cap

## Store

`~/athenaeum/Codex-God-Mercer/outreach/outreach.jsonl` (override with
`$OUTREACH_LOG_PATH`). One JSON object per line:

    {"ts": "...Z", "event": "sent", "handle": "landmarktattoo", "variant": "A"}
    {"ts": "...Z", "event": "reply", "handle": "landmarktattoo",
     "variant": "A", "sentiment": "positive"}

A reply inherits the variant from the handle's first `sent` event (unless
`--variant` is passed). Bookings are read from the appointment book
(`~/athenaeum/Codex-God-Mercer/appointments/*.json`, `$APPOINTMENTS_DIR`)
by matching `ig_handle`.
"""

from __future__ import annotations

import argparse
import json
import os
from collections import defaultdict
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

DEFAULT_LOG = Path(
    os.environ.get("OUTREACH_LOG_PATH")
    or "/home/konan/athenaeum/Codex-God-Mercer/outreach/outreach.jsonl"
)
DEFAULT_APPT_DIR = Path(
    os.environ.get("APPOINTMENTS_DIR")
    or "/home/konan/athenaeum/Codex-God-Mercer/appointments"
)


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _log_path() -> Path:
    path = Path(os.environ.get("OUTREACH_LOG_PATH") or DEFAULT_LOG)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _read_events(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    events: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return events


def _variant_for(events: list[dict], handle: str) -> str:
    want = handle.lower()
    for e in events:
        if e.get("event") == "sent" and str(e.get("handle", "")).lower() == want:
            return str(e.get("variant", "")).upper()
    return ""


def _booked_handles() -> set[str]:
    directory = Path(os.environ.get("APPOINTMENTS_DIR") or DEFAULT_APPT_DIR)
    booked: set[str] = set()
    if not directory.is_dir():
        return booked
    for f in directory.glob("*.json"):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        handle = str(data.get("ig_handle") or "").lstrip("@").lower()
        if handle and data.get("status") != "cancelled":
            booked.add(handle)
    return booked


def _stats(events: list[dict]) -> dict:
    sent: dict[str, set[str]] = defaultdict(set)
    replies: dict[str, set[str]] = defaultdict(set)
    positive: dict[str, set[str]] = defaultdict(set)
    followups: dict[str, int] = defaultdict(int)
    for e in events:
        handle = str(e.get("handle") or "").lstrip("@").lower()
        if not handle:
            continue
        if e.get("event") == "sent":
            variant = str(e.get("variant") or "?").upper()
            sent[variant].add(handle)
        elif e.get("event") == "followup":
            variant = str(e.get("variant") or "").upper() or _variant_for(events, handle) or "?"
            followups[variant] += 1
        elif e.get("event") == "reply":
            variant = str(e.get("variant") or "").upper() or _variant_for(events, handle) or "?"
            replies[variant].add(handle)
            if str(e.get("sentiment", "")).lower() == "positive":
                positive[variant].add(handle)
    booked = _booked_handles()
    out = {}
    for variant in sorted(set(sent) | set(replies)):
        s = len(sent.get(variant, set()))
        r = len(replies.get(variant, set()))
        p = len(positive.get(variant, set()))
        b = len(sent.get(variant, set()) & booked)
        out[variant] = {
            "sent": s, "replies": r, "positive": p, "booked": b,
            "followups": followups.get(variant, 0),
            "reply_rate": round(100 * r / s, 1) if s else 0.0,
            "positive_rate": round(100 * p / s, 1) if s else 0.0,
            "booked_rate": round(100 * b / s, 1) if s else 0.0,
        }
    return out


def cmd_log(args: argparse.Namespace) -> int:
    path = _log_path()
    events = _read_events(path)
    handle = str(args.handle or "").lstrip("@").strip().lower()
    if not handle:
        print("--handle is required")
        return 2
    event = {"ts": _now(), "event": args.event, "handle": handle}
    if args.event == "sent":
        if not args.variant:
            print("--variant is required for a sent event")
            return 2
        event["variant"] = args.variant.upper()
    else:
        variant = (args.variant or "").upper() or _variant_for(events, handle)
        if variant:
            event["variant"] = variant
        if args.event == "reply":
            event["sentiment"] = (args.sentiment or "neutral").lower()
    if args.note:
        event["note"] = args.note
    if args.text:
        event["message"] = args.text[:1000]
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(event, separators=(",", ":")) + "\n")
    print(json.dumps(event, indent=2))
    return 0


def _local_tz() -> ZoneInfo:
    return ZoneInfo(os.environ.get("OUTREACH_TZ") or "America/Boise")


def cmd_quota(args: argparse.Namespace) -> int:
    """Today's outbound outreach touches (sent + followup) vs the daily cap."""
    tz = _local_tz()
    cap = int(args.cap or os.environ.get("OUTREACH_DAILY_CAP") or 10)
    today = datetime.now(timezone.utc).astimezone(tz).date()
    sends = followups = replies = 0
    for e in _read_events(_log_path()):
        ts = str(e.get("ts") or "")
        try:
            when = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(tz)
        except ValueError:
            continue
        if when.date() != today:
            continue
        event = e.get("event")
        if event == "sent":
            sends += 1
        elif event == "followup":
            followups += 1
        elif event == "reply":
            replies += 1
    outreach = sends + followups
    out = {"date": today.isoformat(), "tz": tz.key, "cap": cap,
           "outreach_today": outreach, "remaining": max(0, cap - outreach),
           "sends_today": sends, "followups_today": followups, "replies_today": replies}
    print(json.dumps(out, indent=2))
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    stats = _stats(_read_events(_log_path()))
    if args.json:
        print(json.dumps(stats, indent=2))
        return 0
    if not stats:
        print("No outreach events yet. Log one with: outreach_metrics.py log --event sent --handle <h> --variant A")
        return 0
    print(f"{'variant':8} {'sent':>5} {'replies':>8} {'positive':>9} {'booked':>7} {'followups':>9} {'reply%':>8} {'pos%':>7} {'booked%':>8}")
    for v, s in stats.items():
        print(f"{v:8} {s['sent']:5} {s['replies']:8} {s['positive']:9} {s['booked']:7} {s['followups']:9} "
              f"{s['reply_rate']:7}% {s['positive_rate']:6}% {s['booked_rate']:7}%")
    total_sent = sum(s["sent"] for s in stats.values())
    total_replies = sum(s["replies"] for s in stats.values())
    total_positive = sum(s["positive"] for s in stats.values())
    total_booked = sum(s["booked"] for s in stats.values())
    if total_sent:
        total_followups = sum(s["followups"] for s in stats.values())
        print(f"{'ALL':8} {total_sent:5} {total_replies:8} {total_positive:9} {total_booked:7} {total_followups:9} "
              f"{100 * total_replies / total_sent:7.1f}% {100 * total_positive / total_sent:6.1f}% "
              f"{100 * total_booked / total_sent:7.1f}%")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="TheoForge outreach metrics (IG-DM opener A/B test)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    log = sub.add_parser("log", help="append an outreach event")
    log.add_argument("--event", choices=("sent", "followup", "reply"), required=True)
    log.add_argument("--handle", required=True, help="Instagram handle (without @)")
    log.add_argument("--variant", default="", help="opener variant (A-D); inherited on reply")
    log.add_argument("--sentiment", choices=("positive", "neutral", "negative"), default="neutral")
    log.add_argument("--note", default="")
    log.add_argument("--text", default="", help="the message text (saved as `message`, max 1000 chars)")
    log.set_defaults(func=cmd_log)

    quota = sub.add_parser("quota", help="today's outreach count vs the daily cap")
    quota.add_argument("--cap", type=int, default=0, help="override the cap (default 10 or $OUTREACH_DAILY_CAP)")
    quota.set_defaults(func=cmd_quota)

    report = sub.add_parser("report", help="per-variant funnel table")
    report.add_argument("--json", action="store_true")
    report.set_defaults(func=cmd_report)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
