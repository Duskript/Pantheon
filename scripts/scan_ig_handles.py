#!/usr/bin/env python3
"""Scan Sellbird company websites for Instagram handles (for the DM queue).

## Why

Sellbird stores the company website but not social links; the phone lane needs
an Instagram handle. Fetch each new company's homepage (8s timeout, 8 threads)
and pull instagram.com/<handle>. Output CSV feeds `build_outreach_queue.py`
and the Twenty note import.

Usage: python3 scan_ig_handles.py [--since 2026-12-19] [--date 2026-12-20]
"""
from __future__ import annotations

import argparse
import csv
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

DB = "/home/konan/pantheon/services/sellbird/data/sellbird.db"
OUT = Path("/home/konan/athenaeum/Codex-God-Mercer/outreach")
IG_RE = re.compile(r"instagram\.com/([A-Za-z0-9_.]{2,30})", re.I)
SKIP = {"p", "reel", "reels", "explore", "explore/tags", "stories", "tv", "share",
        "accounts", "direct", "invites", "www.instagram.com"}


def fetch(row):
    name, industry, location, phone, website = row
    url = website if website.startswith("http") else "http://" + website
    try:
        req = Request(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) theoforge-prospect-scan/1.0"})
        html = urlopen(req, timeout=8).read(200_000).decode("utf-8", "ignore")
    except Exception:
        return None
    handles = []
    for m in IG_RE.finditer(html):
        h = m.group(1).strip(".").lower()
        if h and h not in SKIP and not h.startswith("p/") and h not in handles:
            handles.append(h)
    return (name, industry, location, phone, website, handles) if handles else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--since", default="2026-12-19")
    ap.add_argument("--date", default="")
    args = ap.parse_args()
    date = args.date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    OUT.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(DB)
    rows = con.execute(
        "select name, industry, location, phone, website from companies "
        "where created_at >= ? and website != ''", (args.since,)
    ).fetchall()

    found = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for res in ex.map(fetch, rows):
            if res:
                found.append(res)

    outfile = OUT / f"ig-handles-scan-{date}.csv"
    with outfile.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["name", "industry", "location", "phone", "website", "handles"])
        for r in found:
            w.writerow([r[0], r[1], r[2], r[3], r[4], "; ".join(r[5])])

    print(f"scanned {len(rows)} sites, {len(found)} with instagram handles -> {outfile}")
    for r in found:
        print(f"- {r[0]} | {r[1]} | {r[2]} | {r[5]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
