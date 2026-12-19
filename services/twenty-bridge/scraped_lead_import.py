#!/usr/bin/env python3
"""Push scraped leads (Sellbird DB companies) into Twenty CRM as tracked records.

## Purpose

Konan: any scrape that comes in (gmaps discovery, IG handle scan) lands in
Twenty so it can be tracked. This reads companies from the Sellbird SQLite DB
and creates, per new business:

    company  name + domain + city/state address
    note     industry, phone, website, Instagram handle (if scanned),
             Google Maps place id, source, status "not contacted"
    noteTarget links the note to the company

Idempotent: an existing Twenty company with the same name or domain is skipped.
Re-running after a partial run only creates what is still missing.

## Usage

    python3 scraped_lead_import.py --dry-run
    python3 scraped_lead_import.py                 # today's companies
    python3 scraped_lead_import.py --since 2026-12-17
    python3 scraped_lead_import.py --csv ~/athenaeum/Codex-God-Mercer/outreach/ig-handles-scan-2026-12-19.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from twenty_client import Twenty, TwentyError  # noqa: E402

SELLBIRD_DB = Path("/home/konan/pantheon/services/sellbird/data/sellbird.db")
OUTREACH_DIR = Path("/home/konan/athenaeum/Codex-God-Mercer/outreach")

# Handles seen in website footers that belong to a vendor / franchise, not the
# local business itself (from the 2026-12-19 scan).
VENDOR_HANDLES = {
    "tattme.app", "radioshack", "acgoodstuff801", "krispykrunchychicken",
    "carquestautoparts", "carsforsalecom", "oldhickorybuildings",
    "oreillyautoparts", "justusmenke", "vp", "restore_rite",
}


def norm_domain(raw: str) -> str:
    d = (raw or "").strip().lower()
    d = re.sub(r"^https?://", "", d)
    d = re.sub(r"^www\.", "", d)
    return d.split("/")[0].strip()


def split_city(location: str) -> tuple[str, str]:
    raw = (location or "").strip()
    if "," in raw:
        city, _, rest = raw.partition(",")
        return city.strip(), rest.strip() or "ID"
    return raw, "ID"


def load_handles(csv_path: Path | None) -> dict[str, list[str]]:
    """Map lowercased company name -> list of Instagram handles from a scan CSV."""
    if not csv_path or not csv_path.is_file():
        return {}
    out: dict[str, list[str]] = {}
    with csv_path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            name = (row.get("name") or "").strip().lower()
            raw = (row.get("handles") or "").strip()
            if not name or not raw:
                continue
            handles = [
                h.strip().lower().lstrip("@")
                for h in raw.split(";")
                if h.strip() and h.strip().lower().lstrip("@") not in VENDOR_HANDLES
            ]
            if handles:
                out[name] = handles
    return out


def _all_companies(client: Twenty) -> list[dict]:
    """Every company, following REST cursor pagination (the list caps at 200)."""
    rows: list[dict] = []
    params: dict = {"limit": 200}
    while True:
        payload = client.request("GET", "/rest/companies", params=params)
        data = payload.get("data") or {}
        batch = [r for r in (data.get("companies") or []) if isinstance(r, dict)]
        rows.extend(batch)
        page = payload.get("pageInfo") or {}
        if not page.get("hasNextPage") or not page.get("endCursor"):
            break
        params = {"limit": 200, "starting_after": page["endCursor"]}
    return rows


def latest_scan_csv() -> Path | None:
    files = sorted(OUTREACH_DIR.glob("ig-handles-scan-*.csv"))
    return files[-1] if files else None


def note_markdown(row: sqlite3.Row, handles: list[str], since: str) -> str:
    lines = [
        f"**Scraped lead — Google Maps discovery ({since})**",
        "",
        f"- Industry: {row['industry'] or 'unknown'}",
        f"- Location: {row['location'] or 'unknown'}",
        f"- Phone: {row['phone'] or 'none'}",
    ]
    if row["website"]:
        lines.append(f"- Website: {row['website']}")
    if handles:
        links = ", ".join(f"@{h} (instagram.com/{h})" for h in handles)
        lines.append(f"- Instagram (from website scan — verify): {links}")
    if row["external_id"]:
        lines.append(f"- Google Maps place: `{row['external_id']}`")
    if row["source_url"]:
        lines.append(f"- Source URL: {row['source_url']}")
    lines += [
        "",
        "**Status:** not contacted. Cold outreach waits on approved copy and the "
        "10/day outreach cap.",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--since", default="", help="YYYY-MM-DD (UTC) min created_at; default today")
    ap.add_argument("--db", default=str(SELLBIRD_DB))
    ap.add_argument("--csv", default="", help="IG scan CSV (default: newest ig-handles-scan-*.csv)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    con = sqlite3.connect(args.db)
    con.row_factory = sqlite3.Row
    if args.since:
        rows = con.execute(
            "select * from companies where created_at >= ? order by name", (args.since,)
        ).fetchall()
    else:
        rows = con.execute(
            "select * from companies where created_at >= date('now') order by name"
        ).fetchall()
    if args.limit:
        rows = rows[: args.limit]

    csv_path = Path(args.csv) if args.csv else latest_scan_csv()
    handles_by_name = load_handles(csv_path)

    client = Twenty()
    existing = _all_companies(client)
    by_name = {(c.get("name") or "").strip().lower() for c in existing}
    by_domain = {
        norm_domain(((c.get("domainName") or {}).get("primaryLinkUrl") or ""))
        for c in existing if (c.get("domainName") or {}).get("primaryLinkUrl")
    }

    created, skipped, failed = [], [], []
    for row in rows:
        name = (row["name"] or "").strip()
        if not name:
            continue
        domain = norm_domain(row["website"] or row["domain"] or "")
        if name.lower() in by_name or (domain and domain in by_domain):
            skipped.append(name)
            continue
        if args.dry_run:
            created.append(name)
            continue
        city, state = split_city(row["location"] or "")
        payload: dict = {"name": name}
        if domain:
            payload["domainName"] = {"primaryLinkUrl": domain, "primaryLinkLabel": ""}
        if city:
            payload["address"] = {
                "addressCity": city, "addressState": state,
                "addressCountry": "United States",
            }
        try:
            company = client.create("companies", payload)
            handles = handles_by_name.get(name.lower(), [])
            note = client.create("notes", {
                "title": f"Scraped lead: {name} ({city or 'unknown'})",
                "bodyV2": {"markdown": note_markdown(row, handles, args.since or "today")},
            })
            client.create("noteTargets", {
                "noteId": note["id"], "targetCompanyId": company["id"],
            })
            by_name.add(name.lower())
            if domain:
                by_domain.add(domain)
            created.append(name)
        except TwentyError as exc:
            failed.append({"name": name, "error": str(exc)[:300]})

    print(json.dumps({
        "source_rows": len(rows), "created": len(created), "skipped": len(skipped),
        "failed": len(failed), "dry_run": args.dry_run,
        "csv": str(csv_path) if csv_path else None,
        "failed_details": failed[:10],
    }, indent=2))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
