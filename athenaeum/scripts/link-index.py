#!/usr/bin/env python3
"""link-index.py — build the Athenaeum document link graph.

Scans every markdown file under the Athenaeum for two kinds of links:

  1. wikilinks        [[target]]  [[target|alias]]  [[target#heading]]
  2. relative links   [text](relative/path.md)

and resolves each one against the real tree, then stores the edges in a small
SQLite database so the MCP layer can answer:

    athenaeum_links(path)      -> what does this note point at?
    athenaeum_backlinks(path)  -> what points at this note?
    athenaeum_dangling()       -> which links go nowhere?

Everything is deterministic text parsing — no model, no network, no tokens.
This is the same thing Obsidian's backlink pane does, just readable by agents.

Storage: ~/.hermes/pantheon/athenaeum-links.db
  doc_link_files(src, mtime, size, scanned_at)
  doc_links(src, dst, raw, kind, status, candidates, line_no)

Incremental: a file whose (mtime, size) is unchanged since the last scan is
skipped. Pass --full to rescan everything.

Usage:
    python3 link-index.py [--full] [--root PATH] [--quiet]
"""

from __future__ import annotations

import argparse
import json
import os
import posixpath
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone

ROOT_DEFAULT = os.path.expanduser("~/athenaeum")
DB_DEFAULT = os.path.expanduser("~/.hermes/pantheon/athenaeum-links.db")

SKIP_DIRS = {
    ".git", "node_modules", "chromadb", ".chromadb", ".venv", "venv",
    "__pycache__", "tmp", ".obsidian", ".trash",
}

# Imported material is not Athenaeum knowledge: a git clone, a scraped docs
# site, or a batch of GitHub READMEs. Its links point at that project's own
# files (LICENSE, /changelog, ../docs/x.md) and would otherwise show up as
# thousands of fake broken links. A directory carrying any of these marker
# files is treated as vendored and skipped whole.
VENDOR_MARKERS = {
    "package.json", "pnpm-lock.yaml", "yarn.lock", "Cargo.toml", "go.mod",
    "pyproject.toml", "setup.py", "composer.json", "Gemfile",
    "mkdocs.yml", "docusaurus.config.js", "docusaurus.config.ts",
    "_config.yml", "conf.py", "hugo.toml",
}
# GitHub README dumps: .../readmes/<owner>__<repo>/README.md
IMPORT_DIR_NAMES = {"readmes"}

WIKILINK_RE = re.compile(r"\[\[([^\[\]\n]+?)\]\]")
MDLINK_RE = re.compile(r"\[[^\]\n]*\]\(([^)\n]+)\)")
FENCE_RE = re.compile(r"^(```|~~~).*?^\1", re.M | re.S)
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")


# --------------------------------------------------------------------------- #
# Index helpers
# --------------------------------------------------------------------------- #

def find_vendor_dirs(root: str) -> set[str]:
    """Return realpaths of vendored trees inside the Athenaeum root.

    A directory is vendored when it directly carries any VENDOR_MARKERS file
    (package.json, mkdocs.yml, docusaurus.config.js, Cargo.toml, ...). That
    catches git clones and scraped documentation sites dropped into research/
    by a god. Their internal links are relative to the imported project, not to
    the Athenaeum, so including them turns the broken-link report into noise
    (1,474 of 3,490 edges on the first full scan came from one such clone).

    The walk stops descending at a marker, so one hit covers the whole subtree.
    """
    vendor: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        if VENDOR_MARKERS & set(filenames):
            vendor.add(os.path.realpath(dirpath))
            dirnames[:] = []
    return vendor


def walk_markdown(root: str):
    """Yield (rel_path, abs_path) for every markdown file we own.

    Skipped, in order:
      1. SKIP_DIRS and any hidden directory (.git, node_modules, chromadb, tmp, ...)
      2. vendored trees from find_vendor_dirs() — imported clones and docs sites
      3. import dumps whose path contains a name in IMPORT_DIR_NAMES (readmes/)

    Only files that survive all three are considered Athenaeum knowledge, and
    only those enter the link graph.
    """
    root_real = os.path.realpath(root)
    vendor = find_vendor_dirs(root)

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        here = os.path.realpath(dirpath)
        # path is inside (or is) a vendored tree
        if any(here == v or here.startswith(v + os.sep) for v in vendor):
            dirnames[:] = []
            continue
        rel_here = os.path.relpath(here, root_real)
        if any(part in IMPORT_DIR_NAMES for part in rel_here.split(os.sep)):
            dirnames[:] = []
            continue
        for name in sorted(filenames):
            if name.lower().endswith(".md"):
                abs_p = os.path.join(dirpath, name)
                rel = os.path.relpath(abs_p, root).replace(os.sep, "/")
                yield rel, abs_p


def build_lookup(rels):
    """Two lookup structures: exact path -> rel, and path suffix -> [rels]."""
    exact = {}
    suffixes = {}
    for rel in rels:
        stem = rel[:-3] if rel.lower().endswith(".md") else rel
        exact[rel] = rel
        exact[stem] = rel
        parts = stem.split("/")
        # every trailing path fragment, longest to shortest
        for i in range(len(parts)):
            frag = "/".join(parts[i:])
            suffixes.setdefault(frag, []).append(rel)
    return exact, suffixes


def _strip_link(raw: str) -> str:
    """Normalize a wikilink/markdown target down to a bare path."""
    t = raw.strip()
    t = t.split("|", 1)[0]          # [[target|alias]]
    t = t.split("#", 1)[0]          # [[target#heading]]
    t = t.strip().strip("<>").strip('"').strip("'")
    if t.startswith("./"):
        t = t[2:]
    t = t.lstrip("/")
    if "%20" in t:
        t = t.replace("%20", " ")
    return t


def _is_external(t: str) -> bool:
    low = t.lower()
    return (
        low.startswith(("http://", "https://", "mailto:", "tel:", "ftp://", "#"))
        or "://" in low
    )


def resolve(target: str, src_rel: str, exact: dict, suffixes: dict,
            root: str = "", abs_src: str = ""):
    """Return (dst_or_None, status, candidates).

    A relative link that climbs out of the Athenaeum (``../../../pantheon/...``)
    is not a broken link if the file exists on disk — it is a deliberate pointer
    at a sibling Pantheon tree. Those come back as ``external`` so the dangling
    report stays about Athenaeum-internal expectations.
    """
    if not target:
        return None, "self", 0

    candidates = []

    # 1. exact path match (with or without .md)
    if target in exact:
        candidates = [exact[target]]
    else:
        # 2. relative to the source file's directory (markdown links)
        src_dir = posixpath.dirname(src_rel)
        joined = posixpath.normpath(posixpath.join(src_dir, target))
        if joined in exact:
            candidates = [exact[joined]]
        elif joined.startswith("../"):
            if abs_src and root:
                outside = os.path.normpath(os.path.join(os.path.dirname(abs_src), target))
                if os.path.exists(outside):
                    return outside, "external", 1
        else:
            # 3. path suffix match (wikilinks name a fragment of the path)
            if target in suffixes:
                candidates = list(suffixes[target])
            elif target + ".md" in suffixes:
                candidates = list(suffixes[target + ".md"])

    if not candidates:
        return None, "dangling", 0
    if len(candidates) > 1:
        # prefer the shallowest path; keep the count so the caller can flag it
        candidates.sort(key=lambda r: (r.count("/"), len(r), r))
        return candidates[0], "ambiguous", len(candidates)

    dst = candidates[0]
    if dst == src_rel:
        return dst, "self", 1
    return dst, "resolved", 1


def extract_links(text: str):
    """Yield (kind, raw_target, line_no) from markdown text, code blocks stripped."""
    # Blank out fenced code blocks and inline code so example syntax doesn't count.
    def _blank(m):
        return "\n" * m.group(0).count("\n")

    clean = FENCE_RE.sub(_blank, text)
    clean = INLINE_CODE_RE.sub(lambda m: " " * len(m.group(0)), clean)

    for i, line in enumerate(clean.split("\n"), start=1):
        for m in WIKILINK_RE.finditer(line):
            yield "wikilink", m.group(1), i
        for m in MDLINK_RE.finditer(line):
            raw = m.group(1).split(" ", 1)[0]  # drop "(path \"title\")"
            yield "mdlink", raw, i


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #

SCHEMA = """
CREATE TABLE IF NOT EXISTS doc_link_files (
    src        TEXT PRIMARY KEY,
    mtime      REAL,
    size       INTEGER,
    scanned_at TEXT
);
CREATE TABLE IF NOT EXISTS doc_links (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    src        TEXT NOT NULL,
    dst        TEXT,
    raw        TEXT NOT NULL,
    kind       TEXT NOT NULL,
    status     TEXT NOT NULL,
    candidates INTEGER DEFAULT 0,
    line_no    INTEGER
);
CREATE INDEX IF NOT EXISTS idx_doc_links_src ON doc_links(src);
CREATE INDEX IF NOT EXISTS idx_doc_links_dst ON doc_links(dst);
CREATE INDEX IF NOT EXISTS idx_doc_links_status ON doc_links(status);
"""


def open_db(path: str) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, timeout=15)
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


# --------------------------------------------------------------------------- #
# Main scan
# --------------------------------------------------------------------------- #

def scan(root: str, db_path: str, full: bool = False) -> dict:
    root = os.path.realpath(root)
    conn = open_db(db_path)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    files = list(walk_markdown(root))
    rels = [rel for rel, _ in files]
    exact, suffixes = build_lookup(rels)

    seen_states = {}
    for rel, abs_p in files:
        try:
            st = os.stat(abs_p)
        except OSError:
            continue
        seen_states[rel] = (st.st_mtime, st.st_size)

    # Drop rows for files that no longer exist
    known = {r[0] for r in conn.execute("SELECT src FROM doc_link_files")}
    gone = known - set(rels)
    for rel in gone:
        conn.execute("DELETE FROM doc_links WHERE src = ?", (rel,))
        conn.execute("DELETE FROM doc_link_files WHERE src = ?", (rel,))

    # Which files need scanning.
    #
    # A NEW note can make an OLD note's previously-dangling wikilink resolve,
    # and that old note is byte-identical so mtime/size says "skip" — the
    # edge would stay marked dangling forever. So any added or removed note
    # forces a full re-resolution pass (measured at ~3.5 s over 6.7k notes,
    # paid only on days when the tree actually gains or loses a file).
    cached_files = {r[0] for r in conn.execute("SELECT src FROM doc_link_files")}
    tree_changed = bool(set(rels) ^ cached_files)

    if full or tree_changed:
        todo = rels
    else:
        cached = {
            r[0]: (r[1], r[2])
            for r in conn.execute("SELECT src, mtime, size FROM doc_link_files")
        }
        todo = [
            rel for rel in rels
            if cached.get(rel) != (seen_states[rel][0], seen_states[rel][1])
        ]

    scanned = 0
    for rel in todo:
        abs_p = os.path.join(root, rel)
        try:
            with open(abs_p, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue

        edges = []
        for kind, raw, line_no in extract_links(text):
            if _is_external(raw):
                continue
            target = _strip_link(raw)
            if not target:
                continue
            # Junk target: nothing but punctuation (a table cell written as
            # `[x](—)`). It can never resolve; counting it as a broken link
            # just noise in the lint report.
            if not any(ch.isalnum() for ch in target):
                continue
            dst, status, cand = resolve(
                target, rel, exact, suffixes, root=root, abs_src=abs_p
            )
            edges.append((rel, dst, raw.strip(), kind, status, cand, line_no))

        conn.execute("DELETE FROM doc_links WHERE src = ?", (rel,))
        conn.executemany(
            "INSERT INTO doc_links (src, dst, raw, kind, status, candidates, line_no)"
            " VALUES (?,?,?,?,?,?,?)",
            edges,
        )
        conn.execute(
            "INSERT INTO doc_link_files (src, mtime, size, scanned_at) VALUES (?,?,?,?)"
            " ON CONFLICT(src) DO UPDATE SET mtime=excluded.mtime,"
            " size=excluded.size, scanned_at=excluded.scanned_at",
            (rel, seen_states[rel][0], seen_states[rel][1], now),
        )
        scanned += 1

    conn.commit()

    # Tally
    counts = dict(conn.execute(
        "SELECT status, COUNT(*) FROM doc_links GROUP BY status"
    ).fetchall())
    totals = {k: counts.get(k, 0) for k in ("resolved", "ambiguous", "dangling", "self", "external")}
    totals["edges"] = sum(counts.values())
    totals["dangling_targets"] = conn.execute(
        "SELECT COUNT(DISTINCT raw) FROM doc_links WHERE status='dangling'"
    ).fetchone()[0]
    totals["files"] = len(rels)
    totals["scanned"] = scanned
    totals["removed_files"] = len(gone)

    top_dangling = conn.execute(
        "SELECT raw, COUNT(*) AS n FROM doc_links WHERE status='dangling'"
        " GROUP BY raw ORDER BY n DESC LIMIT 10"
    ).fetchall()
    totals["top_dangling"] = [{"target": r[0], "count": r[1]} for r in top_dangling]

    conn.close()
    return totals


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.environ.get("ATHENAEUM_ROOT", ROOT_DEFAULT))
    ap.add_argument("--db", default=DB_DEFAULT)
    ap.add_argument("--full", action="store_true", help="rescan every file")
    ap.add_argument("--quiet", action="store_true", help="print nothing on a no-op scan")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    res = scan(args.root, args.db, full=args.full)
    res["seconds"] = round(time.time() - t0, 2)

    if args.quiet and res["scanned"] == 0 and res["removed_files"] == 0:
        return 0

    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(
            f"[link-index] files={res['files']} scanned={res['scanned']} "
            f"edges={res['edges']} resolved={res['resolved']} "
            f"ambiguous={res['ambiguous']} dangling={res['dangling']} "
            f"self={res['self']} ({res['seconds']}s)"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
