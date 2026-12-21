#!/usr/bin/env python3
"""Build the outreach prospect pool from scraped Sellbird companies + IG handles.

## Purpose

Mercer's loop reads `~/athenaeum/Codex-God-Mercer/outreach/queue.json` for cold
openers. This script fills it from the latest scrape:

- Sellbird DB `companies` (name, industry, location, phone)
- newest `ig-handles-scan-*.csv` (handles found on company websites)
- `ig-handles-extra.json` (handles found by search, e.g. tattoo shops with no site)

Every candidate is mapped to one of Rheta's 21 vertical groups (the key in
`non-tattoo-openers-draft.md` / `industry-common-issues.md`). Holds are never
queued: dental/optometry, medical, pharmacy (HIPAA), credit unions (NCUA/GLBA).

Re-running is safe: the queue is rebuilt from the same sources and entries
already logged in `outreach.jsonl` are still skipped by Mercer (sent event).

Usage:
    python3 build_outreach_queue.py [--dry-run] [--since 2026-12-19]
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
from pathlib import Path

SELLBIRD_DB = Path("/home/konan/pantheon/services/sellbird/data/sellbird.db")
OUTREACH = Path("/home/konan/athenaeum/Codex-God-Mercer/outreach")

# Handles seen in website footers that belong to a vendor / franchise, not the local business.
VENDOR_HANDLES = {
    "tattme.app", "radioshack", "acgoodstuff801", "krispykrunchychicken",
    "carquestautoparts", "carsforsalecom", "oldhickorybuildings",
    "oreillyautoparts", "justusmenke", "vp", "restore_rite",
}

HOLD = {
    "dental_optometry": "HIPAA hold (no BAA/SOC2)",
    "medical": "HIPAA hold (no BAA/SOC2)",
    "pharmacy": "HIPAA hold (no BAA/SOC2)",
    "credit_union": "NCUA/GLBA hold",
}

INDUSTRY_TO_VERTICAL = {
    # tattoo wedge (uses the tattoo talk track, not the non-tattoo draft)
    "tattoo shop": "tattoo", "tattoo artist": "tattoo", "tattoo and piercing shop": "tattoo",
    # 1 dental & optometry (hold)
    "dentist": "dental_optometry", "dental clinic": "dental_optometry",
    "orthodontist": "dental_optometry", "pediatric dentist": "dental_optometry",
    "optometrist": "dental_optometry",
    # 2 medical (hold)
    "medical clinic": "medical", "cardiologist": "medical", "birth center": "medical",
    # 3 veterinary
    "veterinarian": "veterinary", "veterinary care": "veterinary",
    # 4 restaurants
    "restaurant": "restaurants", "mexican restaurant": "restaurants",
    "american restaurant": "restaurants", "taco restaurant": "restaurants",
    "chinese restaurant": "restaurants", "barbecue restaurant": "restaurants",
    "pizza restaurant": "restaurants", "japanese restaurant": "restaurants",
    "hamburger restaurant": "restaurants", "fast food restaurant": "restaurants",
    "chicken restaurant": "restaurants", "bar & grill": "restaurants",
    # 5 auto repair
    "auto repair shop": "auto_repair", "car repair and maintenance service": "auto_repair",
    "oil change service": "auto_repair", "auto body shop": "auto_repair",
    # 6 car dealers
    "used car dealer": "car_dealers", "car dealer": "car_dealers", "ram dealer": "car_dealers",
    # 7 real estate
    "real estate agency": "real_estate", "real estate agent": "real_estate",
    # 8 construction / roofing / flooring
    "construction company": "construction", "general contractor": "construction",
    "roofing contractor": "construction", "flooring store": "construction",
    "remodeler": "construction", "paving contractor": "construction",
    "home builder": "construction", "contractor": "construction",
    # 9 accounting
    "bookkeeping service": "accounting", "certified public accountant": "accounting",
    "accounting firm": "accounting",
    # 10 law
    "attorney": "law_firms", "law firm": "law_firms",
    "personal injury attorney": "law_firms", "criminal justice attorney": "law_firms",
    # 11 tax prep
    "tax preparation service": "tax_prep", "tax preparation": "tax_prep",
    # 12 credit union (hold)
    "credit union": "credit_union", "federal credit union": "credit_union",
    # 13 retail
    "store": "retail", "convenience store": "retail", "motorsports store": "retail",
    "lumber store": "retail",
    # 14 moving
    "mover": "moving",
    # 15 event venues
    "event venue": "event_venues", "wedding venue": "event_venues",
    "banquet hall": "event_venues", "performing arts theater": "event_venues",
    # 16 IT services
    "computer support and services": "it_services",
    # 17 travel
    "travel agency": "travel",
    # 18 nonprofit
    "non-profit organization": "nonprofit", "social services organization": "nonprofit",
    "animal protection organization": "nonprofit",
    # 19 pharmacy (hold)
    "pharmacy": "pharmacy",
    # 20 manufacturing
    "manufacturer": "manufacturing", "metal fabricator": "manufacturing",
    "machine shop": "manufacturing", "food products supplier": "manufacturing",
    "industrial equipment supplier": "manufacturing",
    # 21 restoration
    "water damage restoration service": "restoration",
}

# Priority order for queue sort: tattoo first (existing wedge), then most abundant verticals.
VERTICAL_ORDER = [
    "tattoo", "restaurants", "auto_repair", "real_estate", "construction",
    "accounting", "veterinary", "car_dealers", "law_firms", "tax_prep",
    "retail", "moving", "event_venues", "it_services", "travel", "nonprofit",
    "manufacturing", "restoration",
]


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def _load_csv_handles(path: Path) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    if not path.is_file():
        return out
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            name = _slug(row.get("name") or "")
            raw = row.get("handles") or ""
            hs = [h.strip().lower().lstrip("@") for h in raw.split(";") if h.strip()]
            hs = [h for h in hs if h not in VENDOR_HANDLES]
            if name and hs:
                out[name] = hs
    return out


def _load_extra(path: Path) -> dict[str, list[str]]:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {_slug(k): [h.lower().lstrip("@") for h in v] for k, v in data.items()}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--since", default="2026-12-19", help="min created_at date (UTC) in Sellbird")
    args = ap.parse_args()

    con = sqlite3.connect(SELLBIRD_DB)
    rows = con.execute(
        "select name, industry, location, phone, website, created_at from companies "
        "where created_at >= ? order by name", (args.since,)
    ).fetchall()

    scans = sorted(OUTREACH.glob("ig-handles-scan-*.csv"))
    handles: dict[str, list[str]] = {}
    if scans:
        handles.update(_load_csv_handles(scans[-1]))
    handles.update(_load_extra(OUTREACH / "ig-handles-extra.json"))

    queue, held, skipped, unmapped = [], [], [], []
    for name, industry, location, phone, website, created_at in rows:
        slug = _slug(name)
        hs = handles.get(slug) or []
        if not hs:
            skipped.append(name)
            continue
        ind = (industry or "").strip().lower()
        vertical = INDUSTRY_TO_VERTICAL.get(ind)
        if not vertical:
            unmapped.append((name, industry))
            continue
        if vertical in HOLD:
            held.append({"name": name, "industry": industry, "vertical": vertical,
                         "reason": HOLD[vertical]})
            continue
        for h in hs:
            queue.append({
                "handle": h, "name": name, "industry": industry,
                "vertical": vertical, "city": location or "", "phone": phone or "",
                "note": f"scraped {created_at[:10] if created_at else ''}",
            })

    queue.sort(key=lambda e: (VERTICAL_ORDER.index(e["vertical"]) if e["vertical"] in VERTICAL_ORDER else 99,
                              e["name"].lower()))

    summary = {
        "source_companies": len(rows), "queue": len(queue),
        "held": len(held), "skipped_no_handle": len(skipped), "unmapped": len(unmapped),
        "by_vertical": {},
    }
    for e in queue:
        summary["by_vertical"][e["vertical"]] = summary["by_vertical"].get(e["vertical"], 0) + 1
    print(json.dumps({"summary": summary, "held": held, "unmapped": unmapped[:30],
                      "queue_preview": queue[:20]}, indent=2))

    if not args.dry_run:
        out = OUTREACH / "queue.json"
        out.write_text(json.dumps(queue, indent=2), encoding="utf-8")
        (OUTREACH / "queue-build-last.json").write_text(
            json.dumps({"built_at": __import__("datetime").datetime.utcnow().isoformat() + "Z",
                        "summary": summary, "held": held}, indent=2), encoding="utf-8")
        print("wrote", out, len(queue), "entries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
