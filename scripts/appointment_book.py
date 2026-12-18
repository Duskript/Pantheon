#!/usr/bin/env python3
"""TheoForge appointment book — calls booked for Konan to make.

## Purpose

A single store for booked calls (from IG DMs, email, or manual) so a booking
lands somewhere durable and Konan gets told about it:

    appointment_book.py add --handle landmarktattoo --name "Landmark Tattoo" \\
        --slot "2026-12-19T15:00" --phone "(208) 648-2825" --note "wants the flashbook preview"
    appointment_book.py list
    appointment_book.py upcoming --hours 24
    appointment_book.py done --id apt-20261219-1500-landmarktattoo --outcome won

## Store

`~/athenaeum/Codex-God-Mercer/appointments/<id>.json` (one file per booking)
plus a rendered `INDEX.md`. Override the folder with `$APPOINTMENTS_DIR` for
tests.

## Why

The lead schema keys leads by email (`~/athenaeum/Codex-God-Mercer/leads/`),
but the tattoo wedge is IG-DM/phone first and mostly has no email. This book
records a call by IG handle + shop name + phone number, with the slot as UTC
(ISO `...Z`) plus a local label in the offer's timezone (America/Boise).

`add` sends a Pantheon notification through `god-notify` (bell + PWA) unless
`--no-notify` is passed; a notification failure is a warning, not an error —
the booking is already saved.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

DEFAULT_DIR = Path(
    os.environ.get("APPOINTMENTS_DIR")
    or "/home/konan/athenaeum/Codex-God-Mercer/appointments"
)
DEFAULT_TZ = os.environ.get("APPOINTMENT_TZ") or "America/Boise"
GOD_NOTIFY = os.environ.get("GOD_NOTIFY_BIN") or shutil.which("god-notify") or str(Path.home() / ".local/bin/god-notify")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_slot(value: str, tz_name: str) -> datetime:
    """Parse an ISO slot; a naive value is in `tz_name`. Returns UTC datetime."""
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("--slot is required (ISO datetime, e.g. 2026-12-19T15:00)")
    parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo(tz_name))
    return parsed.astimezone(timezone.utc)


def _human(dt: datetime, tz_name: str) -> str:
    local = dt.astimezone(ZoneInfo(tz_name))
    return local.strftime("%a %b %d, %-I:%M %p %Z")


def _slug(text: str) -> str:
    out = []
    for ch in str(text or "").lower():
        out.append(ch if ch.isalnum() else "-")
    return "".join(out).strip("-")[:40] or "call"


def _load(directory: Path, appt_id: str) -> dict:
    path = directory / f"{appt_id}.json"
    if not path.is_file():
        raise SystemExit(f"no such appointment: {appt_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def _save(directory: Path, appt: dict) -> Path:
    path = directory / f"{appt['id']}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(appt, indent=2), encoding="utf-8")
    tmp.replace(path)
    _render_index(directory)
    return path


def _render_index(directory: Path) -> None:
    items = []
    for f in directory.glob("apt-*.json"):
        try:
            items.append(json.loads(f.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            continue
    items.sort(key=lambda a: a.get("slot_utc") or "")
    lines = ["# TheoForge appointments — booked calls for Konan", ""]
    if not items:
        lines.append("_No appointments yet._")
    else:
        lines += ["| When | Shop / person | Handle | Phone | Status | ID |",
                  "|---|---|---|---|---|---|"]
        for a in items:
            lines.append("| {when} | {name} | @{handle} | {phone} | {status} | `{id}` |".format(
                when=a.get("slot_local") or a.get("slot_utc") or "",
                name=(a.get("name") or "").replace("|", "/"),
                handle=a.get("ig_handle") or "",
                phone=a.get("phone") or "",
                status=a.get("status") or "booked",
                id=a.get("id") or "").replace("`", ""))
    (directory / "INDEX.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _notify(title: str, body: str) -> bool:
    script = Path(GOD_NOTIFY)
    if not script.exists():
        print("warning: god-notify not found; booked without a notification", file=sys.stderr)
        return False
    try:
        proc = subprocess.run(
            [str(script), "mercer", "info", title, body],
            capture_output=True, text=True, timeout=30,
        )
        if proc.returncode != 0:
            print(f"warning: god-notify exited {proc.returncode}: {proc.stderr[:200]}", file=sys.stderr)
            return False
        return True
    except Exception as e:  # noqa: BLE001 - notification must never lose the booking
        print(f"warning: god-notify failed: {e}", file=sys.stderr)
        return False


def cmd_add(args: argparse.Namespace) -> int:
    directory = Path(os.environ.get("APPOINTMENTS_DIR") or DEFAULT_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    tz_name = args.tz or DEFAULT_TZ
    slot = _parse_slot(args.slot, tz_name)
    handle = (args.handle or "").lstrip("@").strip()
    if not handle and not args.name:
        print("need --handle or --name so the booking is identifiable", file=sys.stderr)
        return 2
    stamp = slot.astimezone(ZoneInfo(tz_name)).strftime("%Y%m%d-%H%M")
    appt_id = args.id or f"apt-{stamp}-{_slug(handle or args.name)}"
    base, n = appt_id, 2
    while (directory / f"{appt_id}.json").exists():
        appt_id = f"{base}-{n}"
        n += 1
    appt = {
        "id": appt_id,
        "status": "booked",
        "ig_handle": handle,
        "name": args.name or "",
        "shop": args.shop or "",
        "phone": args.phone or "",
        "slot_utc": _iso(slot),
        "slot_local": _human(slot, tz_name),
        "timezone": tz_name,
        "channel": args.channel or "ig-dm",
        "note": args.note or "",
        "outcome": "",
        "created_at": _iso(_now()),
        "updated_at": _iso(_now()),
    }
    _save(directory, appt)
    print(json.dumps(appt, indent=2))
    if not args.no_notify:
        title = f"Call booked: {appt['name'] or '@' + handle} — {appt['slot_local']}"
        body = (f"@{handle} · {appt['phone'] or 'no phone on file'} · {appt['note']}" if handle
                else f"{appt['phone'] or 'no phone on file'} · {appt['note']}")
        appt["notified"] = _notify(title, body)
    print(f"saved {directory / (appt_id + '.json')}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    directory = Path(os.environ.get("APPOINTMENTS_DIR") or DEFAULT_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    items = []
    for f in sorted(directory.glob("apt-*.json")):
        try:
            items.append(json.loads(f.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            continue
    items.sort(key=lambda a: a.get("slot_utc") or "")
    if args.upcoming:
        horizon = _now() + timedelta(hours=args.hours)
        items = [a for a in items if a.get("status") == "booked"
                 and a.get("slot_utc") and _now() <= datetime.fromisoformat(
                     str(a["slot_utc"]).replace("Z", "+00:00")) <= horizon]
    if not items:
        print("No appointments." if not args.upcoming else "No upcoming appointments.")
        return 0
    for a in items:
        flag = "" if a.get("status") == "booked" else f" [{a.get('status')}{(' / ' + a['outcome']) if a.get('outcome') else ''}]"
        print(f"{a['id']:42} {a.get('slot_local','?'):28} @{a.get('ig_handle',''):18} "
              f"{a.get('name','')} {a.get('phone','')}{flag}")
    return 0


def cmd_done(args: argparse.Namespace) -> int:
    directory = Path(os.environ.get("APPOINTMENTS_DIR") or DEFAULT_DIR)
    appt = _load(directory, args.id)
    appt["status"] = args.status or "done"
    appt["outcome"] = args.outcome or appt.get("outcome") or ""
    if args.note:
        appt["note"] = (appt.get("note", "") + "\n" + args.note).strip()
    appt["updated_at"] = _iso(_now())
    _save(directory, appt)
    print(json.dumps(appt, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="TheoForge appointment book (booked calls for Konan)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    add = sub.add_parser("add", help="record a booked call")
    add.add_argument("--handle", default="", help="Instagram handle (without @)")
    add.add_argument("--name", default="", help="shop / person name")
    add.add_argument("--shop", default="", help="shop name if different from name")
    add.add_argument("--phone", default="", help="phone number to call")
    add.add_argument("--slot", required=True, help="ISO datetime; naive = --tz")
    add.add_argument("--tz", default="", help="timezone for a naive slot (default America/Boise)")
    add.add_argument("--channel", default="ig-dm", help="where the booking came from")
    add.add_argument("--note", default="", help="context for the call")
    add.add_argument("--id", default="", help="explicit appointment id")
    add.add_argument("--no-notify", action="store_true", help="do not send a Pantheon notification")
    add.set_defaults(func=cmd_add)

    lst = sub.add_parser("list", help="list appointments")
    lst.add_argument("--upcoming", action="store_true", help="only booked calls within --hours")
    lst.add_argument("--hours", type=float, default=24.0)
    lst.set_defaults(func=cmd_list)

    up = sub.add_parser("upcoming", help="booked calls in the next N hours")
    up.add_argument("--hours", type=float, default=24.0)
    up.add_argument("--json", action="store_true")
    up.set_defaults(func=cmd_list, upcoming=True)

    done = sub.add_parser("done", help="mark an appointment done / outcome")
    done.add_argument("--id", required=True)
    done.add_argument("--status", default="done")
    done.add_argument("--outcome", default="", help="won, customer, lost, no-show, rescheduled ...")
    done.add_argument("--note", default="")
    done.set_defaults(func=cmd_done)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
