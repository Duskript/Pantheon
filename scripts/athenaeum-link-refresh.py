#!/usr/bin/env python3
"""athenaeum-link-refresh.py — nightly refresh of the Athenaeum link graph and INDEX maps.

Runs three things in sequence:
  1. ~/athenaeum/scripts/link-index.py     rebuild the doc link graph (incremental)
  2. ~/athenaeum/scripts/index-rebuild.py  refresh the generated INDEX.md blocks
  3. ~/pantheon/scripts/athenaeum_docs_index.py  re-index the note corpus into
     ichor.db (athenaeum_docs + athenaeum_docs_fts) so ichor_retrieve's
     `athenaeum` lane sees fresh notes and fresh link degrees

Watchdog pattern (cron no_agent): silent on a normal night. It prints ONLY when
something needs a human eye:

  * either script failed (traceback / non-zero exit)
  * dangling link targets jumped by >= JUMP_ALERT vs the recorded baseline

Baseline state: ~/.hermes/pantheon/athenaeum-links-state.json
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

SCRIPTS = os.path.expanduser("~/athenaeum/scripts")
PANTHEON_SCRIPTS = os.path.expanduser("~/pantheon/scripts")
STATE = os.path.expanduser("~/.hermes/pantheon/athenaeum-links-state.json")
JUMP_ALERT = 10


def run(script: str, *args: str, where: str = SCRIPTS) -> tuple[int, str, str]:
    p = subprocess.run(
        [sys.executable, os.path.join(where, script), *args],
        capture_output=True,
        text=True,
        timeout=600,
    )
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def main() -> int:
    problems: list[str] = []

    rc, out, err = run("link-index.py", "--json")
    if rc != 0:
        print(f"[athenaeum-link-refresh] link-index.py failed (rc={rc}): {err[-400:] or out[-400:]}")
        return 0

    try:
        scan = json.loads(out)
    except Exception as exc:
        print(f"[athenaeum-link-refresh] link-index.py returned unparseable output: {exc}")
        return 0

    rc2, out2, err2 = run("index-rebuild.py", "--quiet")
    if rc2 != 0:
        problems.append(f"index-rebuild.py failed (rc={rc2}): {err2[-300:] or out2[-300:]}")

    # The docs index must run AFTER link-index.py: it copies the link degrees
    # into athenaeum_docs, so a stale link graph would freeze the lane's boost.
    rc5, out5, err5 = run(
        "athenaeum_docs_index.py", "--json", where=PANTHEON_SCRIPTS
    )
    docs_indexed = 0
    if rc5 != 0:
        problems.append(
            f"athenaeum_docs_index.py failed (rc={rc5}): {err5[-300:] or out5[-300:]}"
        )
    else:
        try:
            docs_indexed = int(json.loads(out5).get("indexed") or 0)
        except Exception:
            docs_indexed = 0

    prev = {}
    if os.path.exists(STATE):
        try:
            prev = json.load(open(STATE))
        except Exception:
            prev = {}

    # Edge count vs dangling-target count: the target count is the useful signal
    # (one missing concept article can be referenced 80 times).
    cur_targets = scan.get("dangling_targets")
    prev_targets = prev.get("dangling_targets")
    if prev_targets is not None and cur_targets is not None:
        jump = cur_targets - prev_targets
        if jump >= JUMP_ALERT:
            problems.append(
                f"dangling links up {jump} ({prev_targets} -> {cur_targets}); "
                f"run athenaeum_dangling() to see the new targets"
            )

    now = {
        "docs_indexed": docs_indexed,
        "dangling_targets": cur_targets,
        "dangling_edges": scan.get("dangling"),
        "edges": scan.get("edges"),
        "resolved": scan.get("resolved"),
        "files": scan.get("files"),
    }
    try:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        with open(STATE, "w") as fh:
            json.dump(now, fh, indent=2)
    except Exception as exc:
        problems.append(f"could not write state file: {exc}")

    if problems:
        print("[athenaeum-link-refresh] " + "; ".join(problems))
    return 0


if __name__ == "__main__":
    sys.exit(main())
