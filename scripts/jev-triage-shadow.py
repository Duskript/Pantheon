#!/usr/bin/env python3
"""Jev shadow triage for cron failures and log error signatures (phase 1).

Measurement only: classifies each failure with Jev 1.14 and appends the verdict to
~/.hermes/logs/jev-gate-shadow.jsonl. Nothing is retried, suppressed or escalated.

Sources:
  1. ~/.hermes/cron/jobs.json  - jobs with a failure streak, non-ok last status,
     or a delivery error
  2. ~/.hermes/logs/errors.log - recent distinct error signatures (tail), capped

Usage:
    python3 scripts/jev-triage-shadow.py            # normal run
    python3 scripts/jev-triage-shadow.py --dry-run   # list what would be triaged

Exit codes: 0 = ran (even with zero candidates), 1 = shadow log unwritable.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ENV_FILE = Path.home() / ".hermes" / ".env"
JOBS_FILE = Path.home() / ".hermes" / "cron" / "jobs.json"
ERRORS_LOG = Path.home() / ".hermes" / "logs" / "errors.log"
MAX_LOG_SIGNATURES = 12
MAX_CRON_JOBS = 8
SEEN_FILE = Path.home() / ".hermes" / "state" / "jev-triage-seen.json"
SEEN_CAP = 500


def load_seen() -> set[str]:
    """Signatures already triaged in an earlier run.

    A recurring failure would otherwise be re-classified every cycle: the same three log
    lines produced three fresh rows per run, so a 2-hourly "what changed" update always
    showed churn that was not real. Dedupe keeps the log to genuinely new failures.
    """
    try:
        data = json.loads(SEEN_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        return set()
    return set(data) if isinstance(data, list) else set()


def save_seen(seen: set[str]) -> None:
    try:
        SEEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        SEEN_FILE.write_text(json.dumps(sorted(seen)[-SEEN_CAP:]))
    except OSError:
        pass


def signature(text: str) -> str:
    norm = re.sub(r"\d", "#", text.strip())[:300]
    return hashlib.sha1(norm.encode("utf-8", "replace")).hexdigest()

def load_env() -> None:
    """Load ~/.hermes/.env without overriding anything already exported."""
    if not ENV_FILE.exists():
        return
    for raw in ENV_FILE.read_text(errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def cron_candidates() -> list[tuple[str, str]]:
    """(ref, failure text) for cron jobs that are currently unhealthy."""
    if not JOBS_FILE.exists():
        return []
    data = json.loads(JOBS_FILE.read_text())
    jobs = data.get("jobs", data if isinstance(data, list) else [])
    out: list[tuple[str, str]] = []
    for job in jobs:
        streak = int(job.get("failure_streak") or 0)
        status = str(job.get("last_status") or "").lower()
        delivery = str(job.get("last_delivery_error") or "")
        if streak <= 0 and status in ("", "ok", "success", "none") and delivery in ("", "None"):
            continue
        detail = job.get("last_error") or job.get("last_result") or delivery or status
        text = (
            f"Cron job '{job.get('name')}' (id {job.get('id')}, schedule "
            f"{job.get('schedule_display')}) last status {status}, failure streak {streak}. "
            f"Error: {str(detail)[:400]}"
        )
        out.append((f"cron:{job.get('id')}", text))
        if len(out) >= MAX_CRON_JOBS:
            break
    return out


def log_candidates() -> list[tuple[str, str]]:
    """(ref, line) for recent distinct error signatures in errors.log."""
    if not ERRORS_LOG.exists():
        return []
    with ERRORS_LOG.open("rb") as fh:
        fh.seek(max(0, ERRORS_LOG.stat().st_size - 400_000))
        blob = fh.read().decode("utf-8", "replace")
    seen: dict[str, str] = {}
    pat = re.compile(r"(ERROR|Traceback|Exception|FAILED|Error:)")
    for line in blob.splitlines():
        line = line.strip()
        if len(line) < 45 or not pat.search(line) or "Tool terminal returned error" in line:
            continue
        sig = re.sub(r"\d", "#", line)[:100]
        seen.setdefault(sig, line[:400])
    picked = list(seen.values())[-MAX_LOG_SIGNATURES:]
    return [(f"log:{i}", text) for i, text in enumerate(picked)]


def main() -> int:
    load_env()
    dry = "--dry-run" in sys.argv

    from lib import jev_shadow  # noqa: PLC0415 - after env load

    if not jev_shadow.enabled() and not dry:
        print("JEV_GATE is off — nothing to do (set JEV_GATE=1 to enable shadow triage).")
        return 0

    candidates = cron_candidates() + log_candidates()
    print(f"candidates: {len(candidates)} "
          f"({len(cron_candidates())} cron, {len(log_candidates())} log signatures)")
    if dry:
        for ref, text in candidates:
            print(f"  [{ref}] {text[:150]}")
        return 0

    seen = load_seen()
    fresh = [(ref, text) for ref, text in candidates if signature(text) not in seen]
    skipped = len(candidates) - len(fresh)
    if skipped:
        print(f"skipping {skipped} already-triaged signature(s)")

    # ## "Triaged" means a verdict was actually returned
    # `seen` is the dedupe set (`~/.hermes/state/jev-triage-seen.json`). It must
    # only record candidates that produced a real verdict.
    #
    # ### Why this matters
    # A `verdict` of `None` from `jev_shadow.shadow_triage` means the Jev call
    # FAILED (e.g. provider HTTP 403 "subscription has ended"), not that the
    # failure was classified. Recording the signature anyway buries that
    # candidate behind the dedupe forever: the shadow then reports
    # "no judgments in last 48h" and can never recover, even after the provider
    # key is fixed — a silent dead-success. So collect signatures in
    # `triaged` and persist only those.
    #
    # ### Rule
    # `seen.add(signature(text))` runs only when `verdict` is truthy.
    buckets: dict[str, int] = {}
    escalated = 0
    triaged: list[str] = []
    for ref, text in fresh:
        verdict = jev_shadow.shadow_triage(text, kind=ref.split(":")[0], ref=ref)
        if not verdict:
            continue
        triaged.append(signature(text))
        bucket = str(verdict.get("bucket"))
        buckets[bucket] = buckets.get(bucket, 0) + 1
        if (verdict.get("needs_human_p") or 0) >= 0.5:
            escalated += 1
        print(f"  {ref:<16} {bucket:<11} transient={verdict.get('transient_p')} "
              f"human={verdict.get('needs_human_p')} sev={verdict.get('severity')}")

    # ## Persist only verdicts that landed
    # `triaged` holds the signatures of candidates that came back with a
    # verdict (`scripts/jev-triage-shadow.py` → `shadow_triage`); a failed
    # Jev call leaves its candidate unseen so the next 6h cycle retries it.
    for sig in triaged:
        seen.add(sig)
    save_seen(seen)

    print(f"\nbuckets: {buckets}")
    print(f"would escalate to a human: {escalated}/{len(candidates)}")
    print(f"jev calls this run: {jev_shadow.pending_calls()}")
    print(f"shadow log: {jev_shadow._log_path()}")  # noqa: SLF001 - status line only
    return 0


if __name__ == "__main__":
    sys.exit(main())
