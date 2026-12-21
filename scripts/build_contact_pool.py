#!/usr/bin/env python3
"""Build the non-Instagram contact pool (phone + email) for the scraped companies.

## Why

Konan: for the companies without an Instagram handle, look for emails and phone
numbers so we can reach them by text or email. Sellbird's gmaps data already
has a phone for most; the email scan (`email-scan-<date>.csv`) has the website
addresses. This merges both, strips template/vendor junk emails, maps verticals
and flags holds.

Outputs:
  ~/athenaeum/Codex-God-Mercer/outreach/contact-pool.json
  ~/athenaeum/Codex-God-Mercer/outreach/contact-pool-2026-12-21.csv
"""
from __future__ import annotations

import csv
import json
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, "/home/konan/pantheon/scripts")
from build_outreach_queue import HOLD, INDUSTRY_TO_VERTICAL, _slug  # noqa: E402

OUT = Path("/home/konan/athenaeum/Codex-God-Mercer/outreach")
DB = "/home/konan/pantheon/services/sellbird/data/sellbird.db"

# Addresses that came from site templates, agencies or vendors rather than the business.
JUNK_EMAILS = {
    "johndoe@johndoe.com", "johndoe@gmail.com", "customers@radioshack.com",
    "dealers@radioshack.com", "salesforce_partner1@outsource.unicomer.com",
    "design@latinbranding.com", "tsesupport@telusagcg.com", "dave@lab6.com",
    "info@indiantypefoundry.com", "matchbox@jiffylube.com",
    "lstcpocatello.109@lesschwab.com", "support@tattme.app",
}
PERSONAL_DOMAINS = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "ymail.com",
                    "msn.com", "aol.com", "icloud.com", "srv.net", "cableone.net", "qq.com"}


def clean_emails(raw: str) -> list[str]:
    out = []
    for e in (raw or "").split(";"):
        e = e.strip().lower()
        if not e or e in JUNK_EMAILS or e in out:
            continue
        out.append(e)
    return out


def pick_primary(emails: list[str], website: str) -> str:
    if not emails:
        return ""
    dom = re.sub(r"^https?://", "", (website or "").lower()).split("/")[0].replace("www.", "")
    for e in emails:
        if dom and e.split("@")[-1] == dom:
            return e
    for e in emails:
        if e.split("@")[-1] not in PERSONAL_DOMAINS:
            return e
    return emails[0]


def main() -> int:
    con = sqlite3.connect(DB)
    rows = con.execute(
        "select name, industry, location, phone, website from companies where created_at >= '2026-12-19'"
    ).fetchall()

    queue = json.loads((OUT / "queue.json").read_text())
    with_ig = {q["name"].lower() for q in queue}

    emails_by_name: dict[str, list[str]] = {}
    scan = OUT / "email-scan-2026-12-21.csv"
    if scan.is_file():
        for r in csv.DictReader(scan.open()):
            emails_by_name[r["name"].lower()] = clean_emails(r.get("emails", ""))

    pool = []
    for name, industry, location, phone, website in rows:
        if name.lower() in with_ig:
            continue
        em = emails_by_name.get(name.lower(), [])
        vertical = INDUSTRY_TO_VERTICAL.get((industry or "").strip().lower(), "")
        pool.append({
            "name": name, "industry": industry, "vertical": vertical,
            "city": location or "", "phone": (phone or "").strip(),
            "emails": em,
            "primary_email": pick_primary(em, website or ""),
            "website": website or "",
            "has_phone": bool((phone or "").strip()),
            "has_email": bool(em),
            "hold": HOLD.get(vertical, ""),
        })

    pool.sort(key=lambda p: (bool(p["hold"]), not p["has_email"], p["name"].lower()))

    out_json = OUT / "contact-pool.json"
    out_json.write_text(json.dumps(pool, indent=2), encoding="utf-8")
    out_csv = OUT / "contact-pool-2026-12-21.csv"
    with out_csv.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["name", "vertical", "industry", "city", "phone", "primary_email", "all_emails",
                    "website", "hold"])
        for p in pool:
            w.writerow([p["name"], p["vertical"], p["industry"], p["city"], p["phone"],
                        p["primary_email"], "; ".join(p["emails"]), p["website"], p["hold"]])

    open_pool = [p for p in pool if not p["hold"]]
    print(json.dumps({
        "total": len(rows), "with_ig": len(with_ig), "no_ig": len(pool),
        "no_ig_open": len(open_pool),
        "no_ig_phone": sum(1 for p in pool if p["has_phone"]),
        "no_ig_email": sum(1 for p in pool if p["has_email"]),
        "no_ig_both": sum(1 for p in pool if p["has_phone"] and p["has_email"]),
        "no_ig_neither": sum(1 for p in pool if not p["has_phone"] and not p["has_email"]),
        "open_with_email": sum(1 for p in open_pool if p["has_email"]),
        "open_with_phone": sum(1 for p in open_pool if p["has_phone"]),
        "open_held": len(pool) - len(open_pool),
        "wrote": str(out_json),
    }, indent=2))
    print("\nNon-hold companies with email:")
    for p in open_pool:
        if p["has_email"]:
            print(f"- {p['name']} | {p['vertical']} | {p['primary_email']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
