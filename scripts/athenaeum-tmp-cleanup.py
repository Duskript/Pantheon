#!/usr/bin/env python3
"""athenaeum-tmp-cleanup.py — keep ~/athenaeum free of scratch litter.

Script-only cron job (no_agent). Watchdog pattern: prints NOTHING when there is
nothing to clean, so a quiet tick is a silent tick.

What it removes (everything under the Athenaeum root):
  1. tmp/**            entries older than 7 days (scratch work)
  2. tmp_*             top-level scratch dirs/files older than 7 days
  3. __pycache__/**    anywhere, any age (regenerable bytecode)
  4. reports/**/.run-* per-run scratch, older than 14 days (date in name, else mtime)

Never touches: .git, ChromaDB stores, INDEX.md, or anything without a matching
rule. Retention windows are constants below.

Usage:
    python3 athenaeum-tmp-cleanup.py [--dry-run] [--root PATH]
"""

from __future__ import annotations

import argparse
import datetime
import os
import re
import shutil
import sys
import time

TMP_DAYS = 7
RUN_DAYS = 14
ROOT_DEFAULT = os.path.expanduser("~/athenaeum")
SKIP_NAMES = {".git", "chromadb", ".chromadb"}
NAME_DATE_RE = re.compile(r"(\d{8})")


def _bytes_of(path: str) -> int:
    if os.path.isfile(path) or os.path.islink(path):
        try:
            return os.path.getsize(path)
        except OSError:
            return 0
    total = 0
    for dirpath, _dirnames, filenames in os.walk(path):
        for f in filenames:
            try:
                total += os.path.getsize(os.path.join(dirpath, f))
            except OSError:
                pass
    return total


def _inside(root: str, path: str) -> bool:
    try:
        return os.path.commonpath([root, os.path.realpath(path)]) == root
    except ValueError:
        return False


def _remove(path: str, dry_run: bool) -> tuple[int, int]:
    """Delete a file or tree. Returns (bytes_freed, files_removed)."""
    size = _bytes_of(path)
    files = 1 if os.path.isfile(path) else sum(len(f) for _, _, f in os.walk(path))
    if not dry_run:
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            try:
                os.remove(path)
            except OSError:
                return (0, 0)
    return (size, files)


def _age_days(path: str) -> float:
    try:
        return (time.time() - os.path.getmtime(path)) / 86400.0
    except OSError:
        return 0.0


def _name_age_days(name: str, path: str) -> float:
    """Age from an embedded YYYYMMDD, falling back to mtime."""
    m = NAME_DATE_RE.search(name)
    if m:
        try:
            d = datetime.datetime.strptime(m.group(1), "%Y%m%d").date()
            return (datetime.date.today() - d).days
        except ValueError:
            pass
    return _age_days(path)


def collect(root: str, tmp_days: int, run_days: int) -> list[tuple[str, int, int]]:
    """Return [(path, bytes, files)] eligible for removal."""
    hits: list[tuple[str, int, int]] = []

    if not os.path.isdir(root):
        return hits

    # 1. tmp/ contents past retention
    tmp_dir = os.path.join(root, "tmp")
    if os.path.isdir(tmp_dir):
        for name in sorted(os.listdir(tmp_dir)):
            p = os.path.join(tmp_dir, name)
            if not _inside(root, p) or name in SKIP_NAMES:
                continue
            if _age_days(p) > tmp_days:
                hits.append((p, _bytes_of(p), 0))

    # 2. loose top-level tmp_* entries
    for name in sorted(os.listdir(root)):
        if not name.startswith("tmp_") or name in SKIP_NAMES:
            continue
        p = os.path.join(root, name)
        if not _inside(root, p):
            continue
        if _age_days(p) > tmp_days:
            hits.append((p, _bytes_of(p), 0))

    # 3 + 4. walk for __pycache__ and reports/**/.run-*
    for dirpath, dirnames, _filenames in os.walk(root):
        if os.path.basename(dirpath) in SKIP_NAMES:
            dirnames[:] = []
            continue
        for name in list(dirnames):
            p = os.path.join(dirpath, name)
            if name == "__pycache__":
                hits.append((p, _bytes_of(p), 0))
                dirnames.remove(name)
                continue
            in_reports = os.path.relpath(dirpath, root).startswith("reports")
            if in_reports and name.startswith(".run-"):
                if _name_age_days(name, p) > run_days:
                    hits.append((p, _bytes_of(p), 0))
                    dirnames.remove(name)

    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--root", default=os.environ.get("ATHENAEUM_ROOT", ROOT_DEFAULT))
    ap.add_argument("--tmp-days", type=int, default=TMP_DAYS)
    ap.add_argument("--run-days", type=int, default=RUN_DAYS)
    args = ap.parse_args()

    root = os.path.realpath(os.path.expanduser(args.root))
    hits = collect(root, args.tmp_days, args.run_days)

    if not hits:
        return 0  # silent: nothing to do

    freed = 0
    files = 0
    for path, _sz, _fl in hits:
        b, n = _remove(path, args.dry_run)
        freed += b
        files += n

    # Remove now-empty dirs left behind in tmp/
    if not args.dry_run:
        tmp_dir = os.path.join(root, "tmp")
        if os.path.isdir(tmp_dir):
            for dirpath, _dn, _fn in os.walk(tmp_dir, topdown=False):
                if dirpath != tmp_dir:
                    try:
                        os.rmdir(dirpath)
                    except OSError:
                        pass

    verb = "would remove" if args.dry_run else "removed"
    rels = [os.path.relpath(p, root) for p, _, _ in hits]
    head = ", ".join(rels[:5]) + (f" (+{len(rels) - 5} more)" if len(rels) > 5 else "")
    print(
        f"[athenaeum-tmp-cleanup] {verb} {len(hits)} item(s), "
        f"{freed / 1e6:.1f} MB: {head}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
