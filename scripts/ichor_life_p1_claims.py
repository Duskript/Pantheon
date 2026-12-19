#!/usr/bin/env python3
"""ichor_life_p1_claims.py — P1 truth ladder for Ichor Life (docs/ichor-life-memory-design.md §4).

  extract   LLM claim extraction from Konan's own turns in ~/.hermes/state.db
  promote   deterministic promotion: hypothesis -> confirmed, and temporal supersede
  report    counts by status / zone / source

Idempotent. Cursor in ichor_settings("claim_extract_cursor") = last state.db message id processed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sqlite3
import sys
import time

sys.path.insert(0, "/home/konan/pantheon")

STATE_DB = "/home/konan/.hermes/state.db"
ICHOR_DB = "/home/konan/.hermes/ichor.db"
KONAN_ID = 614
CURSOR_KEY = "claim_extract_cursor"
ZONES = ("business", "personal", "projects", "tangent")
TYPES = ("preference", "decision", "commitment", "fact", "relationship", "project", "blocker")
SKIP_SOURCES = ("cron", "oneshot", "subagent", "webhook", "pantheon-inbox-task-runner")

PROMPT = """You extract DURABLE MEMORY CLAIMS about Konan's life, business, people, and projects from his own messages.
Return ONLY a JSON array (no prose, no markdown fences). Each element:
{{"text": "...", "subject": "...", "predicate": "...", "object": "...", "type": "preference|decision|commitment|fact|relationship|project|blocker", "zone": "business|personal|projects|tangent", "confidence": 0.0-1.0, "msg": <index>}}

Rules:
- Only claims Konan HIMSELF states. Never invent, never infer beyond what he said.
- Canonical names: "Konan" (him), "Fia" (the person/system also called Sophia or Sofia), "Jared Davies", "Samuel Davies", "Xander" (his son), "TheoForge", "Pantheon".
- predicate is short snake_case: prefers, decided, is, owns, works_on, has_son, partner_of, lives_in, uses ...
- text is one clear third-person sentence, e.g. "Konan's son Xander is dealing with legal trouble."
- Skip: code, file paths, tool chatter, model names, configuration details, transient status, anything the assistant said.
- zone: personal (family, health, relationships, home), business (TheoForge, clients, revenue, sales), projects (Pantheon/Ichor/Olympus/software), tangent (other).
- confidence: 0.9+ explicit statement, 0.6-0.8 implied; drop anything below 0.5.
- If nothing durable, return [].

MESSAGES:
{messages}
"""


def ensure_schema(con):
    have = {r[1] for r in con.execute("pragma table_info(ichor_claims)")}
    for col in ("subject", "predicate", "object", "source_kind"):
        if col not in have:
            con.execute(f"alter table ichor_claims add column {col} TEXT")
    con.execute("create index if not exists idx_claims_subj_pred on ichor_claims(subject, predicate)")


def get_cursor(con):
    row = con.execute("select value from ichor_settings where key=?", (CURSOR_KEY,)).fetchone()
    return int(row[0]) if row and str(row[0]).isdigit() else 0


def set_cursor(con, mid):
    con.execute("insert into ichor_settings(key, value) values (?,?)"
                " on conflict(key) do update set value=excluded.value", (CURSOR_KEY, str(mid)))


def fetch_messages(cursor, limit):
    src = sqlite3.connect(f"file:{STATE_DB}?mode=ro", uri=True)
    q = ("select m.id, m.session_id, m.content, m.timestamp, s.source"
         " from messages m join sessions s on s.id = m.session_id"
         " where m.role='user' and length(m.content) > 60 and m.id > ?"
         " and s.source not in (%s) order by m.id limit ?" % ",".join("?" * len(SKIP_SOURCES)))
    rows = src.execute(q, (cursor, *SKIP_SOURCES, limit)).fetchall()
    src.close()
    return rows


def llm_call(prompt):
    from lib.ichor import llm
    prov = llm._load_provider_config("opencode-go")
    return llm._call_llm(prompt, prov, timeout=180)


def parse_json_array(raw):
    if not raw:
        return []
    txt = raw.strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```[a-zA-Z]*\s*", "", txt)
        txt = re.sub(r"```\s*$", "", txt)
    try:
        obj = json.loads(txt)
        if isinstance(obj, dict) and "claims" in obj:
            obj = obj["claims"]
        return obj if isinstance(obj, list) else []
    except (ValueError, TypeError):
        m = re.search(r"\[[\s\S]*\]", txt)
        if not m:
            return []
        try:
            return json.loads(m.group(0))
        except ValueError:
            return []


def iso(ts):
    try:
        return dt.datetime.fromtimestamp(float(ts), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, TypeError, OSError):
        return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def entity_id_for(name):
    if not name:
        return None
    try:
        from lib.ichor.entities.entity_resolve import resolve
        return resolve(str(name))
    except Exception:  # noqa: BLE001
        return None


def store_claims(con, claims, msgs, stats):
    """Insert claims for one batch. msgs: list of (id, session_id, content, ts, source)."""
    for c in claims:
        if not isinstance(c, dict):
            continue
        text = str(c.get("text") or "").strip()
        if len(text) < 8:
            continue
        subject = str(c.get("subject") or "").strip() or "Konan"
        pred = str(c.get("predicate") or "").strip()
        obj = str(c.get("object") or "").strip()
        typ = str(c.get("type") or "fact").strip().lower()
        zone = str(c.get("zone") or "tangent").strip().lower()
        if typ not in TYPES:
            typ = "fact"
        if zone not in ZONES:
            zone = "tangent"
        try:
            conf = float(c.get("confidence", 0.6))
        except (TypeError, ValueError):
            conf = 0.6
        conf = max(0.0, min(1.0, conf))
        if conf < 0.5:
            continue
        idx = c.get("msg")
        if not isinstance(idx, int) or idx < 0 or idx >= len(msgs):
            idx = 0
        mid, sid, content, ts, _src = msgs[idx]

        dup = con.execute(
            "select id from ichor_claims where lower(text)=lower(?)", (text,)).fetchone()
        if not dup and subject and pred and obj:
            dup = con.execute(
                "select id from ichor_claims where lower(coalesce(subject,''))=lower(?)"
                " and lower(coalesce(predicate,''))=lower(?) and lower(coalesce(object,''))=lower(?)",
                (subject, pred, obj)).fetchone()
        if dup:
            stats["dup"] += 1
            continue

        status = "confirmed" if (conf >= 0.75) else "hypothesis"
        cur = con.execute(
            "insert into ichor_claims(text, type, status, zone, confidence, valid_from, extracted_by,"
            " source_session_id, subject, predicate, object, source_kind, speaker_entity_id, visibility,"
            " created_at, updated_at) values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (text, typ, status, zone, conf, iso(ts), "konan-life", sid, subject, pred, obj,
             "user_turn", KONAN_ID, "system", dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
             dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        cid = cur.lastrowid
        con.execute(
            "insert or ignore into ichor_claim_evidence(claim_id, source_event_id, source_session_id, excerpt)"
            " values (?,?,?,?)", (cid, mid, sid, str(content)[:500]))
        for role, name in (("subject", subject), ("object", obj)):
            if name:
                con.execute(
                    "insert or ignore into ichor_claim_entities(claim_id, entity_name, role) values (?,?,?)",
                    (cid, name, role))
        stats["new"] += 1
        stats["confirmed" if status == "confirmed" else "hypothesis"] += 1


def cmd_extract(args):
    from concurrent.futures import ThreadPoolExecutor
    con = sqlite3.connect(ICHOR_DB, timeout=30)
    ensure_schema(con)
    cursor = args.since if args.since is not None else get_cursor(con)
    msgs = fetch_messages(cursor, args.limit)
    if not msgs:
        print("nothing new after cursor", cursor)
        return 0
    print(f"messages: {len(msgs)} (cursor {cursor} → {msgs[-1][0]})")

    batches = [msgs[i:i + args.batch] for i in range(0, len(msgs), args.batch)]
    prompts = []
    for batch in batches:
        body = "\n".join(f"[{j}] {str(m[2]).strip()[:1400]}" for j, m in enumerate(batch))
        prompts.append(PROMPT.format(messages=body))
    if args.dry_run:
        print(prompts[0][:1500])
        return 0

    def call_one(prompt):
        try:
            return llm_call(prompt)
        except Exception as exc:  # noqa: BLE001
            return "__ERR__:" + str(exc)[:200]

    stats = {"new": 0, "dup": 0, "confirmed": 0, "hypothesis": 0, "calls": 0, "errors": 0}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        raws = list(pool.map(call_one, prompts))
    for batch, raw in zip(batches, raws):
        if str(raw).startswith("__ERR__:"):
            stats["errors"] += 1
            print("  llm error:", raw[:160])
            continue
        stats["calls"] += 1
        claims = parse_json_array(raw)
        with con:
            store_claims(con, claims, batch, stats)
            set_cursor(con, batch[-1][0])
    print("extract:", stats)
    con.close()
    return 0


def cmd_promote(args):
    con = sqlite3.connect(ICHOR_DB, timeout=30)
    ensure_schema(con)
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    do_supersede = bool(getattr(args, "supersede", False))
    superseded = 0
    with con:
        # 1. human assertion (Konan's own turn, confident) or >=2 independent sessions
        cur = con.execute("""
            update ichor_claims set status='confirmed', updated_at=?
            where status='hypothesis' and (
                (source_kind='user_turn' and confidence >= 0.75)
                or (select count(distinct coalesce(e.source_session_id,'')) from ichor_claim_evidence e
                    where e.claim_id = ichor_claims.id) >= 2
            )
        """, (now,))
        promoted = cur.rowcount

        # 2. temporal close-out — OFF by default (needs semantic judgment).
        # Measured over-fire: naive (subject, predicate) grouping superseded 393 claims,
        # and even restricted to functional predicates it still produced 38 false conflicts
        # ("lives_in UTC-7" vs "lives_in /home/konan"). Contradictions stay visible
        # until an LLM nightly pass can judge them; see §4.2 of the spec.
        if do_supersede:
            FUNCTIONAL = ("partner_of", "spouse_of", "married_to", "works_at", "employer",
                          "age", "birthday", "email", "phone", "cell")
            rows = con.execute(
                "select id, lower(subject) sub, lower(predicate) pred, lower(object) obj, valid_from"
                " from ichor_claims"
                " where status in ('confirmed','hypothesis') and subject is not null and predicate is not null"
                " and lower(predicate) in (%s)"
                " order by coalesce(valid_from,''), id" % ",".join("?" * len(FUNCTIONAL)),
                FUNCTIONAL).fetchall()
            by_pair = {}
            for r in rows:
                by_pair.setdefault((r[1], r[2]), []).append(r)
            seen = set()
            for pair, items in by_pair.items():
                if len({i[3] for i in items}) < 2:
                    continue
                for older, newer in zip(items, items[1:]):
                    if older[3] == newer[3] or older[0] in seen:
                        continue
                    seen.add(older[0])
                    con.execute(
                        "update ichor_claims set status='superseded', superseded_by=?, valid_to=?,"
                        " updated_at=? where id=?", (newer[0], newer[4] or now, now, older[0]))
                    superseded += 1
    print(f"promote: promoted={promoted} superseded={superseded}"
          f" (supersede {'on' if do_supersede else 'disabled'})")
    cmd_report(args)
    con.close()
    return 0


def cmd_report(args):
    con = sqlite3.connect(ICHOR_DB, timeout=30)
    print("-- claims by extracted_by/status")
    for r in con.execute("select extracted_by, status, count(*) from ichor_claims group by 1,2 order by 3 desc"):
        print(f"  {r[0]:14s} {r[1]:11s} {r[2]}")
    print("-- konan-life by zone")
    for r in con.execute("select zone, count(*) from ichor_claims where extracted_by='konan-life' group by 1 order by 2 desc"):
        print(f"  {r[0] or 'NULL':10s} {r[1]}")
    print("-- konan-life by type")
    for r in con.execute("select type, count(*) from ichor_claims where extracted_by='konan-life' group by 1 order by 2 desc"):
        print(f"  {r[0]:12s} {r[1]}")
    print("-- top subjects")
    for r in con.execute("select subject, count(*) from ichor_claims where extracted_by='konan-life' group by 1 order by 2 desc limit 8"):
        print(f"  {str(r[0])[:24]:26s} {r[1]}")
    print("-- latest 5 claims")
    for r in con.execute("select id,status,zone,substr(text,1,110) from ichor_claims where extracted_by='konan-life' order by id desc limit 5"):
        print(f"  {r[0]} [{r[1]}|{r[2]}] {r[3]}")
    con.close()
    return 0


def cmd_approve(args):
    """Konan confirms a claim by id: ichor_life_p1_claims.py approve 123"""
    con = sqlite3.connect(ICHOR_DB, timeout=30)
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with con:
        con.execute("update ichor_claims set status='confirmed', confidence=1.0, updated_at=? where id=?",
                    (now, args.claim_id))
    print("confirmed claim", args.claim_id)
    con.close()
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    pe = sub.add_parser("extract")
    pe.add_argument("--limit", type=int, default=60)
    pe.add_argument("--batch", type=int, default=10)
    pe.add_argument("--since", type=int, default=None, help="override state.db cursor")
    pe.add_argument("--dry-run", action="store_true")
    pe.add_argument("--workers", type=int, default=6)
    pe.set_defaults(func=cmd_extract)

    pp = sub.add_parser("promote")
    pp.add_argument("--supersede", action="store_true", help="enable temporal supersede (off: conflicts stay visible)")
    pp.set_defaults(func=cmd_promote)

    pr = sub.add_parser("report")
    pr.set_defaults(func=cmd_report)

    pa = sub.add_parser("approve")
    pa.add_argument("claim_id", type=int)
    pa.set_defaults(func=cmd_approve)

    args = ap.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
