#!/usr/bin/env python3
"""Turn one captured business card into a living CRM record in Twenty.

Contract: a caller (agent turn, phone gateway, or email webhook) supplies the
fields already extracted from the card image as JSON. This script owns
everything after extraction — dedupe, company linkage, opportunity creation,
the card note, and the follow-up task — so the behaviour is identical no matter
which channel the photo arrived through.

Input (stdin or --json PATH), all optional except one name part or an email:
    first_name, last_name, email, phone, phone_country, company, domain,
    job_title, notes, source, image_path, card_text

Behaviour:
    1. company   find by domain or name, create when missing
    2. person    find by email then phone, link to the company, create when missing
    3. note      card contents + image path, attached to the person timeline
    4. opportunity  stage NEW, linked to company + point of contact
    5. task      "Follow up with <name>", due N business days out, status TODO

Exit codes: 0 created/updated, 1 error, 3 dry-run (nothing written).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from twenty_client import Twenty, TwentyError  # noqa: E402

DEFAULT_FOLLOWUP_BUSINESS_DAYS = 2
DEFAULT_CHANNEL = "business_card"

# Directory vs deal: most cards come from networking, not from a live sales
# conversation. A person can be a perfectly useful directory entry with no deal at
# all, so relationship lives on the person (custom SELECT field) and opportunity
# creation is opt-out rather than mandatory.
RELATIONSHIP_VALUES = {
    "directory": "DIRECTORY",
    "prospect": "PROSPECT",
    "client": "CLIENT",
    "partner": "PARTNER",
    "vendor": "VENDOR",
}

# Twenty rejects anything but an ISO-3166 alpha-2 code on phones.primaryPhoneCountryCode
# with INVALID_PHONE_COUNTRY_CODE, and vision models habitually return the full country
# name. Normalise the common ones and drop the field when we cannot resolve it — a
# missing country code must never fail an entire card capture.
COUNTRY_CODES = {
    "united states": "US",
    "united states of america": "US",
    "usa": "US",
    "us": "US",
    "canada": "CA",
    "united kingdom": "GB",
    "uk": "GB",
    "great britain": "GB",
    "england": "GB",
    "australia": "AU",
    "new zealand": "NZ",
    "ireland": "IE",
    "germany": "DE",
    "france": "FR",
    "spain": "ES",
    "italy": "IT",
    "netherlands": "NL",
    "belgium": "BE",
    "switzerland": "CH",
    "sweden": "SE",
    "norway": "NO",
    "denmark": "DK",
    "finland": "FI",
    "poland": "PL",
    "portugal": "PT",
    "india": "IN",
    "japan": "JP",
    "singapore": "SG",
    "south korea": "KR",
    "mexico": "MX",
    "brazil": "BR",
    "argentina": "AR",
    "israel": "IL",
    "south africa": "ZA",
    "united arab emirates": "AE",
    "uae": "AE",
}


def normalize_country(value: str) -> str:
    """Return an ISO-3166 alpha-2 code, or '' when the input is unusable."""
    cleaned = value.strip()
    if not cleaned:
        return ""
    if len(cleaned) == 2 and cleaned.isalpha():
        return cleaned.upper()
    return COUNTRY_CODES.get(cleaned.lower(), "")


def add_business_days(start: date, days: int) -> date:
    """Shift by N business days, skipping Saturday (5) and Sunday (6)."""
    current = start
    remaining = max(days, 0)
    while remaining > 0:
        current += timedelta(days=1)
        if current.weekday() < 5:
            remaining -= 1
    return current


def _clean(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def ensure_link(
    client: Twenty,
    join_object: str,
    owner_field: str,
    owner_id: str | None,
    targets: dict,
) -> str:
    """Create a noteTarget/taskTarget join row so the record lands on the timeline.

    Why this exists: a note or task created through REST exists in the workspace but
    is attached to nothing. Twenty keeps those relations in separate join objects
    (`noteTarget`, `taskTarget`), so without a join row the card note never appears
    on the person timeline and the follow-up task floats orphaned in the task list.
    Verified against v2.68: `GET /rest/noteTargets` returns `[]` for a freshly
    created note, and `POST /rest/noteTargets` with `{noteId, targetPersonId}`
    links it.

    Linking is idempotent: an identical existing row is reused rather than
    duplicated, so a retry after a partial failure stays clean. A failed link
    reports `"failed"` instead of raising — a missing timeline entry degrades the
    record, it must never discard an otherwise successful capture.

    Returns one of: "linked", "matched", "skipped", "failed".
    """
    if not owner_id or str(owner_id).startswith("dry-run-"):
        return "skipped"
    wanted = {k: v for k, v in targets.items() if v and not str(v).startswith("dry-run-")}
    if not wanted:
        return "skipped"
    existing = client.list_objects(
        join_object, {"filter": f'{owner_field}[eq]:"{owner_id}"', "limit": 10}
    )
    for row in existing:
        if all((row.get(key) or "") == value for key, value in wanted.items()):
            return "matched"
    try:
        client.create(join_object, {owner_field: owner_id, **wanted})
    except TwentyError:
        return "failed"
    return "linked"


def build_name(payload: dict) -> tuple[str, str]:
    first = _clean(payload.get("first_name"))
    last = _clean(payload.get("last_name"))
    if not first and not last:
        full = _clean(payload.get("name"))
        if full:
            parts = full.split(None, 1)
            first = parts[0]
            last = parts[1] if len(parts) > 1 else ""
    return first, last


def display_name(first: str, last: str, fallback: str) -> str:
    joined = " ".join(part for part in (first, last) if part).strip()
    return joined or fallback


def ensure_company(client: Twenty, name: str, domain: str, dry_run: bool) -> tuple[dict | None, str]:
    if not name and not domain:
        return None, "none"
    existing = client.find_company(name, domain)
    if existing:
        if name and not _clean((existing.get("name") or "")) and not dry_run:
            existing = client.update("companies", existing["id"], {"name": name})
        return existing, "matched"
    if dry_run:
        return {"id": "dry-run-company", "name": name or domain}, "would-create"
    body: dict = {"name": name or domain}
    if domain:
        body["domainName"] = {"primaryLinkUrl": domain.strip()}
    return client.create("companies", body), "created"


def ensure_person(
    client: Twenty,
    first: str,
    last: str,
    email: str,
    phone: str,
    phone_country: str,
    job_title: str,
    company_id: str | None,
    directory: dict | None,
    dry_run: bool,
) -> tuple[dict, str]:
    existing = client.find_person(email or None, phone or None)
    body: dict = {}
    if first or last:
        body["name"] = {"firstName": first, "lastName": last}
    if email:
        body["emails"] = {"primaryEmail": email}
    if phone:
        phones = {"primaryPhoneNumber": phone}
        if phone_country:
            phones["primaryPhoneCountryCode"] = phone_country
        body["phones"] = phones
    if job_title:
        body["jobTitle"] = job_title
    if company_id and not company_id.startswith("dry-run"):
        body["companyId"] = company_id
    # Directory fields arrive pre-built; empty values are dropped so a card without a
    # known source never blanks a value an operator typed by hand.
    extra = {key: value for key, value in (directory or {}).items() if value}
    body.update(extra)

    if existing:
        if dry_run:
            return existing, "matched"
        # Only fill blanks; never overwrite operator-maintained fields. Everything
        # goes in ONE patch so a person missing both an email and a company is
        # enriched once instead of taking whichever branch happened to come first.
        patch: dict = {}
        if email and not ((existing.get("emails") or {}).get("primaryEmail")):
            patch["emails"] = body["emails"]
        if phone and not ((existing.get("phones") or {}).get("primaryPhoneNumber")):
            patch["phones"] = body["phones"]
        if job_title and not _clean(existing.get("jobTitle")):
            patch["jobTitle"] = job_title
        if "companyId" in body and not existing.get("companyId"):
            patch["companyId"] = body["companyId"]
        for key, value in extra.items():
            if not _clean(existing.get(key)):
                patch[key] = value
        if not patch:
            return existing, "matched"
        return client.update("people", existing["id"], patch), "enriched"

    if dry_run:
        return {"id": "dry-run-person"}, "would-create"
    return client.create("people", body), "created"


def main() -> int:
    parser = argparse.ArgumentParser(description="Business card -> Twenty CRM")
    parser.add_argument("--json", default="-", help="path to payload JSON, or - for stdin")
    parser.add_argument("--dry-run", action="store_true", help="resolve matches, write nothing")
    parser.add_argument(
        "--followup-business-days",
        type=int,
        default=DEFAULT_FOLLOWUP_BUSINESS_DAYS,
        help="business days until the follow-up task is due",
    )
    parser.add_argument("--stage", default="NEW", help="opportunity stage for the new deal")
    parser.add_argument(
        "--deal",
        action="store_true",
        help="also create an opportunity (default: record the person as a directory contact)",
    )
    parser.add_argument(
        "--directory",
        action="store_true",
        help="directory entry only - the default; kept explicit for readability",
    )
    parser.add_argument(
        "--no-deal", action="store_true", help="alias of --directory for the deal side"
    )
    parser.add_argument(
        "--relationship",
        default="",
        choices=sorted(RELATIONSHIP_VALUES),
        help="relationship bucket written to the person (default: directory without a deal)",
    )
    parser.add_argument("--met-via", default="", help="how we met, e.g. 'Connect Idaho'")
    parser.add_argument("--met-on", default="", help="ISO date we met (default: today)")
    parser.add_argument(
        "--followup",
        action="store_true",
        help="also create the follow-up task in directory mode",
    )
    # --- Google Contacts mirror ------------------------------------------------
    #
    # Why it is on by default:
    #   A card that only lives in Twenty is still a card the operator has to look
    #   up on a laptop. The mirror writes the same person into Google Contacts so
    #   the number, email, company and title live on the phone where a card is
    #   actually used (call, text, email from the car).
    #
    # Why there is an off switch:
    #   `--no-contacts` keeps the CRM-only path for bulk backfills, where Google's
    #   per-minute quota (90 write requests / minute / user) and the risk of
    #   flooding the phone address book both argue for a deliberate, limited run.
    #
    # Failure policy:
    #   The mirror is best effort. A missing Google connection, an expired token,
    #   or a People API quota error must never roll back or fail the CRM capture —
    #   the card's durable record is Twenty, and the result JSON reports the mirror
    #   outcome separately under `google_contact`.
    parser.add_argument(
        "--no-contacts",
        dest="contacts",
        action="store_false",
        help="skip the Google Contacts mirror and write to Twenty only",
    )
    parser.set_defaults(contacts=True)
    args = parser.parse_args()

    raw = sys.stdin.read() if args.json == "-" else Path(args.json).read_text(encoding="utf-8")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(json.dumps({"ok": False, "error": f"payload is not valid JSON: {exc}"}))
        return 1

    first, last = build_name(payload)
    email = _clean(payload.get("email"))
    phone = _clean(payload.get("phone"))
    if not (first or last or email):
        print(json.dumps({"ok": False, "error": "need a name or an email to identify the contact"}))
        return 1

    company_name = _clean(payload.get("company"))
    domain = _clean(payload.get("domain"))
    job_title = _clean(payload.get("job_title"))
    # `channel` is how the card reached us; legacy payloads called it `source`, which
    # now means *how we met* and is written to the person record instead.
    channel = _clean(payload.get("channel")) or DEFAULT_CHANNEL
    # CLI wins over payload so an operator can tag a whole batch by hand.
    met_via = (
        _clean(args.met_via)
        or _clean(payload.get("met_via"))
        or _clean(payload.get("met_source"))
        or _clean(payload.get("source"))
    )
    met_on = _clean(args.met_on) or _clean(payload.get("met_on")) or date.today().isoformat()

    # Directory is the default: cards come from networking, where most people will
    # never be a deal. A deal is a decision someone makes after a real conversation,
    # so it is opt-in (--deal / "create_deal": true) rather than assumed.
    create_deal = payload.get("create_deal", False)
    if isinstance(create_deal, str):
        create_deal = create_deal.strip().lower() in ("true", "1", "yes", "on")
    if args.deal:
        create_deal = True
    if args.directory or args.no_deal:
        create_deal = False
    relationship_name = _clean(args.relationship) or _clean(payload.get("relationship")).lower()
    if relationship_name not in RELATIONSHIP_VALUES:
        # No deal means we are recording a directory contact, not a prospect with a
        # pipeline entry; that default keeps banners and reports honest.
        relationship_name = "prospect" if create_deal else "directory"
    directory_fields = {
        "relationshipType": RELATIONSHIP_VALUES[relationship_name],
        "metOn": met_on,
        "lastTouchAt": met_on,
    }
    if met_via:
        directory_fields["source"] = met_via
    image_path = _clean(payload.get("image_path"))
    card_text = _clean(payload.get("card_text")) or _clean(payload.get("notes"))
    person_label = display_name(first, last, email or phone)

    try:
        client = Twenty()
        company, company_action = ensure_company(client, company_name, domain, args.dry_run)
        company_id = (company or {}).get("id")
        person, person_action = ensure_person(
            client,
            first,
            last,
            email,
            phone,
            normalize_country(_clean(payload.get("phone_country"))),
            job_title,
            company_id,
            directory_fields,
            args.dry_run,
        )
        person_id = person.get("id")

        result: dict = {
            "ok": True,
            "dry_run": args.dry_run,
            "relationship": RELATIONSHIP_VALUES[relationship_name],
            "met_via": met_via or None,
            "create_deal": create_deal,
            "company": {
                "id": company_id,
                "name": (company or {}).get("name") or company_name,
                "action": company_action,
            },
            "person": {
                "id": person_id,
                "name": person_label,
                "action": person_action,
                "url": f"{client.base}/object/person/{person_id}" if person_id else None,
            },
        }

        if args.dry_run:
            result["note"] = "dry-run: no note, opportunity, or task written"
            print(json.dumps(result, indent=2))
            return 3

        note_title = f"Business card - {person_label}"
        note_lines = [f"Captured from {channel} on {datetime.now(timezone.utc):%Y-%m-%d}."]
        note_lines.append(f"Relationship: {RELATIONSHIP_VALUES[relationship_name].title()}")
        if met_via:
            note_lines.append(f"Met via: {met_via} ({met_on})")
        if card_text:
            note_lines.append("")
            note_lines.append(card_text)
        if job_title:
            note_lines.append(f"Title: {job_title}")
        if image_path:
            note_lines.append(f"Card image: {image_path}")
        existing_note = client.first("notes", "title", note_title)
        if existing_note:
            note_id = existing_note.get("id")
            result["note"] = {"id": note_id, "action": "matched"}
        else:
            note = client.create(
                "notes",
                {"title": note_title, "bodyV2": {"markdown": "\n".join(note_lines)}},
            )
            note_id = note.get("id")
            result["note"] = {"id": note_id, "action": "created"}
        # A note with no join row is invisible on the person and company timelines,
        # which defeats the purpose of capturing the card at all.
        note_targets = {"targetPersonId": person_id}
        if company_id:
            note_targets["targetCompanyId"] = company_id
        result["note"]["link"] = ensure_link(
            client, "noteTargets", "noteId", note_id, note_targets
        )

        # --- deal side (opt-out) -------------------------------------------------
        # A directory contact has no pipeline entry: creating a NEW-stage opportunity
        # for everyone met at a networking event would fill the board with deals that
        # will never close and make every pipeline total a lie.
        opportunity_id = None
        if create_deal:
            opportunity_name = f"{company_name or person_label} - inbound card"
            existing_opportunity = client.first("opportunities", "name", opportunity_name)
            if existing_opportunity:
                opportunity_id = existing_opportunity.get("id")
                result["opportunity"] = {
                    "id": opportunity_id,
                    "stage": existing_opportunity.get("stage"),
                    "action": "matched",
                }
            else:
                opportunity_body: dict = {
                    "name": opportunity_name,
                    "stage": args.stage,
                    "amount": {"amountMicros": 0, "currencyCode": "USD"},
                }
                if company_id and not str(company_id).startswith("dry-run"):
                    opportunity_body["companyId"] = company_id
                opportunity_body["pointOfContactId"] = person_id
                opportunity = client.create("opportunities", opportunity_body)
                opportunity_id = opportunity.get("id")
                result["opportunity"] = {
                    "id": opportunity_id,
                    "stage": opportunity.get("stage"),
                    "action": "created",
                }
        else:
            result["opportunity"] = {
                "action": "skipped",
                "reason": "directory contact - no deal until there is a real conversation",
            }

        # --- follow-up task ------------------------------------------------------
        # Deals always get a next step. Directory contacts only when asked, so the
        # task list stays a list of things that actually need doing.
        if create_deal or args.followup:
            due = add_business_days(datetime.now(timezone.utc).date(), args.followup_business_days)
            task_title = f"Follow up with {person_label}" + (
                f" ({company_name})" if company_name else ""
            )
            existing_task = client.first("tasks", "title", task_title)
            if existing_task:
                task_id = existing_task.get("id")
                result["task"] = {
                    "id": task_id,
                    "due": (existing_task.get("dueAt") or "")[:10],
                    "action": "matched",
                }
                result["next_touch_at"] = (existing_task.get("dueAt") or due.isoformat())[:10]
            else:
                task = client.create(
                    "tasks",
                    {
                        "title": task_title,
                        "dueAt": f"{due.isoformat()}T16:00:00.000Z",
                        "status": "TODO",
                    },
                )
                task_id = task.get("id")
                result["task"] = {"id": task_id, "due": due.isoformat(), "action": "created"}
                result["next_touch_at"] = due.isoformat()
            # Same join-row requirement as notes: an unlinked follow-up task never
            # shows up under the person or the deal, so the next touch is lost.
            task_targets = {"targetPersonId": person_id}
            if company_id:
                task_targets["targetCompanyId"] = company_id
            if opportunity_id:
                task_targets["targetOpportunityId"] = opportunity_id
            result["task"]["link"] = ensure_link(
                client, "taskTargets", "taskId", task_id, task_targets
            )
        else:
            result["task"] = {
                "action": "skipped",
                "reason": "directory contact (pass --followup to schedule a touch)",
            }

        # --- Google Contacts mirror ----------------------------------------------
        # Twenty holds the durable record; this is the copy that reaches the phone.
        # Best effort on purpose: `push()` raises on a missing connection or a
        # People API failure, and swallowing it here keeps a good CRM capture from
        # being reported as a failed card. The outcome is always reported back in
        # `google_contact` so a silent mirror failure is visible in the run log.
        if args.contacts and not str(person_id).startswith("dry-run"):
            try:
                from contacts_push import push as push_google_contact

                result["google_contact"] = push_google_contact(
                    person,
                    note=f"Business card captured from {channel}",
                    dry_run=False,
                )
            except Exception as exc:  # noqa: BLE001 - mirror must never fail a capture
                result["google_contact"] = {"ok": False, "error": str(exc)[:300]}
        else:
            result["google_contact"] = {"action": "skipped"}

        print(json.dumps(result, indent=2))
        return 0
    except TwentyError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
