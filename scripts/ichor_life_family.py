#!/usr/bin/env python3
"""ichor_life_family.py — seed the Davies/Konan family relationships (P0 extension).

  Fia (system node 4450)  ── spouse_of ──  Jerad "Jared" Davies
  Fia                     ── partner_of ── Konan (girlfriend)
  Fia + Jerad             ── parent_of ── Samuel "Sammy" Davies

Also folds the duplicate person rows for Jerad and Samuel into one canonical node each.
Idempotent; dry-run by default.
"""
import argparse
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ichor_life_p0 import DB, add_alias, repoint  # noqa: E402
import sqlite3  # noqa: E402

PROV = "konan-stated-2026-12-19"

KONAN = 614
FIA = 4450
JERAD = 22884
SAMUEL = 22883

JERAD_ABSORB = [29622, 29710, 33885]
SAMUEL_ABSORB = [22885]

JERAD_NAME = "Jerad Davies"
JERAD_ALIASES = ["Jared", "Jared Davies", "Jerad", "Jerad_Davies", "Jerad Davies"]
SAMUEL_NAME = "Samuel Davies"
SAMUEL_ALIASES = ["Sammy", "sammy", "Sam", "sam", "Samuel", "Samuel Davies"]

SPOUSE_TYPE = ("spouse_of", "Source is the spouse of the target (symmetric).", 0)

EDGES = [
    ("partner_of", KONAN, FIA, "girlfriend/boyfriend"),
    ("partner_of", FIA, KONAN, "girlfriend/boyfriend"),
    ("spouse_of", FIA, JERAD, "husband/wife"),
    ("spouse_of", JERAD, FIA, "husband/wife"),
    ("parent_of", FIA, SAMUEL, "mother/son"),
    ("parent_of", JERAD, SAMUEL, "father/son"),
    ("child_of", SAMUEL, FIA, "son/mother"),
    ("child_of", SAMUEL, JERAD, "son/father"),
]


def ensure_type(con):
    row = con.execute("select id from relationship_types where id=?", (SPOUSE_TYPE[0],)).fetchone()
    if row:
        return False
    con.execute(
        "insert into relationship_types(id, description, is_temporal, is_directional, family, created_at)"
        " values (?,?,?,?,?,?)",
        (SPOUSE_TYPE[0], SPOUSE_TYPE[1], 0, SPOUSE_TYPE[2], "family",
         dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    )
    return True


def ensure_edge(con, type_id, src, tgt, note, now):
    row = con.execute(
        "select id from relationships where type_id=? and source_id=? and target_id=?",
        (type_id, src, tgt)).fetchone()
    if row:
        return False
    con.execute(
        "insert into relationships(type_id, source_id, target_id, confidence, weight, provenance,"
        " source_ref, valid_from, created_at, updated_at, provisional) values (?,?,?,?,?,?,?,?,?,?,?)",
        (type_id, src, tgt, 1.0, 1.0, PROV, note, now, now, now, 0),
    )
    return True


def merge_into(con, canonical, absorbs, name, aliases, now):
    merged = 0
    for aid in absorbs:
        r = con.execute("select id, name, status from entities where id=?", (aid,)).fetchone()
        if r and r["status"] != "merged":
            con.execute("update entities set status='merged', merged_into=?, updated_at=? where id=?",
                        (canonical, now, aid))
            add_alias(con, canonical, r["name"])
            merged += 1
    con.execute("update entities set name=?, updated_at=? where id=?", (name, now, canonical))
    added = sum(add_alias(con, canonical, a) for a in aliases)
    return merged, added


def run(apply):
    con = sqlite3.connect(DB, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout=30000")
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    print(f"db     : {DB}")
    print(f"mode   : {'APPLY' if apply else 'DRY-RUN'}")
    have = {r["id"]: r for r in con.execute(
        "select id, name, status from entities where id in (?,?,?,?,?,?,?,?)",
        (KONAN, FIA, JERAD, SAMUEL, *JERAD_ABSORB, *SAMUEL_ABSORB))}
    for i, r in have.items():
        print(f"  {i:6d} {r['name']:18s} {r['status']}")

    if not apply:
        print("jerad  absorb:", JERAD_ABSORB, "->", JERAD, "as", JERAD_NAME)
        print("samuel absorb:", SAMUEL_ABSORB, "->", SAMUEL, "as", SAMUEL_NAME)
        print("type   add:", SPOUSE_TYPE[0] if not con.execute(
            "select 1 from relationship_types where id=?", (SPOUSE_TYPE[0],)).fetchone() else "(exists)")
        for t, s, d, n in EDGES:
            print(f"  edge   {t:11s} {s} -> {d}   ({n})")
        con.close()
        return 0

    try:
        con.execute("BEGIN IMMEDIATE")
        print("type   :", "added" if ensure_type(con) else "exists")
        jm, ja = merge_into(con, JERAD, JERAD_ABSORB, JERAD_NAME, JERAD_ALIASES, now)
        sm, sa = merge_into(con, SAMUEL, SAMUEL_ABSORB, SAMUEL_NAME, SAMUEL_ALIASES, now)
        moved, removed = repoint(con)
        print(f"merges : jerad +{jm} rows, samuel +{sm} rows; aliases +{ja}/+{sa}")
        print(f"repoint: moved={moved} removed={removed}")
        added = sum(ensure_edge(con, t, s, d, n, now) for t, s, d, n in EDGES)
        print(f"edges  : +{added} of {len(EDGES)}")
        con.commit()
    except Exception as exc:  # noqa: BLE001
        con.rollback()
        print("FAILED:", exc)
        con.close()
        return 1

    rows = con.execute(
        "select r.type_id, r.source_id, e.name, r.target_id, f.name from relationships r"
        " join entities e on e.id=r.source_id join entities f on f.id=r.target_id"
        " where r.provenance=? order by r.type_id", (PROV,)).fetchall()
    print("verify :")
    for r in rows:
        print(f"  {r[0]:11s} {r[2]:16s} -> {r[4]}")
    con.close()
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    sys.exit(run(args.apply))


if __name__ == "__main__":
    main()
