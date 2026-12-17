#!/usr/bin/env python3
"""Record the actual unbillable hours measured on the report call.

Fill-only by default: an existing hoursActualWeek is never overwritten without --force,
so a repeat call or a rough guess cannot replace a real number.

Usage:
  record_actuals.py --email jane@firm.com --hours 4.5 [--on 2026-12-18] [--force] [--dry-run]
  record_actuals.py --person-id <uuid> --hours 4.5
"""
import argparse
import json
import sys
from datetime import date

from twenty_client import Twenty, TwentyError


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--email")
    ap.add_argument("--person-id")
    ap.add_argument("--hours", type=float, required=True, help="actual unbillable hours per week")
    ap.add_argument("--on", default=date.today().isoformat(), help="date the actual was measured (YYYY-MM-DD)")
    ap.add_argument("--force", action="store_true", help="overwrite an existing hoursActualWeek")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.email and not args.person_id:
        ap.error("--email or --person-id is required")

    c = Twenty()
    person = None
    if args.person_id:
        payload = c.request("GET", f"/rest/people/{args.person_id}")
        data = payload.get("data") or {}
        person = data.get("person") or (next(iter(data.values())) if data else None)
    else:
        person = c.first("people", "emails.primaryEmail", args.email)
    if not person:
        print(json.dumps({"ok": False, "error": "person not found"}))
        return 2

    current = person.get("hoursActualWeek")
    if current not in (None, "") and not args.force:
        print(json.dumps({"ok": True, "action": "skipped", "reason": "hoursActualWeek already set",
                          "person_id": person["id"], "hoursActualWeek": current,
                          "hoursActualOn": person.get("hoursActualOn")}))
        return 0

    body = {"hoursActualWeek": args.hours, "hoursActualOn": args.on}
    if args.dry_run:
        print(json.dumps({"ok": True, "action": "dry-run", "person_id": person["id"], "would_patch": body}))
        return 0
    try:
        c.request("PATCH", f"/rest/people/{person['id']}", body=body)
    except TwentyError as e:
        print(json.dumps({"ok": False, "error": str(e)[:300]}))
        return 1

    # read back
    payload = c.request("GET", f"/rest/people/{person['id']}")
    data = payload.get("data") or {}
    back = data.get("person") or (next(iter(data.values())) if data else {})
    print(json.dumps({"ok": True, "action": "updated", "person_id": person["id"],
                      "hoursActualWeek": back.get("hoursActualWeek"),
                      "hoursActualOn": back.get("hoursActualOn"),
                      "quoted": back.get("unbillableHoursWeek"),
                      "tier": back.get("hoursTier")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
