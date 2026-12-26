#!/usr/bin/env python3
"""athenaeum_docs_index.py — index the Athenaeum note corpus into ichor.db.

The Athenaeum is the document layer of the Ichor memory stack, but until now
`ichor_retrieve` could only see 30 rows of it: `reference_knowledge` holds the
Codex INDEX.md maps and nothing else. The 6,700 notes themselves were reachable
only by path (`athenaeum_read`) or by the link graph — never by a recall query.

This script fills that gap:

    athenaeum_docs       one row per markdown note (path, codex, title, body,
                         mtime, size, link degrees)
    athenaeum_docs_fts   FTS5 (porter unicode61) over title + body, external
                         content with insert/delete/update triggers, exactly
                         the shape `ichor_events_fts` already uses

`lib.ichor_hybrid.AthenaeumDocsBackend` queries these tables as the
`athenaeum` lane.

Scope rules match ~/athenaeum/scripts/link-index.py: skip hidden dirs, tmp,
node_modules, __pycache__, vendored clones (a VENDOR_MARKERS file in the dir)
and GitHub README dumps (`*/readmes/*`).

Incremental: a note whose (mtime, size) has not changed since the last run is
skipped; deleted notes are removed from both tables (triggers keep FTS honest).
Body text is truncated at MAX_BODY chars (20k) — enough for full-text recall on
normal notes while keeping the 900 KB conversation dumps from bloating the DB.

Usage:
    python3 scripts/athenaeum_docs_index.py [--full] [--quiet] [--json]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone

ROOT_DEFAULT = os.path.expanduser("~/athenaeum")
DB_DEFAULT = os.path.expanduser("~/.hermes/ichor.db")
LINKS_DB_DEFAULT = os.path.expanduser("~/.hermes/pantheon/athenaeum-links.db")

MAX_BODY = 20000

SKIP_DIRS = {
    ".git", "node_modules", "chromadb", ".chromadb", ".venv", "venv",
    "__pycache__", "tmp", ".obsidian", ".trash",
}
VENDOR_MARKERS = {
    "package.json", "pnpm-lock.yaml", "yarn.lock", "Cargo.toml", "go.mod",
    "pyproject.toml", "setup.py", "composer.json", "Gemfile",
    "mkdocs.yml", "docusaurus.config.js", "docusaurus.config.ts",
    "_config.yml", "conf.py", "hugo.toml",
}
IMPORT_DIR_NAMES = {"readmes"}

FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.S)
TITLE_RE = re.compile(r"^title:\s*(.+)$", re.M)
HEADING_RE = re.compile(r"^#\s+(.+)$", re.M)

SCHEMA = """
CREATE TABLE IF NOT EXISTS athenaeum_docs (
    id         INTEGER PRIMARY KEY,
    path       TEXT UNIQUE NOT NULL,
    codex      TEXT,
    title      TEXT,
    body       TEXT,
    mtime      REAL,
    size       INTEGER,
    links_out  INTEGER DEFAULT 0,
    links_in   INTEGER DEFAULT 0,
    updated_at TEXT
);
CREATE VIRTUAL TABLE IF NOT EXISTS athenaeum_docs_fts USING fts5(
    title, body,
    content='athenaeum_docs',
    content_rowid='id',
    tokenize='porter unicode61'
);
CREATE TRIGGER IF NOT EXISTS athenaeum_docs_fts_ai AFTER INSERT ON athenaeum_docs BEGIN
    INSERT INTO athenaeum_docs_fts(rowid, title, body)
    VALUES (new.id, coalesce(new.title, ''), coalesce(new.body, ''));
END;
CREATE TRIGGER IF NOT EXISTS athenaeum_docs_fts_ad AFTER DELETE ON athenaeum_docs BEGIN
    INSERT INTO athenaeum_docs_fts(athenaeum_docs_fts, rowid, title, body)
    VALUES ('delete', old.id, coalesce(old.title, ''), coalesce(old.body, ''));
END;
CREATE TRIGGER IF NOT EXISTS athenaeum_docs_fts_au
AFTER UPDATE OF title, body ON athenaeum_docs BEGIN
    INSERT INTO athenaeum_docs_fts(athenaeum_docs_fts, rowid, title, body)
    VALUES ('delete', old.id, coalesce(old.title, ''), coalesce(old.body, ''));
    INSERT INTO athenaeum_docs_fts(rowid, title, body)
    VALUES (new.id, coalesce(new.title, ''), coalesce(new.body, ''));
END;
CREATE INDEX IF NOT EXISTS idx_athenaeum_docs_codex ON athenaeum_docs(codex);
"""


# --------------------------------------------------------------------------- #
# Corpus walk (same scope rules as link-index.py)
# --------------------------------------------------------------------------- #

def find_vendor_dirs(root: str) -> set[str]:
    vendor: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        if VENDOR_MARKERS & set(filenames):
            vendor.add(os.path.realpath(dirpath))
            dirnames[:] = []
    return vendor


def walk_markdown(root: str):
    vendor = find_vendor_dirs(root)
    root_real = os.path.realpath(root)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        here = os.path.realpath(dirpath)
        if any(here == v or here.startswith(v + os.sep) for v in vendor):
            dirnames[:] = []
            continue
        if any(p in IMPORT_DIR_NAMES for p in os.path.relpath(here, root_real).split(os.sep)):
            dirnames[:] = []
            continue
        for name in sorted(filenames):
            if name.lower().endswith(".md"):
                abs_p = os.path.join(dirpath, name)
                yield os.path.relpath(abs_p, root).replace(os.sep, "/"), abs_p


def extract_title(text: str, rel: str) -> str:
    m = FRONTMATTER_RE.match(text[:2000])
    if m:
        t = TITLE_RE.search(m.group(1))
        if t:
            return t.group(1).strip().strip('"').strip("'")
    h = HEADING_RE.search(text[:4000])
    if h:
        return h.group(1).strip()
    return os.path.basename(rel)[:-3]


def link_degrees(links_db: str) -> dict[str, tuple[int, int]]:
    """path -> (links_out, links_in) from the link graph, when it exists."""
    if not os.path.exists(links_db):
        return {}
    deg: dict[str, tuple[int, int]] = {}
    try:
        conn = sqlite3.connect(f"file:{links_db}?mode=ro", uri=True, timeout=5)
        for path, n in conn.execute(
            "SELECT src, COUNT(*) FROM doc_links WHERE status IN ('resolved','ambiguous') GROUP BY src"
        ):
            out_, in_ = deg.get(path, (0, 0))
            deg[path] = (n, in_)
        for path, n in conn.execute(
            "SELECT dst, COUNT(*) FROM doc_links WHERE status IN ('resolved','ambiguous') GROUP BY dst"
        ):
            out_, in_ = deg.get(path, (0, 0))
            deg[path] = (out_, n)
        conn.close()
    except Exception:
        return {}
    return deg


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #

def index(root: str, db_path: str, full: bool = False) -> dict:
    root = os.path.realpath(root)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    conn = sqlite3.connect(db_path, timeout=30)
    conn.executescript(SCHEMA)
    conn.commit()

    files = list(walk_markdown(root))
    rels = {rel for rel, _ in files}

    states = {}
    for rel, abs_p in files:
        try:
            st = os.stat(abs_p)
        except OSError:
            continue
        states[rel] = (st.st_mtime, st.st_size, abs_p)

    deg = link_degrees(LINKS_DB_DEFAULT)

    # drop rows whose file vanished
    known = {r[0] for r in conn.execute("SELECT path FROM athenaeum_docs")}
    gone = known - rels
    for rel in gone:
        conn.execute("DELETE FROM athenaeum_docs WHERE path = ?", (rel,))

    if full:
        todo = list(rels)
    else:
        cached = {
            r[0]: (r[1], r[2])
            for r in conn.execute("SELECT path, mtime, size FROM athenaeum_docs")
        }
        todo = [
            rel for rel in rels
            if cached.get(rel) != (states[rel][0], states[rel][1])
        ]

    indexed = 0
    for rel in todo:
        mtime, size, abs_p = states[rel]
        try:
            with open(abs_p, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read(MAX_BODY + 4000)
        except OSError:
            continue
        body = text[:MAX_BODY]
        title = extract_title(text, rel)
        codex = rel.split("/", 1)[0] if "/" in rel else "(root)"
        out_n, in_n = deg.get(rel, (0, 0))
        conn.execute(
            "INSERT INTO athenaeum_docs (path, codex, title, body, mtime, size, links_out, links_in, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(path) DO UPDATE SET codex=excluded.codex, title=excluded.title,"
            " body=excluded.body, mtime=excluded.mtime, size=excluded.size,"
            " links_out=excluded.links_out, links_in=excluded.links_in, updated_at=excluded.updated_at",
            (rel, codex, title, body, mtime, size, out_n, in_n, now),
        )
        indexed += 1

    # Link degrees move whenever the link graph is rebuilt, even for unchanged
    # notes — refresh them for every row in one pass (cheap: one UPDATE per row
    # that actually differs).
    stale_deg = 0
    for rel, (mtime, size, _abs) in states.items():
        out_n, in_n = deg.get(rel, (0, 0))
        cur = conn.execute(
            "SELECT links_out, links_in FROM athenaeum_docs WHERE path = ?", (rel,)
        ).fetchone()
        if cur and (cur[0] != out_n or cur[1] != in_n):
            conn.execute(
                "UPDATE athenaeum_docs SET links_out = ?, links_in = ? WHERE path = ?",
                (out_n, in_n, rel),
            )
            stale_deg += 1

    conn.commit()
    total = conn.execute("SELECT COUNT(*) FROM athenaeum_docs").fetchone()[0]
    conn.close()
    return {
        "files": len(rels),
        "indexed": indexed,
        "degree_refreshed": stale_deg,
        "removed": len(gone),
        "total_rows": total,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.environ.get("ATHENAEUM_ROOT", ROOT_DEFAULT))
    ap.add_argument("--db", default=DB_DEFAULT)
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    res = index(args.root, args.db, full=args.full)
    res["seconds"] = round(time.time() - t0, 2)

    if args.quiet and not (res["indexed"] or res["removed"] or res["degree_refreshed"]):
        return 0
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(
            f"[athenaeum-docs] files={res['files']} indexed={res['indexed']} "
            f"degree_refreshed={res['degree_refreshed']} removed={res['removed']} "
            f"rows={res['total_rows']} ({res['seconds']}s)"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
