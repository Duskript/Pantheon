#!/usr/bin/env python3
"""Seed the self-hosted Twenty CRM with TheoForge's current client roster.

Idempotent: every record is looked up by name (or by company+title for notes and
tasks) before it is created, so running it twice does not duplicate anything.

What it creates
---------------
companies      Patrick Toussaint · Travel Gem · Ink Therapy · Lookout Credit Union
people         Patrick Toussaint · Erica · Michaela Ashby · Doug Chambers
opportunities  one per active engagement, stage recorded honestly (PROPOSAL where
               the terms are known, SCREENING where they are not)
notes          only facts that are already on disk — no invented client detail
tasks          engagement work items (client-side), NOT Konan's personal to-dos;
               those stay in Google Tasks "My Tasks"

Credentials come from ~/.hermes/.env (TWENTY_BASE_URL, TWENTY_API_KEY). Nothing
is printed except record ids and names.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

ENV_PATHS = ("/home/konan/.hermes/.env",)


def env(key: str) -> str:
    val = os.environ.get(key)
    if val:
        return val
    for path in ENV_PATHS:
        try:
            with open(path) as fh:
                for line in fh:
                    line = line.strip()
                    if line.startswith(key + "="):
                        return line.split("=", 1)[1].strip().strip('"').strip("'")
        except OSError:
            continue
    return ""


BASE = env("TWENTY_BASE_URL")
KEY = env("TWENTY_API_KEY")
if not BASE or not KEY:
    sys.exit("twenty-seed: TWENTY_BASE_URL / TWENTY_API_KEY missing from ~/.hermes/.env")


def gql(query: str, variables: dict | None = None) -> dict:
    body = json.dumps({"query": query, "variables": variables or {}}).encode()
    req = urllib.request.Request(
        BASE.rstrip("/") + "/graphql",
        data=body,
        headers={"Authorization": "Bearer " + KEY, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        sys.exit(f"twenty-seed: HTTP {exc.code} from Twenty: {exc.read()[:400]!r}")
    if payload.get("errors"):
        sys.exit(f"twenty-seed: GraphQL error: {payload['errors'][:2]}")
    return payload.get("data") or {}


def find_company(name: str) -> str | None:
    d = gql(
        'query($n: String!){ companies(filter:{name:{eq:$n}}, first:1)'
        "{ edges { node { id } } } }",
        {"n": name},
    )
    edges = d["companies"]["edges"]
    return edges[0]["node"]["id"] if edges else None


def find_person(first: str, last: str) -> str | None:
    d = gql(
        "{ people(first:200){ edges { node { id name { firstName lastName } } } } }"
    )
    for edge in d["people"]["edges"]:
        node = edge["node"]
        nm = node.get("name") or {}
        if (nm.get("firstName") or "").strip().lower() == first.lower() and (
            nm.get("lastName") or ""
        ).strip().lower() == (last or "").lower():
            return node["id"]
    return None


def create_company(name: str, domain: str | None = None) -> tuple[str, bool]:
    existing = find_company(name)
    if existing:
        return existing, False
    data: dict = {"name": name}
    if domain:
        data["domainName"] = {"primaryLinkUrl": domain, "primaryLinkLabel": ""}
    d = gql(
        "mutation($data: CompanyCreateInput!){ createCompany(data:$data){ id name } }",
        {"data": data},
    )
    return d["createCompany"]["id"], True


def create_person(
    first: str,
    last: str,
    company_id: str | None = None,
    email: str | None = None,
    job_title: str | None = None,
) -> tuple[str, bool]:
    existing = find_person(first, last)
    if existing:
        return existing, False
    data: dict = {"name": {"firstName": first, "lastName": last}}
    if company_id:
        data["companyId"] = company_id
    if email:
        data["emails"] = {"primaryEmail": email, "additionalEmails": []}
    if job_title:
        data["jobTitle"] = job_title
    d = gql(
        "mutation($data: PersonCreateInput!){ createPerson(data:$data){ id } }",
        {"data": data},
    )
    return d["createPerson"]["id"], True


def find_opportunity(name: str) -> str | None:
    d = gql(
        'query($n: String!){ opportunities(filter:{name:{eq:$n}}, first:1)'
        "{ edges { node { id } } } }",
        {"n": name},
    )
    edges = d["opportunities"]["edges"]
    return edges[0]["node"]["id"] if edges else None


def create_opportunity(
    name: str,
    company_id: str,
    stage: str,
    person_id: str | None = None,
    amount_micros: int | None = None,
    currency: str = "USD",
    close_date: str | None = None,
) -> tuple[str, bool]:
    existing = find_opportunity(name)
    if existing:
        return existing, False
    data: dict = {"name": name, "stage": stage, "companyId": company_id}
    if person_id:
        data["pointOfContactId"] = person_id
    if amount_micros is not None:
        data["amount"] = {"amountMicros": amount_micros, "currencyCode": currency}
    if close_date:
        data["closeDate"] = close_date
    d = gql(
        "mutation($data: OpportunityCreateInput!){ createOpportunity(data:$data){ id } }",
        {"data": data},
    )
    return d["createOpportunity"]["id"], True


def find_note(title: str) -> str | None:
    d = gql(
        'query($t: String!){ notes(filter:{title:{eq:$t}}, first:1)'
        "{ edges { node { id } } } }",
        {"t": title},
    )
    edges = d["notes"]["edges"]
    return edges[0]["node"]["id"] if edges else None


def create_note(title: str, markdown: str, company_id: str | None = None,
                opportunity_id: str | None = None) -> tuple[str, bool]:
    existing = find_note(title)
    if existing:
        return existing, False
    d = gql(
        "mutation($data: NoteCreateInput!){ createNote(data:$data){ id } }",
        {"data": {"title": title, "bodyV2": {"markdown": markdown}}},
    )
    note_id = d["createNote"]["id"]
    if company_id or opportunity_id:
        gql(
            "mutation($data: NoteTargetCreateInput!){ createNoteTarget(data:$data){ id } }",
            {
                "data": {
                    "noteId": note_id,
                    "targetCompanyId": company_id,
                    "targetOpportunityId": opportunity_id,
                }
            },
        )
    return note_id, True


def find_task(title: str) -> str | None:
    d = gql(
        'query($t: String!){ tasks(filter:{title:{eq:$t}}, first:1)'
        "{ edges { node { id } } } }",
        {"t": title},
    )
    edges = d["tasks"]["edges"]
    return edges[0]["node"]["id"] if edges else None


def create_task(title: str, company_id: str | None = None,
                opportunity_id: str | None = None, due_at: str | None = None,
                body: str | None = None) -> tuple[str, bool]:
    existing = find_task(title)
    if existing:
        return existing, False
    data: dict = {"title": title, "status": "TODO"}
    if due_at:
        data["dueAt"] = due_at
    if body:
        data["bodyV2"] = {"markdown": body}
    d = gql(
        "mutation($data: TaskCreateInput!){ createTask(data:$data){ id } }",
        {"data": data},
    )
    task_id = d["createTask"]["id"]
    if company_id or opportunity_id:
        gql(
            "mutation($data: TaskTargetCreateInput!){ createTaskTarget(data:$data){ id } }",
            {
                "data": {
                    "taskId": task_id,
                    "targetCompanyId": company_id,
                    "targetOpportunityId": opportunity_id,
                }
            },
        )
    return task_id, True


def main() -> None:
    created: list[str] = []

    # ── Companies ────────────────────────────────────────────────────
    patrick_co, new = create_company("Patrick Toussaint", "https://patricktoussaint.com")
    created.append(f"company Patrick Toussaint ({patrick_co}){' NEW' if new else ''}")

    travelgem_co, new = create_company("Travel Gem", "https://travelgemid.com")
    created.append(f"company Travel Gem ({travelgem_co}){' NEW' if new else ''}")

    ink_co, new = create_company("Ink Therapy", "https://inktherapy.tattoo")
    created.append(f"company Ink Therapy ({ink_co}){' NEW' if new else ''}")

    lookout_co, new = create_company("Lookout Credit Union")
    created.append(f"company Lookout Credit Union ({lookout_co}){' NEW' if new else ''}")

    # ── People ───────────────────────────────────────────────────────
    patrick_p, new = create_person(
        "Patrick", "Toussaint", patrick_co, "Patrick@patricktoussaint.com", "Client"
    )
    created.append(f"person Patrick Toussaint{' NEW' if new else ''}")

    erica_p, new = create_person("Erica", "", travelgem_co, None, "Client")
    created.append(f"person Erica (Travel Gem){' NEW' if new else ''}")

    michaela_p, new = create_person(
        "Michaela", "Ashby", ink_co, None, "Tattoo artist / client"
    )
    created.append(f"person Michaela Ashby{' NEW' if new else ''}")

    doug_p, new = create_person(
        "Doug", "Chambers", lookout_co, None, "CEO"
    )
    created.append(f"person Doug Chambers{' NEW' if new else ''}")

    # ── Opportunities ────────────────────────────────────────────────
    patrick_o, new = create_opportunity(
        "Patrick Toussaint — demo site to production + full-stack retainer",
        patrick_co,
        "PROPOSAL",
        patrick_p,
        amount_micros=3200 * 1_000_000,  # $3,200/mo — setup is $1,000, see note
    )
    created.append(f"opportunity Patrick retainer{' NEW' if new else ''}")

    ink_o, new = create_opportunity(
        "Ink Therapy — site build + 2% per-transaction recurring",
        ink_co,
        "PROPOSAL",
        michaela_p,
    )
    created.append(f"opportunity Ink Therapy{' NEW' if new else ''}")

    travelgem_o, new = create_opportunity(
        "Travel Gem — client site + Pantheon install",
        travelgem_co,
        "SCREENING",
        erica_p,
    )
    created.append(f"opportunity Travel Gem{' NEW' if new else ''}")

    lookout_o, new = create_opportunity(
        "Lookout Credit Union — digital visibility engagement (prospect)",
        lookout_co,
        "NEW",
        doug_p,
    )
    created.append(f"opportunity Lookout CU{' NEW' if new else ''}")

    # ── Notes (facts already on disk, nothing inferred) ──────────────
    create_note(
        "Patrick Toussaint — engagement state",
        "Meeting 4 Dec 2026, positive. Proposal sent 4 Dec 2026 (Resend id "
        "01a243eb-b69e-71e0-b3a6-dd428337f415, delivered): $1,000 setup + "
        "$3,200/mo full stack. Build plan v1.1 approved, **not started**.\n\n"
        "Demo live at patrickfactor.theoforgesolutions.com — becomes the "
        "production base. Inbox watch cron 77b21f78fe51 labels replies into "
        "Gmail `Clients/Patrick Toussaint` every 10 minutes.",
        company_id=patrick_co,
        opportunity_id=patrick_o,
    )

    create_note(
        "Ink Therapy — engagement state",
        "Michaela Ashby, tattoo artist; built her tattoo demo.\n\n"
        "Revenue model: **2% per transaction, recurring**.\n\n"
        "Domain **inktherapy.tattoo is already purchased by Michaela** — nothing "
        "to buy. Pantheon needs from her: (1) logo files, (2) domain/DNS + "
        "hosting logins so the site can be hosted.",
        company_id=ink_co,
        opportunity_id=ink_o,
    )

    create_note(
        "Travel Gem — engagement state",
        "Erica's business; standalone install (her own system, not one of ours). "
        "Domain in use: travelgemid.com.\n\n"
        "Deal terms are not recorded anywhere on disk — confirm with Konan before "
        "any amount or stage change is trusted.",
        company_id=travelgem_co,
        opportunity_id=travelgem_o,
    )

    create_note(
        "Lookout Credit Union — prospect state",
        "Not a signed engagement. Audit + talk track + pricing prepared 2026-11-18 "
        "in ~/athenaeum/market-research/lookout-credit-union/.\n\n"
        "Key people: Doug Chambers (CEO), Cory Omanson (CFO), Blake Roemer (Chief "
        "Lending Officer), Amy Ciciliot (SVP/COO), BJ Fillingame (VP Marketing).",
        company_id=lookout_co,
        opportunity_id=lookout_o,
    )

    # ── Client-side work items (not Konan's personal to-dos) ─────────
    create_task(
        "Ink Therapy — collect logo files + hosting logins from Michaela",
        company_id=ink_co,
        opportunity_id=ink_o,
        due_at="2026-12-09T00:00:00.000Z",
        body="Domain already purchased. Two asks: logo files, then domain/DNS + "
        "hosting logins. Mirror of the Google Task in My Tasks.",
    )
    create_task(
        "Patrick — start build against approved plan v1.1",
        company_id=patrick_co,
        opportunity_id=patrick_o,
        body="Build plan v1.1 approved and NOT started. Demo site is the production "
        "base; see ~/builds/patrick-toussaint/05-plan/.",
    )
    create_task(
        "Lookout CU — follow up with Doug Chambers",
        company_id=lookout_co,
        opportunity_id=lookout_o,
        body="Audit and talk track prepared 2026-11-18. No contact recorded since; "
        "next step is Konan's call on when to reach out.",
    )
    create_task(
        "Travel Gem — record deal terms",
        company_id=travelgem_co,
        opportunity_id=travelgem_o,
        body="No amount, scope or stage evidence on disk. Needs Konan to state the "
        "terms before this opportunity is reported as real pipeline.",
    )

    # ── Read back ────────────────────────────────────────────────────
    check = gql(
        "{ companies(first:50){ edges { node { id name } } } "
        "people(first:50){ edges { node { id name { firstName lastName } } } } "
        "opportunities(first:50){ edges { node { id name stage } } } "
        "notes(first:50){ edges { node { id title } } } "
        "tasks(first:50){ edges { node { id title status dueAt } } } }"
    )
    counts = {k: len(v["edges"]) for k, v in check.items()}
    print("seeded:")
    for line in created:
        print("  -", line)
    print("verified counts:", json.dumps(counts))
    for edge in check["opportunities"]["edges"]:
        node = edge["node"]
        print("  opp:", node["stage"], "|", node["name"])
    for edge in check["tasks"]["edges"]:
        node = edge["node"]
        print("  task:", node["status"], "|", node["title"])


if __name__ == "__main__":
    main()
