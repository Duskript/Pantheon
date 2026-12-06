#!/usr/bin/env python3
"""Backfill `event_embeddings` for cold_events that have no vector yet.

WHY THIS EXISTS
---------------
`event_embeddings` is a sqlite-vec `vec0` virtual table holding one 384-dim BGE
vector per cold_event. The retrieval fusion weights the vector lane at 0.05-0.20
and the hybrid scorer silently degrades to FTS5 when a row has no vector — so an
unembedded corpus does not error, it just quietly stops being semantically
searchable.

Measured 2026-12-06: 86,451 cold_events vs 11,895 embedded rows. 86% of the
corpus had no vector. Nothing in the extraction path calls the embedder
(`lib/ichor/entities/l2_llm.py` writes entities/relationships only), so the gap
only widens as events arrive. This script closes it and, on a timer, keeps it
closed.

DESIGN NOTES
------------
* One process, one model, single-threaded. `lib/ichor/embedder.py` is built that
  way on purpose: ChromaDB-era parallelism was the source of OOM kills on this
  hardware (11 GiB RAM, shared with the gateway, god profiles and a llama box).
* Resumable. Each batch commits before the next starts, and the selection query
  is "missing" rows, so a kill mid-run loses at most one batch of work.
* Idempotent. Re-running embeds nothing new.
* Bounded. `--limit` caps a run so a timer invocation cannot turn into an
  unbounded CPU burn.

USAGE
-----
    # how far behind are we?
    python3 scripts/backfill-event-embeddings.py --status

    # one bounded pass (what the timer runs)
    python3 scripts/backfill-event-embeddings.py --limit 900

    # drain the whole backlog once, in the background
    nohup python3 scripts/backfill-event-embeddings.py --limit 0 \
        > logs/embed-events.log 2>&1 &

    # different batch size / model
    python3 scripts/backfill-event-embeddings.py --batch 96
    ICHOR_EMBED_MODEL=BAAI/bge-small-en-v1.5 python3 ...
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sqlite3
import sys
import time
from pathlib import Path

PANTHEON_ROOT = "/home/konan/pantheon"
if PANTHEON_ROOT not in sys.path:
    sys.path.insert(0, PANTHEON_ROOT)

_HOME = Path(os.environ.get("ICHOR_HOME", "/home/konan"))
DB_PATH = Path(os.environ.get("ICHOR_DB_PATH", str(_HOME / ".hermes" / "ichor.db")))

logger = logging.getLogger("ichor.embed_backfill")

# raw_text can be a whole tool transcript. BGE-small truncates at 512 tokens
# (~2k chars) anyway, so shipping 40 KB through the tokenizer buys nothing and
# costs real time. Measured on this box: 2000 chars -> 3.0 vec/s, 1000 chars ->
# ~4.6 vec/s with no change in the retained context window that matters for
# retrieval, because the head of an event carries its subject.
MAX_CHARS = 1000

_stop = False


def _handle_signal(signum, _frame):
    global _stop
    _stop = True
    logger.warning("signal %s received — finishing the current batch", signum)


def _connect() -> sqlite3.Connection:
    """Open the DB with sqlite-vec loaded and the vec0 table usable."""
    import sqlite_vec

    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.enable_load_extension(True)
    try:
        sqlite_vec.load(conn)
    finally:
        conn.enable_load_extension(False)
    return conn


def _pending_count(conn: sqlite3.Connection) -> int:
    return int(
        conn.execute(
            "SELECT COUNT(*) FROM cold_events ce "
            "WHERE ce.raw_text IS NOT NULL AND TRIM(ce.raw_text) != '' "
            "AND NOT EXISTS ("
            "  SELECT 1 FROM event_embeddings_rowids r WHERE r.rowid = ce.id"
            ")"
        ).fetchone()[0]
    )


def _fetch_batch(conn: sqlite3.Connection, limit: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT ce.id, ce.raw_text FROM cold_events ce "
        "WHERE ce.raw_text IS NOT NULL AND TRIM(ce.raw_text) != '' "
        "AND NOT EXISTS ("
        "  SELECT 1 FROM event_embeddings_rowids r WHERE r.rowid = ce.id"
        ")"
        "ORDER BY ce.id LIMIT ?",
        (limit,),
    ).fetchall()


def _status() -> int:
    conn = _connect()
    try:
        total = conn.execute("SELECT COUNT(*) FROM cold_events").fetchone()[0]
        embedded = conn.execute(
            "SELECT COUNT(*) FROM event_embeddings_rowids"
        ).fetchone()[0]
        pending = _pending_count(conn)
        try:
            vec_version = conn.execute("SELECT vec_version()").fetchone()[0]
        except sqlite3.Error:
            vec_version = "unavailable"
        print("\n📊 event_embeddings backlog")
        print("=" * 52)
        print(f"   cold_events:              {total:,}")
        print(f"   already embedded:         {embedded:,}")
        print(f"   pending (non-empty text): {pending:,}")
        coverage = (embedded / total * 100) if total else 0.0
        print(f"   coverage:                 {coverage:.1f}%")
        print(f"   sqlite-vec:               {vec_version}")
        print(f"   db:                       {DB_PATH}")
        return 0
    finally:
        conn.close()


def _run(limit: int, batch: int) -> int:
    from lib.ichor.embedder import embed, EmbedderUnavailable

    conn = _connect()
    started = time.time()
    try:
        pending_before = _pending_count(conn)
        logger.info("pending before run: %d (limit=%s batch=%d)",
                    pending_before, limit or "unlimited", batch)
        if pending_before == 0:
            print("nothing to embed — vector lane is current")
            return 0

        done = 0
        failed = 0
        while not _stop:
            if limit and done >= limit:
                logger.info("hit --limit %d, stopping", limit)
                break
            want = batch if not limit else min(batch, limit - done)
            rows = _fetch_batch(conn, want)
            if not rows:
                break

            texts = []
            ids = []
            for r in rows:
                text = (r["raw_text"] or "").strip()
                if not text:
                    continue
                ids.append(int(r["id"]))
                texts.append(text[:MAX_CHARS])

            if not texts:
                break

            try:
                vectors = embed(texts)
            except EmbedderUnavailable as exc:
                logger.error("embedder unavailable: %s", exc)
                return 2

            if not vectors or len(vectors) != len(texts):
                # The embedder returns [] on transient failure. Do not advance
                # silently: stop so the next run retries the same rows.
                logger.error(
                    "embedder returned %s vectors for %d texts — stopping this run",
                    len(vectors) if vectors else 0, len(texts),
                )
                failed += len(texts)
                return 3

            import struct

            rows_to_write = [
                (eid, struct.pack("384f", *vec))
                for eid, vec in zip(ids, vectors)
                if len(vec) == 384
            ]
            if rows_to_write:
                conn.executemany(
                    "INSERT OR REPLACE INTO event_embeddings(event_id, embedding) "
                    "VALUES (?, ?)",
                    rows_to_write,
                )
                conn.commit()
            done += len(rows_to_write)

            elapsed = time.time() - started
            rate = done / elapsed if elapsed > 0 else 0.0
            remaining = max(0, pending_before - done)
            eta = (remaining / rate / 60.0) if rate > 0 else float("inf")
            logger.info(
                "embedded %d/%d (%.1f vec/s, %.1f min left)",
                done, pending_before, rate, eta,
            )

        elapsed = time.time() - started
        remaining = _pending_count(conn)
        print(
            f"done: {done} embedded in {elapsed:.1f}s "
            f"({done / elapsed:.1f} vec/s); {remaining} still pending"
        )
        return 0 if failed == 0 else 1
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Backfill event_embeddings for cold_events (sqlite-vec + BGE).",
    )
    parser.add_argument("--limit", type=int, default=900,
                        help="max vectors per run; 0 = drain everything (default 900)")
    parser.add_argument("--batch", type=int, default=64,
                        help="vectors per embed call (default 64)")
    parser.add_argument("--status", action="store_true",
                        help="show the backlog and exit")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    if not DB_PATH.exists():
        logger.error("db not found: %s", DB_PATH)
        return 1
    if args.status:
        return _status()
    return _run(limit=max(0, args.limit), batch=max(1, args.batch))


if __name__ == "__main__":
    sys.exit(main())
