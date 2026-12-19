#!/usr/bin/env python3
"""ichor_life_p2.py — P2 life ingestion (docs/ichor-life-memory-design.md §5).

Connectors: twenty (client roster + pipeline), receipts (local receipt markdown).
Idempotent via ichor_events.content_hash. Dry-run by default.

  python3 ichor_life_p2.py twenty --apply
  python3 ichor_life_p2.py receipts --apply
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import time
import urllib.request

ICHOR_DB = "/home/konan/.hermes/ichor.db"
ENV_FILE = "/home/konan/.hermes/.env"
RECEIPTS = "/home/konan/receipts"


def env(key):
    val = os.environ.get(key)
    if val:
        return val
    try:
        with open(ENV_FILE) as fh:
            for line in fh:
                if line.startswith(key + "="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def now_str():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def sha(*parts):
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()


def twenty_rest(obj, limit=200):
    base = env("TWENTY_BASE_URL").rstrip("/")
    key = env("TWENTY_API_KEY")
    if not base or not key:
        raise SystemExit("twenty: TWENTY_BASE_URL / TWENTY_API_KEY missing")
    out, token, seen = [], None, set()
    while True:
        url = f"{base}/rest/{obj}?limit={limit}"
        req = urllib.request.Request(url, headers={"Authorization": "Bearer " + key})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode()).get("data", {})
        recs = data.get(obj) or []
        if not recs:
            break
        for r in recs:
            if r["id"] in seen:
                continue
            seen.add(r["id"])
            out.append(r)
        if len(recs) < limit:
            break
        token = recs[-1]["id"]
        break  # Twenty REST cursor pagination is optional; roster is small
    return out


def event_exists(con, h):
    return con.execute("select 1 from ichor_events where content_hash=? limit 1", (h,)).fetchone() is not None


def add_event(con, sid, subject, predicate, obj, raw_text, source, occurred, h, importance=60, trust=80):
    con.execute(
        "insert into ichor_events(session_id, event_type, subject, predicate, object, raw_text,"
        " source, god_name, created_at, occurred_start, importance, trust, maturity, status,"
        " content_hash) values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (sid, "life_event", str(subject)[:300], predicate, str(obj)[:300], raw_text[:4000],
         source, "ingest", now_str(), occurred, importance, trust, "validated", "active", h),
    )


def upsert_entity(con, name, etype, summary):
    row = con.execute(
        "select id from entities where lower(name)=lower(?) and type_id=? and status='active' limit 1",
        (name, etype)).fetchone()
    if row:
        return row[0], False
    cur = con.execute(
        "insert into entities(name, type_id, summary, confidence, status, created_at, updated_at, provisional)"
        " values (?,?,?,?,?,?,?,?)", (name[:200], etype, summary[:500], 0.9, "active", now_str(), now_str(), 0))
    return cur.lastrowid, True


def add_handle(con, eid, kind, value, source="twenty"):
    v = str(value or "").strip().lower()
    if not v:
        return False
    row = con.execute("select 1 from entity_handles where kind=? and value=? and entity_id=?",
                      (kind, v, eid)).fetchone()
    if row:
        return False
    con.execute("insert or ignore into entity_handles(entity_id, kind, value, confidence, source, is_shared)"
                " values (?,?,?,?,?,0)", (eid, kind, v, 0.9, source))
    return True


def ingest_twenty(con, apply):
    stats = {"companies": 0, "people": 0, "opportunities": 0, "new_events": 0,
             "new_entities": 0, "new_handles": 0, "dup": 0}
    companies = twenty_rest("companies")
    people = twenty_rest("people")
    opps = twenty_rest("opportunities")

    for c in companies:
        stats["companies"] += 1
        name = (c.get("name") or "").strip()
        if not name:
            continue
        h = sha("twenty", "company", c["id"], c.get("updatedAt"), name)
        if event_exists(con, h):
            stats["dup"] += 1
            continue
        addr = c.get("address") or {}
        city = addr.get("addressCity") or ""
        country = addr.get("addressCountry") or ""
        dom = (c.get("domainName") or {}).get("primaryLinkUrl") or ""
        raw = f"TheoForge CRM — company: {name}. Location: {city} {country}. Domain: {dom or 'none'}. Created {c.get('createdAt','')}."
        if not apply:
            stats["new_events"] += 1
            continue
        with con:
            add_event(con, "ingest:twenty", name, "crm_company", city or country or name, raw, "twenty",
                      c.get("createdAt"), h, importance=70, trust=90)
            eid, new = upsert_entity(con, name, "organization",
                                     f"Client/company in TheoForge's Twenty CRM. {city} {country}. {dom}")
            stats["new_entities"] += int(new)
            if dom:
                host = re.sub(r"^https?://", "", dom).strip("/").split("/")[0].lower()
                if host and add_handle(con, eid, "domain", host):
                    stats["new_handles"] += 1
        stats["new_events"] += 1

    for p in people:
        stats["people"] += 1
        nm = p.get("name") or {}
        first = (nm.get("firstName") or "").strip()
        last = (nm.get("lastName") or "").strip()
        full = " ".join(x for x in (first, last) if x).strip()
        if not full:
            continue
        emails = p.get("emails") or {}
        email = (emails.get("primaryEmail") or "").strip()
        phones = p.get("phones") or {}
        phone = (phones.get("primaryPhoneNumber") or "").strip()
        job = (p.get("jobTitle") or "").strip()
        h = sha("twenty", "person", p["id"], p.get("updatedAt"), full)
        if event_exists(con, h):
            stats["dup"] += 1
            continue
        raw = f"TheoForge CRM — contact: {full}. Role: {job or 'unknown'}. Email: {email or 'none'}. Phone: {phone or 'none'}."
        if not apply:
            stats["new_events"] += 1
            continue
        with con:
            add_event(con, "ingest:twenty", full, "crm_person", job or "contact", raw, "twenty",
                      p.get("createdAt"), h, importance=65, trust=90)
            eid, new = upsert_entity(con, full, "person",
                                     f"Client contact in TheoForge's Twenty CRM. {job}.")
            stats["new_entities"] += int(new)
            if email and add_handle(con, eid, "email", email):
                stats["new_handles"] += 1
            if phone and add_handle(con, eid, "phone", re.sub(r"\s+", "", phone)):
                stats["new_handles"] += 1
        stats["new_events"] += 1

    for o in opps:
        stats["opportunities"] += 1
        name = (o.get("name") or "").strip()
        if not name:
            continue
        amt = o.get("amount") or {}
        micros = amt.get("amountMicros") or 0
        try:
            dollars = float(micros) / 1_000_000
        except (TypeError, ValueError):
            dollars = 0.0
        stage = o.get("stage") or ""
        h = sha("twenty", "opportunity", o["id"], o.get("updatedAt"), name)
        if event_exists(con, h):
            stats["dup"] += 1
            continue
        raw = (f"TheoForge CRM — opportunity: {name}. Stage: {stage}. Amount: ${dollars:,.0f}. "
               f"Close: {o.get('closeDate') or 'unknown'}.")
        if not apply:
            stats["new_events"] += 1
            continue
        with con:
            add_event(con, "ingest:twenty", name, "crm_opportunity", stage or "opportunity", raw, "twenty",
                      o.get("createdAt"), h, importance=80, trust=90)
        stats["new_events"] += 1

    return stats


RECEIPT_RE = re.compile(r"^#\s*Receipt\s*[—-]\s*(\d{4}-\d{2}-\d{2})\s*[—-]\s*(.+)$", re.M)


def ingest_receipts(con, apply):
    stats = {"files": 0, "new_events": 0, "dup": 0}
    if not os.path.isdir(RECEIPTS):
        return stats
    for fn in sorted(os.listdir(RECEIPTS)):
        if not fn.endswith(".md") or fn == "INDEX.md":
            continue
        path = os.path.join(RECEIPTS, fn)
        try:
            text = open(path, encoding="utf-8").read()
        except OSError:
            continue
        st = os.stat(path)
        h = sha("receipt", fn, st.st_size, int(st.st_mtime))
        stats["files"] += 1
        if event_exists(con, h):
            stats["dup"] += 1
            continue
        m = RECEIPT_RE.search(text)
        date = m.group(1) if m else ""
        vendor = (m.group(2).strip() if m else fn)
        total = ""
        mt = re.search(r"\*\*Total:\*\*\s*\$([0-9.,]+)", text)
        if mt:
            total = mt.group(1)
        if not apply:
            stats["new_events"] += 1
            continue
        with con:
            add_event(con, "ingest:receipts", vendor, "receipt_total", total or "unknown",
                      text[:4000], "receipts", date, h, importance=60, trust=95)
        stats["new_events"] += 1
    return stats


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("twenty", "receipts"):
        p = sub.add_parser(name)
        p.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    con = sqlite3.connect(ICHOR_DB, timeout=30)
    con.row_factory = sqlite3.Row
    if args.cmd == "twenty":
        stats = ingest_twenty(con, args.apply)
    else:
        stats = ingest_receipts(con, args.apply)
    print(("APPLY " if args.apply else "DRY-RUN ") + args.cmd, stats)
    total = con.execute("select count(*) from ichor_events where god_name='ingest'").fetchone()[0]
    print("ingest events total:", total)
    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
