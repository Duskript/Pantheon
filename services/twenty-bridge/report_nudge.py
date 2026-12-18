#!/usr/bin/env python3
"""The day-3 follow-up nudge for the Unbillable Hours Report.

## Purpose

One nudge, three business days after `reportSentAt`, only when `reportRepliedAt`
is empty and `reportNudgedAt` is unset. Copy and tier rules live in Kairos's
nudge deck (`theoforge-report-nudge-copy.md`); this script only renders it.

## Rules

- **One nudge, then stop.** `reportNudgedAt` is written on send and the person
  drops off the due list.
- **Same thread.** Sends `In-Reply-To` and `References` set to `reportMessageId`
  (the Message-ID Resend reported for the report), so it lands under the report
  in Gmail/Outlook/Apple Mail. No `reportMessageId` => refuse, do not send a
  fresh thread.
- **Same bucket the report named.** Reads `reportBucket` (falling back to the
  largest bucket by minutes). A report that was overridden still gets the right
  bucket back.
- **Tiers.** `1to40` gets four bucket variants; `over40` gets the single
  "full map" note; `under1` gets nothing and is skipped.
- **Nothing sends without `--send`.** `--list` is read-only and shows who is due.

## Usage

    python3 report_nudge.py --list                     # due + pending, read-only
    python3 report_nudge.py --person-id <uuid>         # show what would go
    python3 report_nudge.py --person-id <uuid> --send  # send + record reportNudgedAt
    python3 report_nudge.py --person-id <uuid> --send --dry-run  # validate payload only
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta, timezone

# ## Shared send helpers from `report_assembler`
#
# The report and the nudge leave through the same Composio Resend connection:
# `_composio` executes the tool, `SEND_SLUG` is `RESEND_SEND_EMAIL`, and
# `SEND_FROM` / `SEND_REPLY_TO` carry the brand address + proton reply-to.
# `assemble` is imported to rebuild the report subject for `Re:` threading.

# ## Shared send + CRM helpers from `report_assembler`
#
# - `_composio`, `SEND_SLUG`, `SEND_FROM`, `SEND_REPLY_TO`: the same Resend send
#   path the report uses, so the nudge threads under the report.
# - `log_outbound`: writes the timeline Note + `noteTarget` that documents the
#   outbound email on the person (Konan: every outbound email is in the CRM).
# - `assemble`: rebuilds the report subject so the nudge can send `Re: <subject>`.

from twenty_client import Twenty, TwentyError
from report_assembler import (
    OWNER_NAME,
    SEND_ACCOUNT,
    SEND_FROM,
    SEND_REPLY_TO,
    SEND_SLUG,
    _composio,
    _int,
    assemble,
    first_name,
    fmt_num,
    log_outbound,
    tier_from_field,
)

NUDGE_DAYS = 3
BUCKETS = ("quick", "quote", "invoice", "retype")

NUDGE_1TO40 = {
    "quick": (
        "the quick questions one, if you want to start without us",
        "Your report put quick questions at the top. One place questions go, one window a day "
        "to answer them, and the page of answers you already give ten times a week.",
    ),
    "quote": (
        "the proposals one, if you want to start without us",
        "Your report put proposals at the top. Start from your last five, set a price band "
        "once, and the proposal goes out the same day.",
    ),
    "invoice": (
        "the invoicing one, if you want to start without us",
        "Your report put invoicing at the top. Invoices out the day the work closes, chasing on "
        "a schedule you approve once: day 7, day 14, a call on day 30.",
    ),
    "retype": (
        "the re-typing one, if you want to start without us",
        "Your report put re-typing at the top. One place each client's details live, and the "
        "other tools read from it instead of asking you again.",
    ),
}


def add_business_days(start: date, n: int) -> date:
    d = start
    left = n
    while left > 0:
        d = d + timedelta(days=1)
        if d.weekday() < 5:
            left -= 1
    return d


def _parse_dt(value) -> datetime | None:
    if not value:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(str(value)[:26], fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def biggest_bucket(p: dict) -> str:
    mins = {
        "quick": _int(p.get("hoursQuickMin")),
        "quote": _int(p.get("hoursQuoteMin")),
        "invoice": _int(p.get("hoursInvoiceMin")),
        "retype": _int(p.get("hoursRetypeMin")),
    }
    return max(mins, key=lambda k: mins[k]) or "quick"


def nudge_message(p: dict, threading: bool = True) -> dict | None:
    """Render subject/body for one person. Returns None when tier is under1 (no nudge).

    ## Subject: `Re:` the report by default

    Verified in Gmail 2026-12-17: `In-Reply-To`/`References` alone do NOT merge the
    nudge into the report's thread when the subject differs — Gmail splits it into
    a new thread. With the subject set to `Re: <report subject>` plus the same
    `References`, Gmail puts it in the report's thread. `threading=False` restores
    Kairos's standalone subject (new thread in Gmail).
    """
    hours = p.get("unbillableHoursWeek")
    hours = float(hours) if hours not in (None, "") else 0.0
    tier = tier_from_field(p.get("hoursTier"), hours)
    if tier == "under1":
        return None
    who = first_name(p)
    # ## Bucket the report named
    # `reportBucket` is written at send time by `report_assembler.py`, so an
    # `--override-bucket` run is respected here; fall back to the largest bucket.
    report_bucket = p.get("reportBucket") or ""
    bucket = report_bucket if report_bucket in BUCKETS else biggest_bucket(p)
    if tier == "over40":
        own_subject = "the full map, if you want it"
        body = (
            f"{who},\n\n"
            f"Your report said {fmt_num(hours)} hours a week is a staffing problem, not a time "
            "problem. That's still the read.\n\n"
            "If you want the full map of what to cut, reply and we'll walk through it.\n\n"
            f"{OWNER_NAME}\n"
        )
    else:
        own_subject, opener = NUDGE_1TO40[bucket]
        body = (
            f"{who},\n\n"
            f"{opener}\n\n"
            "If you'd rather we set it up, reply and we'll tell you what that looks like.\n\n"
            f"{OWNER_NAME}\n"
        )

    subject = own_subject
    if threading:
        try:
            subject = "Re: " + assemble(p)["subject"]
        except ValueError:
            subject = own_subject
    return {"tier": tier, "bucket": bucket, "subject": subject, "body": body}


def due_date(p: dict) -> date | None:
    sent = _parse_dt(p.get("reportSentAt"))
    if not sent:
        return None
    return add_business_days(sent.date(), NUDGE_DAYS)


def eligibility(p: dict) -> dict:
    """Is this person due a nudge? Returns `{eligible, reason, due}`.

    ## Gate order
    1. `reportRepliedAt` set -> "already replied" (a recorded reply wins over
       everything; it must never come back as a nudge candidate)
    2. `reportSentAt` missing -> "no reportSentAt"
    3. `reportNudgedAt` set -> "already nudged" (one nudge, then stop)
    4. `reportMessageId` missing -> cannot thread under the report
    5. tier `under1` -> no nudge
    6. due date = `reportSentAt` + 3 business days; not due until then
    """
    info = {"eligible": False, "due": None, "reason": ""}
    if p.get("reportRepliedAt"):
        info["reason"] = "already replied"
        return info
    if not p.get("reportSentAt"):
        info["reason"] = "no reportSentAt"
        return info
    if p.get("reportNudgedAt"):
        info["reason"] = "already nudged"
        return info
    if not p.get("reportMessageId"):
        info["reason"] = "no reportMessageId to thread under"
        return info
    msg = nudge_message(p)
    if msg is None:
        info["reason"] = "tier under1 gets no nudge"
        return info
    due = due_date(p)
    info["due"] = due.isoformat() if due else None
    if due is None:
        info["reason"] = "unparseable reportSentAt"
        return info
    if due > date.today():
        info["reason"] = f"not due until {due.isoformat()}"
        return info
    info["eligible"] = True
    info["reason"] = "due"
    return info


def nudge_payload(p: dict, msg: dict) -> dict:
    headers = {}
    mid = p.get("reportMessageId")
    if mid:
        headers["In-Reply-To"] = mid
        headers["References"] = mid
    return {
        "from": SEND_FROM,
        "to": ((p.get("emails") or {}).get("primaryEmail")) or "",
        "subject": msg["subject"],
        "text": msg["body"],
        "reply_to": SEND_REPLY_TO,
        "headers": headers,
    }


def nudge_note_title(msg: dict) -> str:
    """Timeline title for a sent nudge: `Sent: nudge (quick)` (Rheta's sequence format)."""
    return f"Sent: nudge ({msg['bucket']})"


def reply_note_title(p: dict) -> str:
    """Timeline title for a hand reply recorded from proton: `Replied: report (1to40, quick)`."""
    hours = p.get("unbillableHoursWeek")
    hours = float(hours) if hours not in (None, "") else 0.0
    tier = tier_from_field(p.get("hoursTier"), hours)
    rb = p.get("reportBucket") or ""
    bucket = rb if rb in BUCKETS else biggest_bucket(p)
    return f"Replied: report ({tier}, {bucket})"


def mark_replied(c: Twenty, p: dict) -> dict:
    """Record a hand reply from proton: set `reportRepliedAt` + write a `Replied:` note.

    ## Why
    Kairos/Rheta: the reply is the one message in the sequence a human types, and
    it leaves from proton — outside Resend's log, so `audit_outbound.py` cannot see
    it. Setting `reportRepliedAt` stops the day-3 nudge, and the note keeps the CRM
    sequence readable: `Sent: report (...)`, `Sent: nudge (...)`, `Replied: report (...)`.

    ## Idempotent
    An already-set `reportRepliedAt` is left alone (a second reply in the thread
    does not need a second field write).
    """
    if p.get("reportRepliedAt"):
        return {"ok": True, "skipped": True, "reason": "reportRepliedAt already set",
                "reportRepliedAt": p.get("reportRepliedAt")}
    replied_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    c.request("PATCH", f"/rest/people/{p['id']}", body={"reportRepliedAt": replied_at})
    # Read back: a 200 on PATCH is not proof the field landed.
    back = c.request("GET", f"/rest/people/{p['id']}")
    row: dict = {}
    if isinstance(back, dict):
        data_back = back.get("data")
        if isinstance(data_back, dict):
            person_back = data_back.get("person")
            if isinstance(person_back, dict):
                row = person_back
    note = log_outbound(c, p["id"], reply_note_title(p), [
        "Channel: hand reply from Konan's proton inbox (not Resend; outside audit_outbound.py)",
        "From: konan.rudolph@proton.me",
        f"To: {(p.get('emails') or {}).get('primaryEmail')}",
        f"Recorded: {replied_at}",
        f"Tier: {p.get('hoursTier')} | Bucket: {p.get('reportBucket')}",
    ])
    return {"ok": True, "reportRepliedAt": row.get("reportRepliedAt"),
            "recorded": bool(row.get("reportRepliedAt")), "crm_note": note}


def send_nudge(c: Twenty, p: dict, msg: dict, account: str, dry_run: bool=False) -> dict:
    payload = nudge_payload(p, msg)
    if dry_run:
        res = _composio(SEND_SLUG, account, payload, dry_run=True)
        return {"ok": bool(res.get("successful")), "dry_run": True, "payload": payload}
    res = _composio(SEND_SLUG, account, payload)
    if not res.get("successful"):
        return {"ok": False, "error": str(res.get("error"))[:300]}
    data = res.get("data") if isinstance(res.get("data"), dict) else {}
    email_id = data.get("id")
    nudged_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    c.request("PATCH", f"/rest/people/{p['id']}", body={"reportNudgedAt": nudged_at})
    # Read back: a 200 on PATCH is not proof the nudge flag landed.
    back = c.request("GET", f"/rest/people/{p['id']}")
    data_back = back.get("data") if isinstance(back.get("data"), dict) else {}
    row = data_back.get("person") if isinstance(data_back.get("person"), dict) else {}
    # ## CRM documentation (Konan): the nudge leaves a note on the person too
    # Same shape as the report note: the send record plus the text that went out,
    # with the In-Reply-To message id so the thread link is visible in the CRM.
    # Title: `Sent: nudge (quick)` — Rheta's sequence format beside the report note.
    note = log_outbound(
        c,
        p["id"],
        nudge_note_title(msg),
        [
            f"Channel: email via Resend (Composio `{account}`)",
            f"From: {SEND_FROM}",
            f"To: {(p.get('emails') or {}).get('primaryEmail')}",
            f"Subject: {msg['subject']}",
            f"Reply-To: {SEND_REPLY_TO}",
            f"In-Reply-To: {p.get('reportMessageId') or '(none: sent as a new thread)'}",
            f"Sent: {nudged_at}",
            f"Resend email id: {email_id}",
            f"Tier: {msg['tier']} | Bucket: {msg['bucket']}",
            "",
            "---",
            "",
            msg["body"],
        ],
    )
    return {
        "ok": True,
        "email_id": email_id,
        "reportNudgedAt": row.get("reportNudgedAt"),
        "recorded": bool(row.get("reportNudgedAt")),
        "crm_note": note,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Day-3 nudge for the Unbillable Hours Report")
    ap.add_argument("--list", action="store_true", help="read-only: who is due / pending (default)")
    ap.add_argument("--person-id")
    ap.add_argument("--email")
    ap.add_argument("--send", action="store_true", help="actually send (otherwise preview only)")
    ap.add_argument("--dry-run", action="store_true", help="with --send: validate payload via Composio, send nothing")
    ap.add_argument("--account", default=SEND_ACCOUNT)
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--own-subject", action="store_true",
                    help="use the standalone nudge subject (Gmail will show a NEW thread) "
                         "instead of `Re: <report subject>` which stays in the report's thread")
    ap.add_argument("--mark-replied", action="store_true",
                    help="record a hand reply from proton: sets reportRepliedAt and writes a "
                         "`Replied: report (tier, bucket)` note so the sequence reads as one")
    args = ap.parse_args()

    c = Twenty()

    if args.list or (not args.person_id and not args.email):
        rows = c.list_objects("people", {"limit": args.limit})
        out = []
        for p in rows:
            e = eligibility(p)
            if e["reason"] in ("no reportSentAt",):
                continue
            out.append({
                "person_id": p["id"],
                "name": ((p.get("name") or {}).get("firstName") or ""),
                "email": (p.get("emails") or {}).get("primaryEmail"),
                "eligible": e["eligible"],
                "due": e["due"],
                "reason": e["reason"],
                "tier": p.get("hoursTier"),
                "bucket": p.get("reportBucket"),
            })
        print(json.dumps({"ok": True, "count": len(out),
                          "eligible": sum(1 for x in out if x["eligible"]), "people": out}, indent=2))
        return 0

    if args.person_id:
        payload = c.request("GET", f"/rest/people/{args.person_id}")
        data = payload.get("data") or {}
        p = data.get("person") or (next(iter(data.values())) if data else None)
    else:
        p = c.first("people", "emails.primaryEmail", args.email)
    if not p:
        print(json.dumps({"ok": False, "error": "person not found"}))
        return 2

    # ## Hand reply recording (`--mark-replied`)
    # Record that Konan answered from proton: sets `reportRepliedAt` (takes the person
    # off the nudge list) and writes the `Replied:` note beside the Sent notes.
    if args.mark_replied:
        out = mark_replied(c, p)
        print(json.dumps({"person_id": p["id"], **out}, indent=2))
        return 0 if out.get("ok") else 1

    e = eligibility(p)
    # ## Subject mode
    # Default (`threading=True`): subject = `Re: <report subject>` so Gmail keeps the
    # nudge in the report's thread (verified 2026-12-17: `In-Reply-To`/`References`
    # with a *different* subject lands in a NEW Gmail thread). `--own-subject`
    # restores Kairos's standalone subject, at the cost of a separate thread.
    msg = nudge_message(p, threading=not args.own_subject)
    if msg is None:
        print(json.dumps({"ok": False, "error": "no nudge for this tier", "eligibility": e}))
        return 3
    if not e["eligible"] and args.send:
        print(json.dumps({"ok": False, "error": f"not eligible: {e['reason']}", "eligibility": e}))
        return 3

    if not args.send:
        print(json.dumps({"ok": True, "eligibility": e, "subject": msg["subject"],
                          "tier": msg["tier"], "bucket": msg["bucket"],
                          "payload": nudge_payload(p, msg)}, indent=2))
        return 0

    out = send_nudge(c, p, msg, args.account, dry_run=args.dry_run)
    print(json.dumps({"ok": out.get("ok", False), "person_id": p["id"],
                      "subject": msg["subject"], **out}, indent=2))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
