#!/usr/bin/env python3
"""Cal.com booking webhook → Twenty CRM intake.

## What it does

Reads a Cal.com webhook envelope (`BOOKING_CREATED`, `BOOKING_CANCELLED`,
`BOOKING_RESCHEDULED`), finds or creates the person in Twenty by the booking
email, and stamps the booking fields on the person:

- `bookedAt`     — event start (ISO UTC from Cal.com) [CREATED, RESCHEDULED]
- `bookingSrc`   — the `src` attribution value (`reply`, `rebook`, `dm`, `test-000`)
- `attribution`  — `ATTRIBUTED` when a src is present, else `MANUAL`

…plus a dated timeline note (`Booked:` / `Rescheduled:` / `Cancelled:`) through
`report_assembler.log_outbound`, which also writes the `noteTarget` join row so
the note actually appears on the person timeline.

`callOutcome` (`HELD` / `NO_SHOW`) is NOT set here: it comes from the call, not
from Cal.com. Someone records it after the call.

## Where `src` comes from

`?src=` on `https://book.theoforgesolutions.com/call` only reaches the payload
if the link carries it in a form Cal.com forwards:

- `?metadata[src]=reply`  -> `payload.metadata.src`   (preferred: invisible)
- or a booking field whose identifier is `src` -> `payload.responses.src`

Both shapes are read here, including the `{"value": ...}` wrapper that v2
`responses` uses.

## Wiring

Cal.com runs on relay-7 next to the form-handler, so the webhook endpoint can be
a loopback route there (no new public surface). This module is the intake; the
HTTP surface just calls `apply_booking(client, request_json)`.

## Usage

    python3 booking_intake.py --payload fixture.json [--dry-run]
    echo '<webhook json>' | python3 booking_intake.py --payload - [--dry-run]
"""
# ## Dead-letter replay
#
# The webhook receiver (`booking_webhook.py`) answers 200 even when intake fails,
# so Cal.com never retries into duplicate notes. Failed payloads are appended to
# `~/.hermes/booking-webhook-deadletter.jsonl`; `--replay-deadletter` re-applies
# them here and keeps only the lines that still fail.

from __future__ import annotations

import argparse
import json
import os
import sys

from twenty_client import Twenty, TwentyError
from report_assembler import log_outbound

CREATED = {"BOOKING_CREATED", "BOOKING_CREATED_WITH_INTERVAL"}
CANCELLED = {"BOOKING_CANCELLED"}
RESCHEDULED = {"BOOKING_RESCHEDULED", "BOOKING_RESCHEDULED_WITH_INTERVAL"}


def _src_value(raw) -> str | None:
    """Cal.com v2 wraps response values as {'value': ...}; metadata is plain."""
    if isinstance(raw, dict):
        raw = raw.get("value")
    if raw in (None, ""):
        return None
    return str(raw).strip()


def extract(raw: dict) -> dict:
    """Pull the fields we care about out of a Cal.com webhook envelope."""
    p = raw.get("payload") if isinstance(raw.get("payload"), dict) else raw
    attendees = p.get("attendees") or []
    a0 = attendees[0] if attendees and isinstance(attendees[0], dict) else {}
    meta = p.get("metadata") if isinstance(p.get("metadata"), dict) else {}
    responses = p.get("responses") if isinstance(p.get("responses"), dict) else {}
    src = _src_value(meta.get("src")) or _src_value(responses.get("src"))
    return {
        "trigger": str(raw.get("triggerEvent") or p.get("triggerEvent") or "BOOKING_CREATED").upper(),
        "email": str(a0.get("email") or "").strip().lower(),
        "name": str(a0.get("name") or "").strip(),
        "start": p.get("startTime") or p.get("start"),
        "title": p.get("title") or p.get("eventTypeSlug") or "",
        # ## Event type label (Konan: 15 / 30 / 60 minute options)
        # Cal.com's `type` is the event type NAME (e.g. "15 minutes on your week",
        # "30 minutes with Konan", "1 hour deep dive"); the note title uses it so
        # the person timeline says which call was booked.
        "type": str(p.get("type") or p.get("eventTypeSlug") or "call").strip(),
        "slug": str(p.get("eventTypeSlug") or "").strip(),
        "uid": p.get("uid") or p.get("bookingId") or "",
        "src": src,
    }


def _split_name(name: str) -> dict:
    parts = [x for x in name.strip().split() if x]
    if not parts:
        return {"firstName": "", "lastName": ""}
    return {"firstName": parts[0], "lastName": " ".join(parts[1:])}


def apply_booking(c: Twenty, raw: dict, dry_run: bool = False) -> dict:
    """Apply one Cal.com webhook payload to Twenty. Returns a JSON-able result."""
    b = extract(raw)
    if not b["email"]:
        return {"ok": False, "error": "no attendee email in payload"}
    trigger = b["trigger"]
    kind = ("cancelled" if trigger in CANCELLED
            else "rescheduled" if trigger in RESCHEDULED
            else "created")

    person = c.first("people", "emails.primaryEmail", b["email"])
    created = False
    if not person:
        nm = _split_name(b["name"] or b["email"].split("@")[0])
        new_person = {
            "name": nm,
            "emails": {"primaryEmail": b["email"]},
            "relationshipType": "PROSPECT",
            "source": "book.theoforgesolutions.com",
        }
        if b["src"]:
            new_person["bookingSrc"] = b["src"]
        if dry_run:
            return {"ok": True, "dry_run": True, "would_create_person": new_person, "booking": b}
        person = c.create("people", new_person)
        created = True

    pid = person["id"]
    patch: dict = {}
    if kind in ("created", "rescheduled"):
        if b["start"]:
            patch["bookedAt"] = b["start"]
        patch["attribution"] = "ATTRIBUTED" if b["src"] else "MANUAL"
    if b["src"]:
        patch["bookingSrc"] = b["src"]

    if dry_run:
        return {"ok": True, "dry_run": True, "person_id": pid, "would_patch": patch, "booking": b}

    if patch:
        c.request("PATCH", f"/rest/people/{pid}", body=patch)

    # ## Which call was booked (15 / 30 / 60 minute event types)
    # The event type name from the payload leads the note, so the three booking
    # options are distinguishable on the person timeline by title alone.
    label = b.get("type") or "call"
    title = {
        "created": f"Booked: {label}",
        "rescheduled": f"Rescheduled: {label}",
        "cancelled": f"Cancelled: {label}",
    }[kind]
    note = log_outbound(c, pid, f"{title} (src={b['src'] or 'none'})", [
        f"Channel: Cal.com booking webhook ({trigger})",
        f"Attendee: {b['name'] or '?'} <{b['email']}>",
        f"Start (UTC): {b['start'] or '(missing)'}",
        f"src: {b['src'] or '(none)'}",
        f"Booking uid: {b['uid'] or '(none)'}",
        f"Title: {b['title'] or '(none)'}",
    ])

    back = c.request("GET", f"/rest/people/{pid}")
    row = ((back.get("data") or {}).get("person") or {}) if isinstance(back, dict) else {}
    return {
        "ok": True,
        "kind": kind,
        "person_id": pid,
        "person_created": created,
        "bookedAt": row.get("bookedAt"),
        "bookingSrc": row.get("bookingSrc"),
        "attribution": row.get("attribution"),
        "crm_note": note,
    }


DEFAULT_DEADLETTER = os.path.expanduser("~/.hermes/booking-webhook-deadletter.jsonl")


def replay_deadletter(path: str = DEFAULT_DEADLETTER, dry_run: bool = False) -> int:
    """Re-apply failed webhook payloads; succeeded lines are dropped, failures kept.

    ## Shape on disk
    One JSON object per line: `{"at": iso, "error": str, "payload": <Cal.com envelope>}`.
    Replay is retry-safe for the dead-letter's own entries: a line only leaves the
    file once `apply_booking` returns `ok: true`.
    """
    if not os.path.exists(path):
        print(json.dumps({"ok": True, "replayed_ok": 0, "still_failing": 0,
                          "remaining": 0, "note": "no dead-letter file"}))
        return 0
    with open(path, encoding="utf-8") as fh:
        entries = []
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                entries.append({"error": "unparseable line", "payload": None})
    c = Twenty()
    replayed_ok = still_failing = 0
    remaining = []
    for entry in entries:
        payload = entry.get("payload") if isinstance(entry, dict) else None
        if not isinstance(payload, dict):
            still_failing += 1
            remaining.append(entry)
            continue
        try:
            out = apply_booking(c, payload, dry_run=dry_run)
        except TwentyError as e:
            out = {"ok": False, "error": str(e)[:300]}
        if out.get("ok"):
            replayed_ok += 1
        else:
            still_failing += 1
            remaining.append(entry)
    if not dry_run:
        with open(path, "w", encoding="utf-8") as fh:
            for entry in remaining:
                fh.write(json.dumps(entry) + "\n")
    print(json.dumps({"ok": True, "replayed_ok": replayed_ok,
                      "still_failing": still_failing, "remaining": len(remaining)}, indent=2))
    return 0 if still_failing == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="Cal.com booking webhook -> Twenty intake")
    ap.add_argument("--payload", help="path to webhook JSON, or - for stdin")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--replay-deadletter", action="store_true",
                    help="replay ~/.hermes/booking-webhook-deadletter.jsonl (failed webhooks)")
    ap.add_argument("--deadletter", default=DEFAULT_DEADLETTER)
    args = ap.parse_args()

    if args.replay_deadletter:
        return replay_deadletter(args.deadletter, dry_run=args.dry_run)
    if not args.payload:
        ap.error("--payload or --replay-deadletter is required")

    if args.payload == "-":
        raw = json.load(sys.stdin)
    else:
        with open(args.payload, encoding="utf-8") as fh:
            raw = json.load(fh)

    c = Twenty()
    try:
        out = apply_booking(c, raw, dry_run=args.dry_run)
    except TwentyError as e:
        out = {"ok": False, "error": str(e)[:300]}
    print(json.dumps(out, indent=2))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
