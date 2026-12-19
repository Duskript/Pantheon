#!/usr/bin/env python3
"""ichor_life_p3.py — P3 threads, goal anchors, dossiers (docs/ichor-life-memory-design.md §6).

Modes:
  threads   create threads/thread_nodes from l2_scenarios (commitments, follow-ups, blockers)
  dossiers  build entity_dossiers for the hot entity set (degree >= --min-degree, plus systems/parts)
  report    counts + sample dossier
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import time

DB = "/home/konan/.hermes/ichor.db"

DDL = [
    """CREATE TABLE IF NOT EXISTS threads (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        kind TEXT NOT NULL DEFAULT 'commitment',
        status TEXT NOT NULL DEFAULT 'open',
        owner TEXT,
        zone TEXT NOT NULL DEFAULT 'business',
        goal_id INTEGER REFERENCES strategic_goals(id),
        opened_at TEXT,
        closed_at TEXT,
        opened_by_scenario INTEGER,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(title)
    )""",
    """CREATE TABLE IF NOT EXISTS thread_nodes (
        thread_id INTEGER NOT NULL,
        entity_id INTEGER NOT NULL,
        role TEXT,
        PRIMARY KEY(thread_id, entity_id)
    )""",
    """CREATE TABLE IF NOT EXISTS entity_dossiers (
        entity_id INTEGER PRIMARY KEY,
        summary TEXT,
        last_events TEXT,
        open_threads TEXT,
        related_people TEXT,
        claims TEXT,
        updated_at TEXT NOT NULL
    )""",
]

KIND_MAP = {
    "open_commitment": "commitment",
    "follow_up_pending": "follow_up",
    "recurring_blocker": "blocker",
    "cross_session": "project",
}

ZONE_RULES = (
    ("theoforge", "business"), ("client", "business"), ("revenue", "business"),
    ("invoice", "business"), ("proposal", "business"), ("sales", "business"),
    ("fia", "personal"), ("sophia", "personal"), ("samuel", "personal"), ("xander", "personal"),
    ("family", "personal"), ("health", "personal"), ("med", "personal"),
    ("pantheon", "projects"), ("ichor", "projects"), ("hermes", "projects"),
)


def zone_for(text):
    t = (text or "").lower()
    for needle, z in ZONE_RULES:
        if needle in t:
            return z
    return "tangent"


def ensure_schema(con):
    for stmt in DDL:
        con.execute(stmt)


def seed_threads(con):
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    rows = con.execute(
        "select id, title, pattern_type, status, first_seen, last_seen, confidence from l2_scenarios"
        " where pattern_type in ('open_commitment','follow_up_pending','recurring_blocker','cross_session')"
    ).fetchall()
    added = 0
    for r in rows:
        title = (r["title"] or "").strip()[:300]
        if not title:
            continue
        status = "open" if (r["status"] or "active") == "active" else "resolved"
        kind = KIND_MAP.get(r["pattern_type"], "commitment")
        exists = con.execute("select id from threads where title=?", (title,)).fetchone()
        if exists:
            continue
        cur = con.execute(
            "insert into threads(title, kind, status, zone, opened_at, closed_at, opened_by_scenario, created_at)"
            " values (?,?,?,?,?,?,?,?)",
            (title, kind, status, zone_for(title), r["first_seen"] or now,
             None if status == "open" else (r["last_seen"] or now), r["id"], now))
        added += 1
        tid = cur.lastrowid
        # link entities mentioned in the title
        for e in con.execute(
                "select id, name from entities where status='active' and length(name) >= 4"
                " and lower(?) like '%' || lower(name) || '%' limit 6", (title,)):
            con.execute("insert or ignore into thread_nodes(thread_id, entity_id, role) values (?,?,?)",
                        (tid, e["id"], "mentioned"))
    return added


def _fts_name(con, name):
    """Quoted FTS expression for a name."""
    safe = str(name).replace('"', '""').strip()
    return f'"{safe}"' if len(safe) >= 3 else None


def build_dossier(con, eid, name, now):
    row = con.execute("select summary from entities where id=?", (eid,)).fetchone()
    summary = (row["summary"] if row else "") or ""
    events = []
    q = _fts_name(con, name)
    if q:
        try:
            for r in con.execute(
                    "select e.id, e.created_at, substr(replace(coalesce(e.raw_text,''), char(10), ' '), 1, 160)"
                    " from ichor_events_fts f join ichor_events e on e.id = f.rowid"
                    " where ichor_events_fts match ? order by e.id desc limit 5", (q,)):
                events.append({"id": r[0], "ts": r[1], "one_liner": r[2]})
        except sqlite3.OperationalError:
            pass
    threads = [dict(id=t[0], title=t[1][:120], status=t[2]) for t in con.execute(
        "select t.id, t.title, t.status from thread_nodes tn join threads t on t.id=tn.thread_id"
        " where tn.entity_id=? order by t.id desc limit 5", (eid,))]
    seen_people = {}
    for p in con.execute(
            "select e.id, e.name, r.type_id, r.weight from relationships r join entities e"
            " on e.id = case when r.source_id=? then r.target_id else r.source_id end"
            " where (r.source_id=? or r.target_id=?) and e.status='active'"
            " and (e.type_id='person' or e.is_system=1) order by coalesce(r.weight,0) desc limit 24",
            (eid, eid, eid)):
        if p[0] in seen_people:
            continue
        seen_people[p[0]] = dict(entity_id=p[0], name=p[1], rel=p[2], weight=round(p[3] or 0, 2))
        if len(seen_people) >= 8:
            break
    people = list(seen_people.values())
    claims = [dict(id=c[0], text=c[1][:160], status=c[2]) for c in con.execute(
        "select id, text, status from ichor_claims where lower(coalesce(subject,''))=lower(?)"
        " or lower(coalesce(object,''))=lower(?) or lower(text) like ? order by id desc limit 5",
        (name, name, f"%{str(name).lower()}%"))]
    con.execute(
        "insert into entity_dossiers(entity_id, summary, last_events, open_threads, related_people, claims, updated_at)"
        " values (?,?,?,?,?,?,?) on conflict(entity_id) do update set"
        " summary=excluded.summary, last_events=excluded.last_events, open_threads=excluded.open_threads,"
        " related_people=excluded.related_people, claims=excluded.claims, updated_at=excluded.updated_at",
        (eid, summary, json.dumps(events), json.dumps(threads), json.dumps(people), json.dumps(claims), now))


def build_dossiers(con, min_degree, limit):
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    rows = con.execute("""
        select e.id, e.name from entities e
        where e.status='active' and (
            e.is_system=1 or e.system_id is not null
            or e.type_id='person'
            or (select count(*) from relationships r where r.source_id=e.id or r.target_id=e.id) >= ?
        )
        order by (e.is_system=1) desc, (e.system_id is not null) desc,
                 (select count(*) from relationships r where r.source_id=e.id or r.target_id=e.id) desc
        limit ?
    """, (min_degree, limit)).fetchall()
    t0 = time.time()
    for i, r in enumerate(rows, 1):
        build_dossier(con, r["id"], r["name"], now)
        if i % 500 == 0:
            print(f"  dossiers {i}/{len(rows)} ({time.time() - t0:.1f}s)", flush=True)
    return len(rows), time.time() - t0


def cmd_threads(args):
    con = sqlite3.connect(DB, timeout=30)
    con.row_factory = sqlite3.Row
    with con:
        ensure_schema(con)
        added = seed_threads(con)
        linked = con.execute("select count(*) from thread_nodes").fetchone()[0]
    print(f"threads: +{added}; thread_nodes={linked}; total={con.execute('select count(*) from threads').fetchone()[0]}")
    con.close()
    return 0


def cmd_dossiers(args):
    con = sqlite3.connect(DB, timeout=30)
    con.row_factory = sqlite3.Row
    with con:
        ensure_schema(con)
        n, took = build_dossiers(con, args.min_degree, args.limit)
    print(f"dossiers: {n} built in {took:.1f}s")
    con.close()
    return 0


def cmd_report(args):
    con = sqlite3.connect(DB, timeout=30)
    con.row_factory = sqlite3.Row
    print("threads:", con.execute("select count(*) from threads").fetchone()[0],
          "open:", con.execute("select count(*) from threads where status='open'").fetchone()[0])
    for r in con.execute("select status, count(*) from threads group by 1"):
        print("  ", r[0], r[1])
    print("dossiers:", con.execute("select count(*) from entity_dossiers").fetchone()[0])
    row = con.execute("select * from entity_dossiers where entity_id=?", (args.entity_id,)).fetchone()
    if row:
        print("\ndossier", args.entity_id, ":", (row["summary"] or "")[:200])
        print("  events:", json.loads(row["last_events"] or "[]")[:2])
        print("  people:", json.loads(row["related_people"] or "[]")[:4])
        print("  threads:", json.loads(row["open_threads"] or "[]")[:2])
        print("  claims:", json.loads(row["claims"] or "[]")[:3])
    con.close()
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    pt = sub.add_parser("threads")
    pt.set_defaults(func=cmd_threads)
    pd = sub.add_parser("dossiers")
    pd.add_argument("--min-degree", type=int, default=8)
    pd.add_argument("--limit", type=int, default=2500)
    pd.set_defaults(func=cmd_dossiers)
    pr = sub.add_parser("report")
    pr.add_argument("--entity-id", type=int, default=4450)
    pr.set_defaults(func=cmd_report)
    args = ap.parse_args()
    raise SystemExit(args.func(args))


if __name__ == "__main__":
    main()
