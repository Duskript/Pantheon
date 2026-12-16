#!/usr/bin/env python3
"""Two-hourly Jev shadow cycle: refresh triage, then print the delta report.

This is the job behind Konan's "update me every two hours for 48h" request. Each run:

  1. refreshes triage judgments for current cron failures and new log error signatures,
     so the report never shows six-hour-old data while claiming to be a 2h update;
  2. prints the delta report (new rows since the previous cycle + cumulative accuracy).

Output is deliberately short — it is delivered verbatim into Discord every two hours by a
no_agent cron job, so anything long enough to be skippable is a bug.

Usage:
    python3 scripts/jev-shadow-cycle.py              # refresh triage + sample turns + report
    python3 scripts/jev-shadow-cycle.py --no-triage  # skip the triage refresh
    python3 scripts/jev-shadow-cycle.py --report-only # no Jev calls at all, just report

Exit codes: 0 normally; 1 when the report script itself fails (cron will alert).
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TRIAGE = HERE / "jev-triage-shadow.py"
SAMPLE = HERE / "jev-turn-sample.py"
REPORT = HERE / "jev-shadow-report.py"


def run(script: Path, *args: str) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True, text=True, timeout=240,
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def main() -> int:
    report_only = "--report-only" in sys.argv
    if not report_only and "--no-triage" not in sys.argv and TRIAGE.exists():
        code, output = run(TRIAGE)
        # Triage output is diagnostics only; surface just its failure, never its body.
        if code != 0:
            print(f"⚠️ triage refresh failed (exit {code}): {output.strip()[:300]}")
        elif "jev calls this run" in output:
            calls = output.split("jev calls this run:")[-1].strip().splitlines()[0]
            print(f"[triage refreshed: {calls} new judgments]")

    if not report_only and "--no-sample" not in sys.argv and SAMPLE.exists():
        code, output = run(SAMPLE)
        if code != 0:
            print(f"⚠️ turn sampling failed (exit {code}): {output.strip()[:300]}")
        elif "turn sampling:" in output:
            print(f"[{output.strip().splitlines()[-1]}]")

    code, output = run(REPORT, "--delta", "--samples", "3")
    print(output.rstrip())
    return 0 if code == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
