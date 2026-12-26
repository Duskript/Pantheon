#!/usr/bin/env python3
"""ichor_life_p0.py — P0 of the Ichor Life spec (docs/ichor-life-memory-design.md).

Steps (all additive, dry-run by default):
  1. schema: entity_handles, entity_merge_candidates, compound-identity columns
  2. re-point relationships that still hang off merged entities (orphan-edge bug §3.1a)
  3. seed the Fia/Sophia system node + its nine parts (§3.5a)
  4. seed Konan-family edges (Xander/Alexander = son)

Usage:
  python3 ichor_life_p0.py            # dry-run, prints what would change
  python3 ichor_life_p0.py --apply    # backup, then apply in one transaction
"""
import argparse
import datetime as dt
import os
import sqlite3
import sys

DB = os.path.expanduser("~/.hermes/ichor.db")

SYSTEM_ID = 4450
SYSTEM_NAME = "Fia"
SYSTEM_ALIASES = [
    "Fia", "fia", "Sofia", "Sophia", "Sophia Davies",
    "Sophia_Davies", "Fia Davies", "Fia Sophia Davies", "Fia Jerad Davies",
]
VARIANT_IDS = [32972, 33884, 30404, 34084, 33178]  # name-variant person rows -> fold into system
PARTS = [
    # Fia's own spellings are primary (Fia via Apollo, 2026-12-26);
    # Konan's original spellings (Whisper, Sephi) stay as aliases.
    ("Starlight", ["Whisper", "Starlight / Whisper"]),
    ("Sephie", ["Sephi"]),
    ("Xana", []),
    ("Reina", []),
    ("Rona", []),
    ("Akana", []),
    ("Andi", []),
    ("Akuma", []),
    ("Gaia", ["Gia"]),
]
XANDER_ID = 22728
XANDER_ALIASES = ["Xander", "Alexander", "alexander"]
SEED_PROV = "konan-seed-2026-12-19"

NEW_TABLES = [
    """CREATE TABLE IF NOT EXISTS entity_handles (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        entity_id INTEGER NOT NULL REFERENCES entities(id),
        kind TEXT NOT NULL,
        value TEXT NOT NULL,
        confidence REAL NOT NULL DEFAULT 1.0,
        source TEXT,
        is_shared INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(kind, value, entity_id)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_handles_value ON entity_handles(kind, value)",
    "CREATE INDEX IF NOT EXISTS idx_handles_entity ON entity_handles(entity_id)",
    """CREATE TABLE IF NOT EXISTS entity_merge_candidates (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        keep_id INTEGER NOT NULL,
        absorb_id INTEGER NOT NULL,
        reason TEXT NOT NULL,
        evidence TEXT,
        score REAL NOT NULL,
        status TEXT NOT NULL DEFAULT 'proposed',
        decided_by TEXT,
        decided_at TEXT,
        UNIQUE(keep_id, absorb_id)
    )""",
]

NEW_COLUMNS = [
    ("entities", "system_id", "INTEGER"),
    ("entities", "is_system", "INTEGER DEFAULT 0"),
    ("ichor_events", "speaker_entity_id", "INTEGER"),
    ("ichor_events", "attribution_method", "TEXT"),
    ("ichor_events", "attribution_confidence", "REAL"),
    ("ichor_claims", "speaker_entity_id", "INTEGER"),
    ("ichor_claims", "visibility", "TEXT DEFAULT 'system'"),
]

SYSTEM_SUMMARY = (
    "Fia (also Sophia / Sofia Davies) — the system node for one person with DID; "
    "nine parts: Starlight / Whisper, Sephie, Xana, Reina, Rona, Akana, Andi, Akuma, Gaia. "
    "Each part is a separate person who answers to Fia/Sophia."
)


def have_column(con, table, col):
    return any(r[1] == col for r in con.execute(f"pragma table_info({table})"))


def backup(db_path):
    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    dst = f"{db_path}.bak-life-p0-{ts}"
    src = sqlite3.connect(db_path)
    out = sqlite3.connect(dst)
    with out:
        src.backup(out)
    out.close()
    src.close()
    return dst


def count_orphans(con):
    a = con.execute(
        "select count(*) from relationships r join entities e on e.id=r.source_id"
        " where e.merged_into is not null").fetchone()[0]
    b = con.execute(
        "select count(*) from relationships r join entities e on e.id=r.target_id"
        " where e.merged_into is not null").fetchone()[0]
    return a, b


def repoint(con):
    """Re-point edges off merged entities onto their final canonical target.

    relationships has UNIQUE(type_id, source_id, target_id, valid_from), so a move that
    collides with an existing edge is merged by deletion of the redundant row.
    """
    prev = con.execute("PRAGMA foreign_keys").fetchone()[0]
    con.execute("PRAGMA foreign_keys=OFF")
    merged = dict(con.execute("select id, merged_into from entities where merged_into is not null").fetchall())

    def root(x):
        seen = set()
        while x in merged and x not in seen:
            seen.add(x)
            x = merged[x]
        return x

    rows = con.execute(
        "select id, type_id, source_id, target_id, coalesce(valid_from,'') vf from relationships"
    ).fetchall()
    keyed = {(r["type_id"], r["source_id"], r["target_id"], r["vf"]): r["id"] for r in rows}

    moves, deletes = [], set()
    for r in rows:
        rid = r["id"]
        oldk = (r["type_id"], r["source_id"], r["target_id"], r["vf"])
        ns, nt = root(r["source_id"]), root(r["target_id"])
        if ns == nt:
            deletes.add(rid)
            keyed.pop(oldk, None)
            continue
        if (ns, nt) == (r["source_id"], r["target_id"]):
            continue
        if keyed.get(oldk) == rid:
            keyed.pop(oldk, None)
        nk = (r["type_id"], ns, nt, r["vf"])
        if nk in keyed and keyed[nk] != rid:
            deletes.add(rid)
            continue
        keyed[nk] = rid
        moves.append((ns, nt, rid))

    for rid in deletes:
        con.execute("delete from relationships where id=?", (rid,))
    for ns, nt, rid in moves:
        con.execute("update relationships set source_id=?, target_id=? where id=?", (ns, nt, rid))
    con.execute(f"PRAGMA foreign_keys={1 if prev else 0}")
    return len(moves), len(deletes)


def add_alias(con, eid, name):
    exists = con.execute(
        "select 1 from entity_aliases where canonical_entity_id=? and alias=?", (eid, name)
    ).fetchone()
    if not exists:
        con.execute(
            "insert into entity_aliases(canonical_entity_id, alias, created_at) values (?,?,?)",
            (eid, name, dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        return 1
    return 0


def ensure_part(con, name, aliases, index, total, now):
    row = con.execute(
        "select id from entities where lower(name)=lower(?) and type_id='person' and system_id=?",
        (name, SYSTEM_ID)).fetchone()
    if row:
        return row[0], False
    summary = f"One of the {total} parts of {SYSTEM_NAME}'s system (position {index} in age order). A separate person."
    cur = con.execute(
        "insert into entities(name, type_id, summary, confidence, status, created_at, updated_at,"
        " provisional, system_id) values (?,?,?,?,?,?,?,?,?)",
        (name, "person", summary, 1.0, "active", now, now, 0, SYSTEM_ID),
    )
    eid = cur.lastrowid
    con.execute(
        "insert into relationships(type_id, source_id, target_id, confidence, weight, provenance,"
        " source_ref, valid_from, created_at, updated_at, provisional) values (?,?,?,?,?,?,?,?,?,?,?)",
        ("part_of", eid, SYSTEM_ID, 1.0, 1.0, SEED_PROV, "konan 2026-12-19", now, now, now, 0),
    )
    return eid, True


def run(apply):
    con = sqlite3.connect(DB, timeout=30)
    con.row_factory = sqlite3.Row
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    print(f"db       : {DB}")
    print(f"mode     : {'APPLY' if apply else 'DRY-RUN'}")
    con.execute("PRAGMA busy_timeout=30000")

    before_a, before_b = count_orphans(con)
    print(f"orphan edges before: src={before_a} tgt={before_b}")

    missing_tables = [t for t in ("entity_handles", "entity_merge_candidates")
                      if not con.execute("select 1 from sqlite_master where type='table' and name=?", (t,)).fetchone()]
    missing_cols = [(t, c) for t, c, _ in NEW_COLUMNS if not have_column(con, t, c)]
    print(f"schema   : {len(missing_tables)} tables, {len(missing_cols)} columns to add")
    for t, c in missing_cols:
        print(f"           + {t}.{c}")

    sysrow = con.execute("select id, name, type_id, status from entities where id=?", (SYSTEM_ID,)).fetchone()
    print("system   :", dict(sysrow) if sysrow else "MISSING")
    variants = con.execute(
        "select id, name from entities where id in (%s)" % ",".join("?" * len(VARIANT_IDS)), VARIANT_IDS
    ).fetchall()
    print("variants :", [(r["id"], r["name"]) for r in variants])

    existing_parts = con.execute(
        "select id, name from entities where system_id=?", (SYSTEM_ID,)).fetchall() if have_column(con, "entities", "system_id") else []
    print("parts    : existing", len(existing_parts), "→ to create", len(PARTS) - len(existing_parts))

    if not apply:
        # report-only: estimate post-repoint orphan count
        moved_est = con.execute(
            "select count(*) from relationships r where r.source_id in (select id from entities where merged_into is not null)"
            " or r.target_id in (select id from entities where merged_into is not null)").fetchone()[0]
        print(f"repoint  : ~{moved_est} edges would move; self-loops afterwards collapse")
        print("would create/ensure:")
        print("  - system aliases:", SYSTEM_ALIASES)
        print("  - parts:", [p[0] for p in PARTS])
        print("  - xander aliases:", XANDER_ALIASES)
        con.close()
        return 0

    bak = backup(DB)
    print("backup   :", bak)

    try:
        con.execute("BEGIN IMMEDIATE")
        for stmt in NEW_TABLES:
            con.execute(stmt)
        for t, c, d in NEW_COLUMNS:
            if not have_column(con, t, c):
                con.execute(f"alter table {t} add column {c} {d}")

        # 2. orphan edges
        moved, removed = repoint(con)
        after_a, after_b = count_orphans(con)
        print(f"repoint  : moved={moved} removed={removed} orphan_after={after_a}/{after_b}")

        # 3. system node
        alias_added = sum(add_alias(con, SYSTEM_ID, a) for a in SYSTEM_ALIASES)
        con.execute("update entities set is_system=1, system_id=NULL, summary=?, updated_at=? where id=?",
                    (SYSTEM_SUMMARY, now, SYSTEM_ID))
        merged_variants = 0
        for vid in VARIANT_IDS:
            v = con.execute("select id, name, status, merged_into from entities where id=?", (vid,)).fetchone()
            if v and v["status"] != "merged":
                con.execute("update entities set status='merged', merged_into=?, updated_at=? where id=?",
                            (SYSTEM_ID, now, vid))
                merged_variants += 1
                add_alias(con, SYSTEM_ID, v["name"])
        moved2, removed2 = repoint(con)
        if moved2 or removed2:
            print(f"repoint2 : moved={moved2} removed={removed2}")

        # parts
        created = []
        for i, (name, aliases) in enumerate(PARTS, start=1):
            eid, new = ensure_part(con, name, aliases, i, len(PARTS), now)
            if new:
                created.append((eid, name))
            for a in aliases:
                add_alias(con, eid, a)
            add_alias(con, eid, name)

        # 4. xander
        for a in XANDER_ALIASES:
            add_alias(con, XANDER_ID, a)

        con.commit()
    except Exception as exc:  # noqa: BLE001
        con.rollback()
        print("FAILED:", exc)
        con.close()
        return 1

    print(f"system   : aliases_added={alias_added} variants_merged={merged_variants}")
    print(f"parts    : created={len(created)}")
    for eid, name in created:
        print(f"           #{eid} {name}")
    print("xander   : aliases ensured", XANDER_ALIASES)
    a2, b2 = count_orphans(con)
    print(f"orphan edges after: src={a2} tgt={b2}")
    con.close()
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    sys.exit(run(args.apply))


if __name__ == "__main__":
    main()
