#!/usr/bin/env python3
"""consolidate.py — backwards-compat shim for the Hades Nightly cron.

The Hades Nightly cron (thoth-profile job `f71e6dac1ddc`, script
`hades-nightly-consolidation.py`) hardcodes a call to
`python3 consolidate.py`. The original consolidate.py was removed in an
earlier cleanup; this file is a replacement that delegates to the modern
`scripts/hades` shim so the nightly run doesn't fail at step 1.

Brittleness fix #1 (2026-06-03): the cron prompt referenced a
non-existent file (`consolidate.py` was deleted, the live entry point is
`scripts/hades` via the package refactor). This shim gives the cron
something to call without forcing a cron-prompt rewrite.

P4a cleanup (2026-11-23): the chromadb re-exec self-heal was removed.
It was inert and misleading:
  - Embeddings were retired in P4a. `hades.embed` is now a no-op stub
    (`embed_missing_files()` ignores its args and returns zeros) and
    retrieval is FTS5-based, so nothing ever imports chromadb.
  - The self-heal pointed at `/home/konan/.hermes/hermes-agent/venv/bin/python3`,
    which no longer exists, so it could never have re-execed anywhere.
  - Proof it was dead weight: the nightly ran clean (0 errors, 315
    distilled files) under a plain Python 3.14 interpreter with no
    chromadb installed.
It also set `HADES_EMBED_MAX_FILES`, which only the no-op stub would read.

If you're editing the cron, you can replace the `python3 consolidate.py`
line with `python3 scripts/hades` and delete this file. Until then, this
shim keeps the existing cron working.

For modern callers, prefer the explicit flags:
    python3 scripts/hades --health
    python3 scripts/hades --distill
    python3 scripts/hades --archive
    python3 scripts/hades                  # full sweep
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

# Resolve scripts/hades relative to this file
HERE = Path(__file__).resolve().parent
SHIM = HERE / "scripts" / "hades"


def main() -> int:
    if not SHIM.exists():
        print(f"ERROR: {SHIM} not found — was the package refactored?", file=sys.stderr)
        return 1

    # Default behavior: full sweep, run under the interpreter that invoked
    # us. If the cron ever needs granular control, pass flags through.
    cmd = [sys.executable, str(SHIM)]
    cmd.extend(sys.argv[1:])

    # Default a 60-minute hard timeout (was 25 min). Distillation is the
    # phase that actually consumes the budget — it is pattern-based rather
    # than LLM-based but re-walks and rewrites every substantive session
    # file on each run. The per-phase budget is timeout // 3, so 3600s
    # gives each phase 20 min of headroom. Callers can override with
    # --timeout.
    if "--timeout" not in sys.argv:
        cmd.extend(["--timeout", "3600"])

    # Delegation log goes to stderr so --json consumers can pipe stdout
    print(f"[consolidate.py] Delegating to: {' '.join(cmd)}", file=sys.stderr)
    result = subprocess.run(cmd)
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
