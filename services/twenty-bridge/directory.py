#!/usr/bin/env python3
"""Browse the Twenty CRM as a directory, not just as a pipeline.

Why this exists: most cards come from networking, where the person is worth
remembering long before (or instead of) being a deal. Twenty's UI can filter on the
`relationshipType` / `source` fields, but a one-line lookup from chat or cron is
faster for "who did I meet at Connect Idaho?" and for building a nurture list.

Usage:
    python3 directory.py                      # everyone, newest meeting first
    python3 directory.py --met "Connect Idaho"
    python3 directory.py --relationship directory
    python3 directory.py --no-deal            # contacts with no opportunity at all
    python3 directory.py --json               # machine-readable

Reads TWENTY_BASE_URL / TWENTY_API_KEY the same way the rest of the bridge does.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from twenty_client import Twenty, TwentyError  # noqa: E402

QUERY = """
query ($first: Int!) {
  people(first: $first) {
    edges {
      node {
        id
        name { firstName lastName }
        jobTitle
        emails { primaryEmail }
        phones { primaryPhoneNumber }
        relationshipType
        source
        metOn
        lastTouchAt
        company { id name opportunities(first: 3) { edges { node { id name stage } } } }
        pointOfContactForOpportunities(first: 3) { edges { node { id name stage } } }
      }
    }
  }
}
"""


def display_name(node: dict) -> str:
    name = node.get("name") or {}
    joined = " ".join(part for part in (name.get("firstName"), name.get("lastName")) if part)
    return joined.strip() or "(unnamed)"


def opportunities(node: dict) -> list[dict]:
    """Deals where this person is the point of contact."""
    edges = ((node.get("pointOfContactForOpportunities") or {}).get("edges")) or []
    return [edge.get("node") or {} for edge in edges if edge]


def company_opportunities(node: dict) -> list[dict]:
    """Deals sitting on the person's company, whoever the point of contact is.

    Needed because a person can be a directory contact *at* a company that is
    already being worked — a second card from an existing prospect is not a
    no-deal contact just because someone else holds the deal.
    """
    edges = (((node.get("company") or {}).get("opportunities") or {}).get("edges")) or []
    return [edge.get("node") or {} for edge in edges if edge]


def main() -> int:
    parser = argparse.ArgumentParser(description="Browse Twenty CRM as a directory")
    parser.add_argument("--met", default="", help="filter by how we met (source), substring match")
    parser.add_argument(
        "--relationship",
        default="",
        choices=["", "DIRECTORY", "PROSPECT", "CLIENT", "PARTNER", "VENDOR"],
        help="filter by relationship bucket",
    )
    parser.add_argument("--no-deal", action="store_true", help="only people with no opportunity")
    parser.add_argument("--limit", type=int, default=200, help="max people to consider (default 200)")
    parser.add_argument("--json", action="store_true", help="emit JSON instead of text")
    args = parser.parse_args()

    try:
        client = Twenty()
        payload = client.request("POST", "/graphql", body={"query": QUERY, "variables": {"first": args.limit}})
    except TwentyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if payload.get("errors"):
        print(f"error: {payload['errors'][0].get('message')}", file=sys.stderr)
        return 1

    edges = (((payload.get("data") or {}).get("people") or {}).get("edges")) or []
    rows = [edge.get("node") or {} for edge in edges]

    wanted_met = args.met.strip().lower()
    selected = []
    for node in rows:
        if wanted_met and wanted_met not in (node.get("source") or "").lower():
            continue
        if args.relationship and (node.get("relationshipType") or "") != args.relationship:
            continue
        if args.no_deal and (opportunities(node) or company_opportunities(node)):
            continue
        selected.append(node)

    # Newest meeting first so a fresh stack of cards reads in the order they were met.
    selected.sort(key=lambda n: (n.get("metOn") or "", display_name(n)), reverse=True)

    if args.json:
        print(json.dumps([{
            "name": display_name(node),
            "title": node.get("jobTitle"),
            "company": (node.get("company") or {}).get("name"),
            "relationship": node.get("relationshipType"),
            "met_via": node.get("source"),
            "met_on": node.get("metOn"),
            "last_touch": node.get("lastTouchAt"),
            "email": (node.get("emails") or {}).get("primaryEmail"),
            "phone": (node.get("phones") or {}).get("primaryPhoneNumber"),
            "deals": [{"name": o.get("name"), "stage": o.get("stage")} for o in opportunities(node)],
            "company_deals": [{"name": o.get("name"), "stage": o.get("stage")} for o in company_opportunities(node)],
        } for node in selected], indent=2))
        return 0

    if not selected:
        print("No matching contacts.")
        return 0

    for node in selected:
        head = display_name(node)
        if node.get("jobTitle"):
            head += f" — {node['jobTitle']}"
        company = (node.get("company") or {}).get("name")
        print(head + (f" @ {company}" if company else ""))
        bits = []
        if node.get("relationshipType"):
            bits.append(node["relationshipType"].title())
        if node.get("source"):
            bits.append(f"met via {node['source']}")
        if node.get("metOn"):
            bits.append(f"on {node['metOn']}")
        if bits:
            print("  " + " · ".join(bits))
        contact = [v for v in ((node.get("emails") or {}).get("primaryEmail"),
                               (node.get("phones") or {}).get("primaryPhoneNumber")) if v]
        if contact:
            print("  " + " · ".join(contact))
        deals = opportunities(node)
        if deals:
            print("  deals: " + "; ".join(f"{d.get('stage')} — {d.get('name')}" for d in deals))
        company_deals = company_opportunities(node)
        if company_deals:
            print("  company deals: " + "; ".join(
                f"{d.get('stage')} — {d.get('name')}" for d in company_deals))
    print(f"\n{len(selected)} contact(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
