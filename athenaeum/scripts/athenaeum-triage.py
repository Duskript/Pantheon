#!/usr/bin/env python3
"""Generate an actionable Athenaeum triage report from latest Hades output."""
from __future__ import annotations

import argparse
import os
from datetime import datetime, timezone
from pathlib import Path
import sys


def _real_home() -> Path:
    """Resolve the operator's real home directory, surviving the cron sandbox.

    Cron dispatches jobs under a god profile with
    ``HOME=~/.hermes/profiles/<god>/home``, so ``Path.home()`` resolves inside
    the profile and every derived path (pantheon-core, athenaeum, state file)
    is wrong. Strip the ``/profiles/<god>`` segment from ``HERMES_HOME`` first.
    """
    for raw in (os.environ.get("HERMES_HOME", ""), os.environ.get("HOME", "")):
        if not raw:
            continue
        s = raw.rstrip("/")
        marker = "/profiles/"
        if marker in s:
            s = s.split(marker, 1)[0]           # <home>/.hermes
            if s.endswith("/.hermes"):
                s = s[: -len("/.hermes")]       # <home>
            return Path(s)
    return Path.home()


REAL_HOME = _real_home()

PANTHEON_CORE = Path(
    os.environ.get("PANTHEON_CORE_DIR", str(REAL_HOME / "pantheon" / "pantheon-core"))
)
if str(PANTHEON_CORE) not in sys.path:
    sys.path.insert(0, str(PANTHEON_CORE))

from gods.athenaeum_triage import (  # noqa: E402
    load_known_failed_sessions,
    render_markdown,
    render_summary,
    save_known_failed_sessions,
    triage_report,
)

ATH = Path(os.environ.get("ATHENAEUM_DIR", str(REAL_HOME / "athenaeum")))
REPORTS_DIR = ATH / "Codex-Pantheon" / "reports"
STATE_PATH = REAL_HOME / ".hermes" / "pantheon" / "athenaeum-triage-state.json"
LATEST_PATH = REPORTS_DIR / "athenaeum-triage-latest.md"


def latest_hades_report() -> Path | None:
    reports = sorted(REPORTS_DIR.glob("hades-*.md"), reverse=True)
    return reports[0] if reports else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, help="Specific Hades report markdown file")
    parser.add_argument("--state", type=Path, default=STATE_PATH, help="Known failure state JSON")
    parser.add_argument("--out", type=Path, default=LATEST_PATH, help="Markdown output path")
    parser.add_argument("--stdout-only", action="store_true", help="Print summary without writing report or updating state")
    parser.add_argument("--no-state-update", action="store_true", help="Write report but do not add current failures to known state")
    args = parser.parse_args()

    report_path = args.report or latest_hades_report()
    if not report_path or not report_path.exists():
        print("Athenaeum triage: no Hades report found.")
        return 2

    markdown = report_path.read_text(encoding="utf-8")
    known = load_known_failed_sessions(args.state)
    report = triage_report(markdown, previous_failed_sessions=known)
    summary = render_summary(report)

    if not args.stdout_only:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(render_markdown(report, generated_at=datetime.now(timezone.utc)), encoding="utf-8")
        if not args.no_state_update:
            save_known_failed_sessions(args.state, [*known, *report.parsed.failed_compile_sessions])

    print(summary)
    if not args.stdout_only:
        print(f"Report: {args.out}")
    return 1 if any(issue.severity == "error" and issue.notify for issue in report.issues) else 0


if __name__ == "__main__":
    raise SystemExit(main())
