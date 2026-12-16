#!/usr/bin/env python3
"""Mirror a Twenty person into Konan's Google Contacts (People API via Composio).

Twenty stays the source of truth. This script is the one-way mirror that puts the
card on the phone: names, company, title, email, phone, links, and a biography
line carrying how/where the card was captured.

Idempotent: match on email, then phone digits, then exact full name. A match is
updated in place (People API `updateContact` with the live etag) instead of
creating a second copy of the same human.

Usage:
    contacts_push.py --person-id <uuid>          # one CRM person
    contacts_push.py --email a@b.com             # resolve by email
    contacts_push.py --name "Doug Chambers"      # resolve by name
    contacts_push.py --backfill [--limit N]      # everyone with an email/phone
    contacts_push.py --person-id <uuid> --dry-run

Exit codes: 0 pushed/skipped, 1 error, 3 dry-run (nothing written).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from twenty_client import Twenty, TwentyError  # noqa: E402

COMPOSIO_BIN = os.environ.get("COMPOSIO_BIN", "/home/konan/.local/bin/composio")
PERSON_FIELDS = "names,emailAddresses,phoneNumbers,organizations,urls,addresses,biographies,memberships"
DEFAULT_COUNTRY_CALLING = {"US": "+1", "CA": "+1", "GB": "+44", "AU": "+61", "NZ": "+64",
                           "IE": "+353", "MX": "+52", "DE": "+49", "FR": "+33", "IN": "+91"}


class ContactsError(RuntimeError):
    pass


def composio(slug: str, payload: dict) -> dict:
    """Run one Composio tool and return its `data` object."""
    proc = subprocess.run(
        [COMPOSIO_BIN, "execute", slug, "-d", json.dumps(payload)],
        capture_output=True,
        text=True,
        timeout=180,
    )
    out = (proc.stdout or "").strip()
    if not out:
        raise ContactsError(f"{slug}: empty output (rc={proc.returncode}) {proc.stderr[:300]}")
    try:
        body = json.loads(out)
    except json.JSONDecodeError:
        # Composio sometimes prints a human line before the JSON body.
        start = out.find("{")
        if start < 0:
            raise ContactsError(f"{slug}: non-JSON output: {out[:300]}") from None
        body = json.loads(out[start:])
    if not body.get("successful"):
        raise ContactsError(f"{slug} failed: {json.dumps(body.get('error'))[:400]}")
    return body.get("data") or {}


def digits(value: str) -> str:
    return re.sub(r"\D", "", value or "")


def phone_e164(number: str, iso_country: str) -> str:
    """Return an E.164-looking number; Google canonicalises it on write.

    Twenty stores the number and the ISO-2 country separately, and a card rarely
    prints the country code. People API accepts a bare local number, but the
    phone dialer then cannot tell whether 2083171683 is Boise or somewhere in
    Asia, so prefix the calling code when we know it. Never guess: an unknown
    country leaves the number exactly as printed rather than inventing a "+1".
    """
    number = (number or "").strip()
    if not number:
        return ""
    if number.startswith("+"):
        return number
    local = digits(number)
    calling = DEFAULT_COUNTRY_CALLING.get((iso_country or "").upper(), "")
    if not calling:
        return number
    if calling == "+1" and len(local) == 11 and local.startswith("1"):
        local = local[1:]
    return f"{calling}{local}"


def company_name(client: Twenty, company_id: str | None) -> str:
    if not company_id:
        return ""
    try:
        rec = client.request("GET", f"/rest/companies/{company_id}").get("data", {})
    except TwentyError:
        return ""
    if isinstance(rec, dict):
        rec = rec.get("company") or rec
    return (rec or {}).get("name") or ""


def build_person(client: Twenty, person: dict, note: str = "") -> dict:
    name = person.get("name") or {}
    given = (name.get("firstName") or "").strip()
    family = (name.get("lastName") or "").strip()
    full = " ".join(part for part in (given, family) if part).strip()

    email = ((person.get("emails") or {}).get("primaryEmail") or "").strip()
    phones = person.get("phones") or {}
    number = phone_e164(
        (phones.get("primaryPhoneNumber") or "").strip(),
        (phones.get("primaryPhoneCountryCode") or "").strip(),
    )
    title = (person.get("jobTitle") or "").strip()
    employer = company_name(client, person.get("companyId"))
    linkedin = ((person.get("linkedinLink") or {}).get("primaryLinkUrl") or "").strip()
    city = (person.get("city") or "").strip()
    met_via = (person.get("source") or "").strip()
    relationship = (person.get("relationshipType") or "").strip()

    out: dict = {"personFields": PERSON_FIELDS}
    if full:
        out["names"] = [{"givenName": given, "familyName": family, "unstructuredName": full}]
    if email:
        out["emailAddresses"] = [{"value": email, "type": "work"}]
    if number:
        out["phoneNumbers"] = [{"value": number, "type": "mobile"}]
    if employer or title:
        org = {}
        if employer:
            org["name"] = employer
            # The Composio schema for `organizations.current` is a string, not a
            # boolean (People API sends it as "true"/"false"); a Python True fails
            # input validation before the request ever reaches Google.
            org["current"] = "true"
        if title:
            org["title"] = title
        out["organizations"] = [org]
    if linkedin:
        out["urls"] = [{"value": linkedin, "type": "LinkedIn"}]
    if city:
        out["addresses"] = [{"city": city, "type": "work"}]

    bio_bits = []
    if relationship:
        bio_bits.append(f"CRM: {relationship.title()}")
    if met_via:
        bio_bits.append(f"Met via: {met_via}")
    if person.get("metOn"):
        bio_bits.append(f"Met on: {str(person['metOn'])[:10]}")
    if note:
        bio_bits.append(note.strip())
    if bio_bits:
        out["biographies"] = [{"value": " | ".join(bio_bits), "contentType": "TEXT_PLAIN"}]
    return out


def search_existing(person: dict, built: dict) -> dict | None:
    """Find the same human already in Google Contacts."""
    email = (built.get("emailAddresses") or [{}])[0].get("value", "")
    number = digits((built.get("phoneNumbers") or [{}])[0].get("value", ""))
    name = (built.get("names") or [{}])[0].get("unstructuredName", "")
    queries = [q for q in (email, number, name) if q]
    for query in queries:
        try:
            data = composio("GOOGLECONTACTS_SEARCH_CONTACTS", {"query": query})
        except ContactsError:
            continue
        results = data.get("results") or data.get("people") or []
        for hit in results:
            person_hit = hit.get("person") if isinstance(hit, dict) and "person" in hit else hit
            if not isinstance(person_hit, dict):
                continue
            emails = {((e or {}).get("value") or "").lower()
                      for e in (person_hit.get("emailAddresses") or [])}
            phones = {digits((p or {}).get("value") or "")
                      for p in (person_hit.get("phoneNumbers") or [])}
            names = {((n or {}).get("displayName") or "").lower()
                     for n in (person_hit.get("names") or [])}
            if email and email.lower() in emails:
                return person_hit
            if number and number in phones:
                return person_hit
            if name and name.lower() in names:
                return person_hit
    return None


def merge(existing: dict, built: dict) -> dict:
    """Existing contact wins; built fields fill gaps and refresh org/bio."""
    merged = json.loads(json.dumps(existing))
    for field in ("names", "emailAddresses", "phoneNumbers", "urls", "addresses"):
        if not (merged.get(field) or []) and built.get(field):
            merged[field] = built[field]
        elif merged.get(field) and built.get(field):
            known = {json.dumps({k: v for k, v in item.items() if k != "metadata"}, sort_keys=True)
                     for item in merged[field]}
            for item in built[field]:
                probe = json.dumps({k: v for k, v in item.items() if k != "metadata"}, sort_keys=True)
                if probe not in known:
                    merged[field].append(item)
    if built.get("organizations"):
        merged["organizations"] = built["organizations"]
    if built.get("biographies"):
        merged["biographies"] = built["biographies"]
    return merged


def push(person: dict, note: str = "", dry_run: bool = False) -> dict:
    client = Twenty()
    built = build_person(client, person, note)
    label = ((built.get("names") or [{}])[0].get("unstructuredName")
             or (built.get("emailAddresses") or [{}])[0].get("value")
             or person.get("id"))
    if not (built.get("names") or built.get("emailAddresses") or built.get("phoneNumbers")):
        return {"ok": True, "action": "skipped", "reason": "no name, email, or phone", "contact": label}

    existing = search_existing(person, built)
    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "contact": label,
            "action": "would-update" if existing else "would-create",
            "resourceName": (existing or {}).get("resourceName"),
            "payload": built,
        }

    if existing:
        merged = merge(existing, built)
        if not merged.get("etag"):
            return {"ok": False, "action": "error", "contact": label,
                    "error": "matched contact came back without an etag"}
        data = composio(
            "GOOGLECONTACTS_UPDATE_CONTACT",
            {
                "resourceName": existing.get("resourceName"),
                "updatePersonFields": "names,emailAddresses,phoneNumbers,organizations,urls,addresses,biographies",
                "person": merged,
            },
        )
        return {"ok": True, "action": "updated", "contact": label,
                "resourceName": data.get("resourceName") or existing.get("resourceName")}

    data = composio("GOOGLECONTACTS_CREATE_CONTACT", built)
    return {"ok": True, "action": "created", "contact": label,
            "resourceName": data.get("resourceName")}


def find_person(client: Twenty, args) -> dict | None:
    if args.person_id:
        rec = client.request("GET", f"/rest/people/{args.person_id}").get("data", {})
        if isinstance(rec, dict):
            rec = rec.get("person") or rec
        return rec or None
    if args.email:
        return client.find_person(args.email, None)
    if args.name:
        rows = client.list_objects("people", {"limit": 200})
        if isinstance(rows, dict):
            rows = rows.get("people") or []
        needle = args.name.strip().lower()
        for row in rows:
            name = row.get("name") or {}
            full = " ".join(p for p in (name.get("firstName"), name.get("lastName")) if p).lower()
            if full == needle or needle in full:
                return row
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Twenty person -> Google Contacts mirror")
    parser.add_argument("--person-id", default="", help="Twenty person id")
    parser.add_argument("--email", default="", help="resolve the person by email")
    parser.add_argument("--name", default="", help="resolve the person by name")
    parser.add_argument("--note", default="", help="extra line for the contact biography")
    parser.add_argument("--backfill", action="store_true", help="push every person with an email or phone")
    parser.add_argument("--limit", type=int, default=0, help="cap records pushed in --backfill")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    try:
        client = Twenty()
        if args.backfill:
            rows = client.list_objects("people", {"limit": 200})
            if isinstance(rows, dict):
                rows = rows.get("people") or []
            todo = [r for r in rows
                    if ((r.get("emails") or {}).get("primaryEmail")
                        or (r.get("phones") or {}).get("primaryPhoneNumber"))]
            if args.limit:
                todo = todo[: args.limit]
            results = [push(r, args.note, args.dry_run) for r in todo]
            print(json.dumps({"ok": all(r.get("ok") for r in results), "dry_run": args.dry_run,
                              "pushed": len(results), "results": results}, indent=2))
            return 3 if args.dry_run else 0

        person = find_person(client, args)
        if not person:
            print(json.dumps({"ok": False, "error": "person not found in Twenty"}))
            return 1
        result = push(person, args.note, args.dry_run)
        print(json.dumps(result, indent=2))
        if args.dry_run:
            return 3
        return 0 if result.get("ok") else 1
    except (TwentyError, ContactsError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
