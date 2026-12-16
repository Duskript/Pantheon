#!/usr/bin/env python3
"""Import a lead CSV (shops + solo artists) into Twenty as directory-mode contacts.

One row becomes three linked records:

    company  name, domain, address
    person   name, phone, email, instagram/facebook link, companyId
    note     why this lead + every contact channel on file, attached to the
             person AND the company through a noteTarget row

No opportunity is created. A cold lead is not a deal; deals come after a real
conversation. `relationshipType` defaults to PROSPECT — a target we intend to
pitch, never CLIENT (reserved for signed work) and never DIRECTORY (people we
actually met).

Idempotency rules, in order:
    company  exact name (case-insensitive), then domain
    person   email, then phone, then full name inside the same company

So re-running the same CSV after a partial failure creates nothing new, and a
row with no phone and no email (DM-only solo artist) still matches its person
by name instead of forking a duplicate.

Usage:
    python3 lead_list_import.py leads.csv --dry-run
    python3 lead_list_import.py leads.csv --list-date 2026-12-07
    python3 lead_list_import.py leads.csv --relationship DIRECTORY

Expected columns (extra columns are ignored):
    business,type,city,address,phone,email,instagram,website,why_prospect
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from twenty_client import Twenty, TwentyError  # noqa: E402

DASH = "—"
EMPTY_TOKENS = {DASH, "-", "--", "n/a", "N/A", "none"}


def clean(value: str | None) -> str:
    """Strip a CSV cell, collapsing placeholder dashes to an empty string."""
    value = (value or "").strip()
    return "" if value in EMPTY_TOKENS else value


def split_business(business: str) -> tuple[str, str]:
    """'A.M. Ink — Alex Morrison' -> ('A.M. Ink', 'Alex Morrison').

    Rows that name a person after an em dash carry both the org and the human;
    rows without one are shop-only entries with no named contact on file.
    """
    parts = [p.strip() for p in re.split(r"\s+[—-]\s+", business) if p.strip()]
    if len(parts) >= 2:
        return parts[0], " ".join(parts[1:])
    return business.strip(), ""


def normalise_phone(raw: str) -> str:
    """Return a bare 10-digit US number, or '' when the cell is not a number."""
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits if len(digits) == 10 else ""


def parse_instagram(raw: str) -> tuple[str, str]:
    """'@handle' -> ('Instagram', 'instagram.com/handle'); 'FB: name' -> Facebook."""
    raw = clean(raw)
    if not raw:
        return "", ""
    if raw.lower().startswith("fb:"):
        handle = raw.split(":", 1)[1].strip().lstrip("@")
        return "Facebook", f"facebook.com/{handle}"
    return "Instagram", f"instagram.com/{raw.lstrip('@')}"


def parse_address(street_raw: str, city: str) -> dict[str, str]:
    """Build the company address block; drop 'see site' placeholders."""
    street = clean(street_raw)
    if street.lower().startswith("(see"):
        street = ""
    city = clean(city)
    return {
        "addressStreet1": street,
        "addressCity": city,
        "addressState": "ID" if city else "",
        "addressCountry": "United States" if city else "",
    }


def note_markdown(row: dict[str, Any], org: str, person_name: str, ig_label: str, ig_url: str) -> str:
    """The audit trail: why this lead, every channel, and that nothing was sent."""
    lines = [
        f"**Cold lead — flash storefront outreach list ({clean(row.get('_list_date'))})**",
        "",
    ]
    if clean(row.get("why_prospect")):
        lines += [clean(row["why_prospect"]), ""]
    lines.append("**Contact channels**")
    if clean(row.get("phone")):
        lines.append(f"- Phone: {clean(row['phone'])}")
    if clean(row.get("email")):
        lines.append(f"- Email: {clean(row['email'])}")
    if ig_url:
        lines.append(f"- {ig_label}: {ig_url}")
    if clean(row.get("website")):
        lines.append(f"- Website: {clean(row['website'])}")
    if clean(row.get("address")):
        lines.append(f"- Address: {clean(row['address'])}, {clean(row.get('city'))} ID")
    if clean(row.get("type")):
        lines.append(f"- Type: {clean(row['type'])}")
    lines += [
        "",
        "**Status:** not contacted. No call, DM, or email has been sent — outreach needs Konan's go.",
    ]
    if person_name and person_name != org:
        lines.append(f"**Named contact:** {person_name}")
    return "\n".join(lines)


def load_rows(csv_path: str, limit: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with open(csv_path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            rows.append({k.strip(): (v or "").strip() for k, v in row.items() if k})
    return rows[:limit] if limit else rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("csv_path")
    ap.add_argument("--dry-run", action="store_true", help="match only, write nothing")
    ap.add_argument("--relationship", default="PROSPECT", help="relationshipType for new people")
    ap.add_argument("--list-date", default="", help="date the list was built, e.g. 2026-12-07")
    ap.add_argument("--note-title-prefix", default="Flash storefront outreach")
    ap.add_argument("--limit", type=int, default=0, help="import only the first N rows")
    args = ap.parse_args()

    rows = load_rows(args.csv_path, args.limit)
    client = Twenty()

    companies = client.list_objects("companies", {"limit": 200})
    people = client.list_objects("people", {"limit": 200})
    by_company = {(c.get("name") or "").strip().lower(): c for c in companies}
    by_domain = {
        ((c.get("domainName") or {}).get("primaryLinkUrl") or "")
        .strip()
        .lower()
        .replace("https://", "")
        .replace("http://", "")
        .strip("/"): c
        for c in companies
    }
    by_email = {
        ((p.get("emails") or {}).get("primaryEmail") or "").strip().lower(): p
        for p in people
        if (p.get("emails") or {}).get("primaryEmail")
    }
    by_phone = {
        ((p.get("phones") or {}).get("primaryPhoneNumber") or "").strip(): p
        for p in people
        if (p.get("phones") or {}).get("primaryPhoneNumber")
    }
    by_name: dict[str, list[dict]] = {}
    for existing in people:
        name_block = existing.get("name") or {}
        full = " ".join(
            part for part in (name_block.get("firstName"), name_block.get("lastName")) if part
        ).strip().lower()
        if full:
            by_name.setdefault(full, []).append(existing)

    results: list[dict[str, Any]] = []
    for row in rows:
        row["_list_date"] = args.list_date
        business = clean(row.get("business"))
        org, named = split_business(business)
        domain = (
            clean(row.get("website")).replace("https://", "").replace("http://", "").strip("/")
        )
        phone = normalise_phone(row.get("phone", ""))
        email = clean(row.get("email"))
        ig_label, ig_url = parse_instagram(row.get("instagram", ""))
        person_name = named or org
        first, _, last = person_name.partition(" ")
        entry: dict[str, Any] = {"business": business, "company": org, "person": person_name}

        company = by_company.get(org.lower()) or (by_domain.get(domain.lower()) if domain else None)
        person = (by_email.get(email.lower()) if email else None) or (
            by_phone.get(phone) if phone else None
        )
        if person is None:
            person = next(
                (
                    candidate
                    for candidate in by_name.get(person_name.lower(), [])
                    if company is None
                    or not candidate.get("companyId")
                    or candidate.get("companyId") == company.get("id")
                ),
                None,
            )
        entry["company_action"] = "exists" if company else "create"
        entry["person_action"] = "exists" if person else "create"

        if args.dry_run:
            results.append(entry)
            continue

        if not company:
            payload: dict[str, Any] = {"name": org}
            if domain:
                payload["domainName"] = {"primaryLinkUrl": domain, "primaryLinkLabel": ""}
            payload["address"] = parse_address(row.get("address", ""), row.get("city", ""))
            company = client.create("companies", payload)
            by_company[org.lower()] = company
        entry["company_id"] = company["id"]

        if not person:
            job_title = (
                "Tattoo artist (solo)"
                if clean(row.get("type")).lower() == "solo"
                else "Shop contact — name unknown"
            )
            payload = {
                "name": {"firstName": first, "lastName": last},
                "companyId": company["id"],
                "jobTitle": job_title,
                "relationshipType": args.relationship,
            }
            if email:
                payload["emails"] = {"primaryEmail": email}
            if phone:
                payload["phones"] = {
                    "primaryPhoneNumber": phone,
                    "primaryPhoneCountryCode": "US",
                }
            if ig_url:
                payload["linkedinLink"] = {"primaryLinkLabel": ig_label, "primaryLinkUrl": ig_url}
            person = client.create("people", payload)
            if email:
                by_email[email.lower()] = person
            if phone:
                by_phone[phone] = person
            by_name.setdefault(person_name.lower(), []).append(person)
        entry["person_id"] = person["id"]

        # A note is a distinct record per list run: the title carries the org so a
        # re-run appends a second, dated note rather than silently rewriting the first.
        title = f"{args.note_title_prefix} — {org} ({clean(row.get('city'))})"
        note = client.create(
            "notes",
            {
                "title": title,
                "bodyV2": {"markdown": note_markdown(row, org, person_name, ig_label, ig_url)},
            },
        )
        join = client.create(
            "noteTargets",
            {
                "noteId": note["id"],
                "targetPersonId": person["id"],
                "targetCompanyId": company["id"],
            },
        )
        entry["note_id"] = note["id"]
        entry["note_target_id"] = join.get("id")
        results.append(entry)

    print(json.dumps({"count": len(results), "dry_run": args.dry_run, "leads": results}, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except TwentyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
