#!/usr/bin/env python3
"""Scan Sellbird company websites for email addresses.

## Why

Konan: look for emails and phone numbers on the companies that have no Instagram
handle, so email (or text) can be the channel instead of IG DM. Sellbird's
gmaps data already gives a phone for 246 of 262; this fetches each company's
site (home + contact/about pages) and pulls mailto / plain-text addresses.

Usage: python3 scan_emails.py [--since 2026-12-19] [--date 2026-12-21]
"""
from __future__ import annotations

import argparse
import csv
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

DB = "/home/konan/pantheon/services/sellbird/data/sellbird.db"
OUT = Path("/home/konan/athenaeum/Codex-God-Mercer/outreach")

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
CONTACT_HINT = re.compile(r"(contact|about|reach|support|team)", re.I)

# Junk / vendor / placeholder addresses that show up in site templates.
BAD_DOMAINS = {
    "example.com", "example.org", "example.net", "email.com", "domain.com",
    "yourdomain.com", "yoitemplate.com", "sentry.io", "sentry-next.wixpress.com",
    "wixpress.com", "wix.com", "squarespace.com", "wordpress.com", "shopify.com",
    "godaddy.com", "goddaddy.com", "comcast.net", "schema.org", "w3.org",
    "jquery.com", "cloudflare.com", "gravatar.com", "company.com", "yourcompany.com",
    "email.co", "sentry.wixpress.com", "parastorage.com",
}
BAD_LOCAL = {"noreply", "no-reply", "donotreply", "postmaster", "webmaster",
             "abuse", "privacy", "dmca", "support@", "example"}


def _clean_email(e: str) -> str | None:
    e = e.strip().strip(".,;:()[]<>\"'").lower()
    if not e or "@" not in e or ".." in e:
        return None
    local, _, dom = e.partition("@")
    if dom in BAD_DOMAINS or local in BAD_LOCAL:
        return None
    if any(x in dom for x in ("wixpress", "sentry", "parastorage", "example")):
        return None
    if any(dom.endswith(ext) for ext in (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js")):
        return None
    if len(e) > 80:
        return None
    return e


def _emails_in(html: str) -> list[str]:
    found = []
    for m in EMAIL_RE.finditer(html):
        e = _clean_email(m.group(0))
        if e and e not in found:
            found.append(e)
    return found


def _get(url: str) -> str:
    if "://" not in url:
        url = "http://" + url
    req = Request(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) theoforge-contact-scan/1.0"})
    try:
        with urlopen(req, timeout=10) as r:
            raw = r.read(400_000)
            return raw.decode("utf-8", "ignore")
    except Exception:
        return ""


def _links(html: str, base: str) -> list[str]:
    urls = []
    for m in re.finditer(r'href=["\']([^"\']+)["\']', html, re.I):
        href = m.group(1)
        if href.startswith(("mailto:", "tel:", "#", "javascript:")):
            continue
        if CONTACT_HINT.search(href):
            u = urljoin(base, href)
            if u not in urls:
                urls.append(u)
    return urls[:4]


def scan(row):
    name, industry, location, phone, website = row
    home = website if website.startswith("http") else "http://" + website
    html = _get(home)
    emails = _emails_in(html) if html else []
    # contact/about links found on the home page + common paths
    candidates = _links(html, home) if html else []
    parsed = urlparse(home)
    base = f"{parsed.scheme}://{parsed.netloc}"
    for p in ("/contact", "/contact-us", "/about", "/about-us"):
        u = base + p
        if u not in candidates:
            candidates.append(u)
    for u in candidates[:4]:
        if len(emails) >= 3:
            break
        page = _get(u)
        for e in _emails_in(page):
            if e not in emails:
                emails.append(e)
    return (name, industry, location, phone, website, emails)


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

    with ThreadPoolExecutor(max_workers=8) as ex:
        results = [r for r in ex.map(scan, rows) if r and r[5]]

    outfile = OUT / f"email-scan-{date}.csv"
    with outfile.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["name", "industry", "location", "phone", "website", "emails"])
        for r in results:
            w.writerow([r[0], r[1], r[2], r[3], r[4], "; ".join(r[5])])

    print(f"scanned {len(rows)} sites, {len(results)} with email addresses -> {outfile}")
    for r in results:
        print(f"- {r[0]} | {r[2]} | {r[5]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
