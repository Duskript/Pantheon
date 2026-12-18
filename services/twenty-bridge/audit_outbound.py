#!/usr/bin/env python3
"""Audit outbound: every lead-facing send from the brand address must have a
`Sent:` note in Twenty (written by report_assembler.py / report_nudge.py).

Reads Resend's send log for the window, skips internal recipients (Konan's own
mailboxes and +aliases), and checks each remaining message_id against the
markdown of the CRM's `Sent:` notes. Prints a JSON summary and exits 1 if any
lead-facing send is undocumented.

Usage: audit_outbound.py [--days 7]
"""
import argparse
import json
import subprocess
import sys
from datetime import date, timedelta

from twenty_client import Twenty

RESEND_ACCOUNT = "ca_b9CqgvdD35Z6"
OUR_DOMAIN = "theoforgesolutions.com"

INTERNAL_MAILBOXES = ("konan.rudolph@gmail.com", "konan.rudolph@proton.me")


def strip_addr(value: str) -> str:
    value = (value or "").strip()
    if "<" in value and ">" in value:
        value = value[value.index("<") + 1:value.index(">")]
    return value.strip().lower()


def is_internal(addr: str) -> bool:
    a = strip_addr(addr)
    if "@" not in a:
        return False
    local, _, domain = a.partition("@")
    for box in INTERNAL_MAILBOXES:
        bl, _, bd = box.partition("@")
        if domain == bd and (local == bl or local.startswith(bl + "+")):
            return True
    # our own receiving addresses (inbound tests, aliases)
    if domain == OUR_DOMAIN or domain.endswith("." + OUR_DOMAIN):
        return True
    return False


def resend_sends(days: int) -> list[dict]:
    """Resend's `after` is a pagination cursor (an email id), not a date, so pull the
    most recent page and filter by created_at here."""
    payload = json.dumps({"limit": 100})
    out = subprocess.run(
        ["composio", "execute", "RESEND_LIST_EMAILS", "--account", RESEND_ACCOUNT, "-d", payload],
        capture_output=True, text=True, timeout=120,
    ).stdout
    try:
        parsed = json.loads(out)
    except Exception:
        raise SystemExit("could not parse Resend response: " + out[:300])
    data = parsed.get("data") or {}
    rows = data.get("data") if isinstance(data, dict) else data
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    return [r for r in (rows or []) if (r.get("created_at") or "")[:10] >= cutoff]


def sent_note_markdown() -> str:
    c = Twenty()
    blob = []
    for note in c.list_objects("notes", {"limit": 200}):
        title = note.get("title") or ""
        if title.startswith("Sent:"):
            body = (note.get("bodyV2") or {}).get("markdown") or ""
            blob.append(title + "\n" + body)
    return "\n".join(blob)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    args = ap.parse_args()

    sends = resend_sends(args.days)
    brand = [s for s in sends if OUR_DOMAIN in strip_addr(s.get("from") or "")]
    lead_facing, internal = [], []
    for s in brand:
        recipients = s.get("to") or []
        if all(is_internal(r) for r in recipients) and recipients:
            internal.append(s)
        else:
            lead_facing.append(s)

    notes_blob = sent_note_markdown()
    documented, undocumented = [], []
    for s in lead_facing:
        keys = [k for k in (s.get("message_id"), s.get("id")) if k]
        hit = any(k in notes_blob for k in keys)
        (documented if hit else undocumented).append({
            "to": s.get("to"), "subject": s.get("subject"), "message_id": s.get("message_id"),
            "resend_id": s.get("id"), "at": s.get("created_at"), "last_event": s.get("last_event"),
        })

    summary = {
        "window_days": args.days,
        "brand_sends": len(brand),
        "internal_to_konan": len(internal),
        "lead_facing": len(lead_facing),
        "documented": len(documented),
        "undocumented": len(undocumented),
        "undocumented_sends": undocumented,
    }
    print(json.dumps(summary, indent=2))
    return 1 if undocumented else 0


if __name__ == "__main__":
    sys.exit(main())
