#!/usr/bin/env python3
"""Compact Jev shadow-triage block for the Dawn Patrol archive report.

Reads ~/.hermes/logs/jev-gate-shadow.jsonl and prints a short markdown block that the
05:00 Dawn Patrol Report embeds verbatim. Deterministic: no LLM, no network, never raises.

Why this exists
---------------
Triage verdicts were only visible by running the full 2h report script, which prints
admission + turn + triage sections and is far too long for a 2000-char archive report.
This reduces the same JSONL to the two things that belong in an ops record: the failure
bucket mix, and which distinct failures a human would actually be paged for.

Scope note: this block goes in the 05:00 *archive/ops* report, never in the 05:55
research digest. The two products are deliberately split (see dawn-patrol-pipeline).

Usage:
    python3 scripts/jev-triage-block.py                # 48h window, text block
    python3 scripts/jev-triage-block.py --window-hours 24
    python3 scripts/jev-triage-block.py --json         # machine-readable

Exit codes: always 0. A missing/empty log is reported as text, not as a failure, so a
cron consumer can embed stdout unconditionally.
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

LOG = Path.home() / ".hermes" / "logs" / "jev-gate-shadow.jsonl"
JOBS_FILE = Path.home() / ".hermes" / "cron" / "jobs.json"
JOB_SCRIPT = "jev-triage-shadow.py"
STALE_AFTER_H = 8
ESCALATE_P = 0.5
TOP_ESCALATIONS = 2


def parse_ts(value: str) -> datetime | None:
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S%z")
    except (TypeError, ValueError):
        return None


def _triage_job_last_ok() -> datetime | None:
    """## When the triage cron job last ran with status ok.

    ## Why
    The triage job dedupes signatures: a healthy run with no new failure writes no
    judgment row. Judging liveness only by the newest judgment would false-alarm
    after every quiet 6h cycle. `~/.hermes/cron/jobs.json` holds `last_run_at` for
    the job that actually reads the shadow log, so use that as the heartbeat.
    """
    try:
        data = json.loads(JOBS_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    jobs = data.get("jobs", data) if isinstance(data, dict) else data
    if isinstance(jobs, dict):
        jobs = list(jobs.values())
    best: datetime | None = None
    for job in jobs or []:
        if not isinstance(job, dict) or job.get("script") != JOB_SCRIPT:
            continue
        if str(job.get("last_status") or "").lower() != "ok":
            continue
        try:
            ts = datetime.fromisoformat(str(job.get("last_run_at")))
        except (TypeError, ValueError):
            continue
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        if best is None or ts > best:
            best = ts
    return best


def collect(window_hours: float, now: datetime | None = None) -> dict:
    """Triage rows inside the window, deduped by failure signature."""
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=window_hours)
    out: dict = {
        "ok": True,
        "judgments": 0,
        "distinct": 0,
        "errors": 0,
        "buckets": {},
        "by_kind": {},
        "mean_transient_p": None,
        "would_escalate": 0,
        "escalations": [],
        "last_ts": None,
        "window_hours": window_hours,
        "stale": False,
    }
    if not LOG.exists():
        out.update(ok=False, reason="shadow log missing")
        return out

    judgments = 0
    errors = 0
    seen: dict[str, dict] = {}
    last: datetime | None = None
    try:
        with LOG.open() as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if row.get("type") != "triage":
                    continue
                ts = parse_ts(row.get("ts", ""))
                if ts is None or ts < cutoff:
                    continue
                if row.get("status") == "error":
                    errors += 1
                    continue
                judgments += 1
                if last is None or ts > last:
                    last = ts
                # Same recurring signature re-triaged every cycle: dedupe so one noisy
                # failure cannot dominate the bucket mix.
                seen.setdefault(str(row.get("text"))[:200], row)
    except OSError as exc:
        out.update(ok=False, reason=f"unreadable log: {exc}")
        return out

    distinct = list(seen.values())
    buckets = collections.Counter(r.get("bucket") or "unknown" for r in distinct)
    kinds = collections.Counter(r.get("kind") or "unknown" for r in distinct)
    # Coerce to float explicitly: the isinstance() guard filters the None/non-numeric rows,
    # but type checkers cannot narrow a generator expression through it.
    transients = [
        float(v) for v in (r.get("transient_p") for r in distinct) if isinstance(v, (int, float))
    ]
    escalated = [
        r for r in distinct
        if isinstance(r.get("needs_human_p"), (int, float)) and r["needs_human_p"] >= ESCALATE_P
    ]
    escalated.sort(key=lambda r: r.get("needs_human_p") or 0, reverse=True)

    job_ok = _triage_job_last_ok()
    activity = last if job_ok is None or (last is not None and last >= job_ok) else job_ok
    out.update(
        judgments=judgments,
        distinct=len(distinct),
        errors=errors,
        buckets=dict(buckets.most_common()),
        by_kind=dict(kinds.most_common()),
        mean_transient_p=round(sum(transients) / len(transients), 2) if transients else None,
        would_escalate=len(escalated),
        escalations=[_signature(r) for r in escalated[:TOP_ESCALATIONS]],
        last_ts=last.isoformat() if last else None,
        job_last_ok=job_ok.isoformat() if job_ok else None,
        stale=(activity is None) or (now - activity) > timedelta(hours=STALE_AFTER_H),
    )
    return out


def _signature(row: dict) -> dict:
    """One-line human handle for a failure a person would be paged for."""
    text = " ".join(str(row.get("text") or "").split())
    return {
        "bucket": row.get("bucket"),
        "p": row.get("needs_human_p"),
        "text": text[:110],
    }


def render(data: dict) -> str:
    if not data.get("ok"):
        return f"- Jev triage: no data ({data.get('reason', 'unavailable')})"
    if not data["distinct"]:
        line = f"- Jev triage: no judgments in last {int(data['window_hours'])}h"
        if data["errors"]:
            line += f" ({data['errors']} call errors)"
        return line

    buckets = ", ".join(f"{k} {v}" for k, v in data["buckets"].items())
    lines = [
        f"- {data['distinct']} distinct failures in {int(data['window_hours'])}h "
        f"({data['judgments']} judgments, {data['errors']} call errors)",
        f"- Buckets: {buckets}",
    ]
    if data["mean_transient_p"] is not None:
        lines.append(
            f"- Mean transient {data['mean_transient_p']} | "
            f"would escalate {data['would_escalate']}/{data['distinct']}"
        )
    for esc in data["escalations"]:
        lines.append(
            f"  - escalate candidate [{esc['bucket']} p={esc['p']}]: {esc['text']}"
        )
    if data["stale"]:
        when = data["last_ts"] or "never"
        lines.append(f"- ⚠️ stale: last judgment {when} — is `Jev Shadow Triage` running?")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Compact Jev triage block for the Dawn Patrol archive report")
    ap.add_argument("--window-hours", type=float, default=48.0)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    data = collect(args.window_hours)
    if args.json:
        print(json.dumps(data, indent=1))
    else:
        print(render(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
