#!/usr/bin/env python3
"""
Pantheon Morning Briefing — portable data collector (v2.0.0).

Collects system state for the Hermes cron agent to compose into a
daily briefing. The synthesis layer (Thoth at 05:00) produces a
structured intelligence file at
``~/athenaeum/reports/dawn-patrol/YYYY-MM-DD.md``; this script gathers
the additional context the Hermes delivery summary needs:

  - Hades nightly consolidation summary
  - Dawn Patrol Thoth synthesis (the canonical brief)
  - Athenaeum triage results
  - Project ideas snapshot
  - Overnight inbox from other gods
  - Hermes Dojo (overnight self-improvement) report
  - Ichor Forge (nightly harness analysis) report
  - Prospect / TheoForge distribution reminders
  - GitHub stars across Pantheon repos
  - Hermes Agent subreddit top threads
  - Hermes version
  - Git status for pantheon + athenaeum

The Hermes cron agent (06:00) uses the sections here as context, then
produces a punchy, fast-talking delivery summary. Thoth does the heavy
synthesis; this script is the delivery-side fuel.

The assembled payload is also mirrored to the briefing-gate source snapshot
(~/.hermes/briefing-gate/source/<job_id>.txt) so the outbound validator can
ground money amounts in the composed brief against the data it was written
from. That mirror is best effort: it never blocks or fails the collector.

Environment variables (all optional):
  PANTHEON_DIR             — root of Pantheon checkout     (default: $HOME/pantheon)
  ATHENAEUM_DIR            — root of Athenaeum             (default: $HOME/athenaeum)
  HERMES_HOME              — Hermes config root             (default: $HOME/.hermes)
  PROJECT_IDEAS_FILE       — path to project-ideas.md       (default: PANTHEON_DIR/project-ideas.md)
  HERMES_BRIEFING_GATE_DIR — briefing-gate state root       (default: $HOME/.hermes/briefing-gate)
  HERMES_BRIEFING_GATE_JOB_ID — job id used in the snapshot filename (default: 0cc80904c7ae)
  TZ / system zone         — local time comes from OS timezone (expected: America/Boise)

See examples/morning-briefing/ for setup docs.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# Shared Gmail quota gate (gmail_gate.py, same directory): routes every
# Composio Gmail call through the fleet-wide throttle/cooldown so a Google 429
# quota window becomes a logged skip instead of piling on more calls.
# Since 2026-12-24 morning-briefing passes ``wait_for_cooldown`` so a short
# cooldown is slept out instead of turning Gmail/Tasks/Calendar into blind spots.
import gmail_gate
from datetime import datetime, timezone, timedelta, date
from pathlib import Path

# ── Config ───────────────────────────────────────────────────────────
# NOTE: absolute-path defaults — cron sandbox sets $HOME to profiles/thoth/home,
# which breaks expanduser("~"). Real dirs on this host:
PANTHEON_DIR = os.environ.get("PANTHEON_DIR", "/home/konan/pantheon")
ATHENAEUM_DIR = os.environ.get("ATHENAEUM_DIR", "/home/konan/athenaeum")
HERMES_HOME = os.environ.get("HERMES_HOME", "/home/konan/.hermes")

def _shared_hermes_home() -> str:
    """Root Hermes home holding the SHARED Ichor event + entity graph DBs.

    Cron runs this script as a god profile, so $HOME / $HERMES_HOME resolve to
    ``~/.hermes/profiles/<god>``. The shared stores live one level above that,
    so strip the ``/profiles/<god>`` segment rather than trusting
    ``expanduser("~")`` (which the cron sandbox rewrites under the profile).
    """
    override = os.environ.get("PANTHEON_HERMES_HOME")
    if override:
        return override
    home = os.environ.get("HERMES_HOME") or os.path.expanduser("~/.hermes")
    marker = os.sep + "profiles" + os.sep
    return home.split(marker, 1)[0] if marker in home else home


SHARED_HERMES_HOME = _shared_hermes_home()
# PRAGMA quick_check is a full scan. Above this size it costs >100s and
# hangs the briefing cron, so large DBs report "skipped" rather than checking.
INTEGRITY_CHECK_MAX_MB = int(os.environ.get("BRIEFING_INTEGRITY_MAX_MB", "512"))
PROJECT_IDEAS = os.environ.get(
    "PROJECT_IDEAS_FILE",
    os.path.join(PANTHEON_DIR, "project-ideas.md"),
)

# Optional: token for GitHub API (raises rate limit from 60/hr to 5000/hr)
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")


# ── Helpers ──────────────────────────────────────────────────────────


def _sh(cmd: str, timeout: int = 15) -> str:
    """Run a shell command and return stdout, or an error marker."""
    try:
        r = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, timeout=timeout
        )
        out = r.stdout.strip()
        if out:
            return out
        if r.returncode:
            return f"[exit {r.returncode}]"
        return ""
    except FileNotFoundError:
        return "[command not found]"
    except subprocess.TimeoutExpired:
        return "[timed out]"


def _read(path: str | os.PathLike) -> str:
    """Read a file if it exists, else return empty string."""
    try:
        with open(path) as f:
            return f.read().strip()
    except (FileNotFoundError, PermissionError, IsADirectoryError, OSError):
        return ""


def _read_latest(pattern: str, base: str | os.PathLike) -> str:
    """Read the most recent file matching a glob pattern, or empty string."""
    try:
        files = sorted(Path(base).glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
        if not files:
            return ""
        return files[0].read_text().strip()
    except Exception:
        return ""


def _http_get(url: str, timeout: int = 15) -> str | None:
    """Fetch a URL with optional GitHub auth, return text or None."""
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Pantheon-Morning-Briefing/2.0",
                **({"Authorization": f"token {GITHUB_TOKEN}"} if GITHUB_TOKEN else {}),
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as e:
        return None


def _http_get_status(url: str, timeout: int = 12) -> tuple[int, str | None]:
    """Fetch a URL and return (status_code, text|None).

    status 0 means a real transport failure (DNS/connect/timeout). An HTTP
    error status is returned as-is so callers can distinguish "repo 404 /
    renamed" from "network is down" instead of collapsing both to
    "unreachable".
    """
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Pantheon-Morning-Briefing/2.0",
                **({"Authorization": f"token {GITHUB_TOKEN}"} if GITHUB_TOKEN else {}),
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, None
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0, None


# ── Collectors ───────────────────────────────────────────────────────


def collect_timestamp() -> str:
    now_utc = datetime.now(timezone.utc)
    local = datetime.now().astimezone()
    tz_name = local.tzname() or "local"
    return (
        f"UTC:   {now_utc.strftime('%Y-%m-%d %H:%M:%S %Z')}\n"
        f"Local: {local.strftime('%Y-%m-%d %H:%M:%S %Z%z')} ({tz_name})\n"
        f"Unix:  {int(now_utc.timestamp())}"
    )


def collect_hades() -> str:
    """Read the most recent Hades report and surface the current state."""
    report_dir = Path(ATHENAEUM_DIR) / "Codex-Pantheon" / "reports"
    files = sorted(
        report_dir.glob("hades-*.md"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not files:
        return "[No Hades report found — nightly consolidation may not have run]"
    latest = files[0]
    content = latest.read_text().strip()
    if not content:
        return f"[Hades report {latest.name} is empty]"
    mtime = datetime.fromtimestamp(
        latest.stat().st_mtime, tz=timezone.utc
    ).strftime("%Y-%m-%d %H:%M UTC")
    lines = content.splitlines()
    excerpt: list[str] = []
    codex_rows = 0
    bullets = 0
    for line in lines[:250]:
        if line.startswith("| ") and "Codex" in line:
            # The per-codex file-count table runs 38+ rows and says nothing the
            # brief needs; keep a sample plus the header.
            codex_rows += 1
            if codex_rows > 5:
                continue
        if line.startswith("- ") and (
            ".md (last modified" in line or ".md — " in line
        ):
            # Stale-file inventories ("name.md (last modified: ...)", "... and
            # 3637 more") describe the backlog, not today's state. Drop them.
            continue
        if line.startswith("- "):
            bullets += 1
            if bullets > 8:
                continue
        if line.startswith(("# ", "## ", "| ", "- ", "✅", "❌", "⚠️", "🔴", "🟡")):
            excerpt.append(line)
    if codex_rows > 5:
        excerpt.insert(0, f"[Codex table truncated — {codex_rows} rows total]")
    if not excerpt:
        excerpt = lines[:25]
    preview = "\n".join(excerpt[:22])
    return f"[Most recent Hades report: {latest.name} · modified {mtime}]\n{preview}"


def collect_triage() -> str:
    """Run athenaeum-triage.py if present."""
    script = os.path.join(ATHENAEUM_DIR, "scripts", "athenaeum-triage.py")
    if not os.path.exists(script):
        # Try the pantheon location
        script = os.path.join(PANTHEON_DIR, "pantheon-core", "athenaeum-triage.py")
    if not os.path.exists(script):
        return "[athenaeum-triage.py not found — skipping]"
    out = _sh(f"python3 {script}", timeout=60)
    return out if out else "[athenaeum-triage: no output]"


def collect_memory_pipeline_health() -> str:
    """Live Ichor + graph DB health.

    This section exists to prevent the briefing agent from inferring DB health
    from stale placeholder files or old Dawn Patrol prose. The canonical Ichor
    DB is ``~/.hermes/ichor.db``. The canonical graph DB is
    ``~/.hermes/pantheon/graph.db``.
    """
    try:
        import sqlite3

        checks = [
            ("Ichor events DB", Path(SHARED_HERMES_HOME) / "ichor.db"),
            ("Entity graph DB", Path(SHARED_HERMES_HOME) / "pantheon" / "graph.db"),
        ]
        lines: list[str] = []
        for label, db_path in checks:
            if not db_path.exists():
                lines.append(f"- ❌ {label}: missing at `{db_path}`")
                continue
            size_mb = db_path.stat().st_size / (1024 * 1024)
            with sqlite3.connect(str(db_path)) as conn:
                if size_mb <= INTEGRITY_CHECK_MAX_MB:
                    integrity = conn.execute("PRAGMA quick_check").fetchone()[0]
                else:
                    integrity = f"skipped (db >{INTEGRITY_CHECK_MAX_MB}MB)"
                table_rows = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                ).fetchall()
                tables = [row[0] for row in table_rows]

                counts: list[str] = []
                for table in (
                    "ichor_events",
                    "cold_events",
                    "entities",
                    "warm_entities",
                    "relationships",
                    "nodes",
                    "edges",
                ):
                    if table not in tables:
                        continue
                    count = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                    counts.append(f"{table}={count:,}")

                recency = ""
                for table in ("ichor_events", "cold_events"):
                    if table in tables:
                        latest = conn.execute(
                            f'SELECT COALESCE(MAX(created_at), "") FROM "{table}"'
                        ).fetchone()[0]
                        if latest:
                            recency = f"; latest {table}={latest}"
                            break

            integrity_ok = integrity == "ok" or integrity.startswith("skipped")
            status = "✅" if integrity_ok and tables else "⚠️"
            detail = ", ".join(counts) if counts else f"{len(tables)} tables"
            lines.append(
                f"- {status} {label}: `{db_path}` — {size_mb:.1f}MB, "
                f"integrity={integrity}, {detail}{recency}"
            )

        return "\n".join(lines)
    except Exception as e:
        return f"[Memory pipeline health error: {type(e).__name__}: {e}]"


def collect_overnight_inbox() -> str:
    """Read overnight inbox messages for the user (from all gods).

    Queries the Ichor events DB directly via sqlite (cron runs hermes-venv,
    not pantheon venv, so we can't import from pantheon-core). Filters to
    the 14h lookback window and the event types that actually represent
    messages worth surfacing in a brief — blockers, commitments, decisions,
    digest entries. Other event types (fact, preference, insight, follow_up)
    would drown the inbox in noise.

    Schema note: the Ichor events table is ``ichor_events`` with columns
    ``event_type`` (not ``category``) and ``subject`` (not ``title``).
    ``created_at`` is a TEXT ISO8601 timestamp, not a unix integer — so
    we filter on a string comparison, not on a numeric cutoff.
    """
    try:
        import sqlite3

        events_db = Path(SHARED_HERMES_HOME) / "ichor.db"
        if not events_db.exists():
            events_db = Path(ATHENAEUM_DIR) / "ichor.db"
        if not events_db.exists():
            return "[Ichor events DB not found — skipping overnight inbox]"
        # BOTH sides normalised: `created_at` holds four shapes (space,
        # ISO-Z, aware ISO, naive ISO) and a raw comparison against a
        # differently-shaped literal is only correct to the DAY -- at offset
        # 10 ' ' (0x20) < 'T' (0x54). This lookback used a naive-'T' cutoff,
        # so space-shaped rows written after the boundary on the boundary
        # day were silently dropped from the overnight inbox.
        with sqlite3.connect(str(events_db)) as conn:
            rows = conn.execute(
                """
                SELECT god_name, event_type, subject, created_at
                FROM ichor_events
                WHERE datetime(created_at) >= datetime('now', '-14 hour')
                  AND event_type IN (
                      'blocker', 'commitment', 'decision',
                      'digest_entry'
                  )
                  -- 'default' is the operator session's own extract stream, not a
                  -- god reporting in. It produced 25 mid-sentence fragments of
                  -- the live conversation on the first v3 run, which read as
                  -- blockers and would have poisoned the brief.
                  AND god_name NOT IN ('default', 'hermes')
                ORDER BY created_at DESC
                LIMIT 60
                """
            ).fetchall()
        if not rows:
            return "[No overnight inbox messages — quiet night]"
        seen: set[str] = set()
        lines = []
        for god, etype, subject, ts in rows:
            text = re.sub(r"\s+", " ", str(subject or "")).strip()
            # Extracted events are often code fragments ("\\"unknown\\"\\n
            # details[\\"git_branch\\"] = ..."). Require prose: enough words, no
            # escaped JSON, no assignment statements, mostly letters.
            words = text.split()
            letters = sum(ch.isalpha() or ch.isspace() for ch in text)
            if (
                len(text) < 60
                or len(words) < 8
                or text[:1].islower()
                or "\\" in text
                or "=" in text
                or "`" in text
                or letters < len(text) * 0.72
            ):
                continue
            key = text.lower()[:60]
            if key in seen:
                continue
            seen.add(key)
            t = ts[:16].replace("T", " ") + " UTC"
            lines.append(f"- [{t}] **{god}** ({etype}): {text[:160]}")
            if len(lines) >= 12:
                break
        return "\n".join(lines) or "[No substantive overnight messages — quiet night]"
    except Exception as e:
        return f"[Overnight inbox error: {type(e).__name__}: {e}]"


def collect_hermes_dojo() -> str:
    """Pull the latest Hermes Dojo overnight improvement report.

    Tries multiple known report locations in priority order. The Dojo
    cron writes its output to ``$HERMES_HOME/cron/output/<job_id>/`` —
    we use the most recent ``*.md`` there. Falls back to a ``dojo/reports/``
    subdir under HERMES_HOME if the cron output dir doesn't exist.
    """
    candidates = [
        Path(HERMES_HOME) / "cron" / "output" / "094c10e20512",  # Hermes Dojo cron
        Path(HERMES_HOME) / "dojo" / "reports",
        Path(HERMES_HOME) / "logs" / "dojo",
    ]
    for out_dir in candidates:
        if out_dir.exists():
            latest = _read_latest("*.md", out_dir)
            if latest:
                # A cron output file starts with the injected skill prompt, so
                # grepping headings across the whole file returned "## Prompt" /
                # "## Canonical paths" instead of any result. Only the text after
                # the LAST "## Response" marker is the run's actual answer.
                body = latest
                if "## Response" in latest:
                    body = latest.rsplit("## Response", 1)[1]
                lines = [l for l in body.splitlines() if l.strip()]
                key = [l for l in lines if any(
                    t in l for t in (
                        "✅", "❌", "⚠️", "Skills", "Issues", "Patches",
                        "Result", "Score", "block", "tool success",
                    )
                )]
                preview = "\n".join(key[:25]) if key else "\n".join(lines[:25])
                return preview[:1800] or "[Hermes Dojo report is empty]"
    return "[No Hermes Dojo report found — first run may not have happened yet]"


def collect_ichor_forge() -> str:
    """Pull the latest Ichor Forge nightly harness analysis.

    Prefer the current script-only Forge cron output. Older archive paths are
    retained only as fallback and are explicitly labeled when stale, so the
    morning briefing never presents June/July Forge ghosts as today's state.
    """
    candidates = [
        Path(HERMES_HOME) / "cron" / "output" / "1cef23871068",  # current Forge cron
        Path(PANTHEON_DIR) / "logs" / "ichor-forge",
        Path(HERMES_HOME) / "ichor-forge",
        Path(HERMES_HOME) / "cron" / "output" / "9a8a0bae3225",  # legacy paused Forge cron
        Path(ATHENAEUM_DIR) / "Codex-God-thoth" / "reports" / "ichor-forge",
        Path(ATHENAEUM_DIR) / "reports" / "ichor-forge-nightly",
    ]
    report_files = []
    for out_dir in candidates:
        if out_dir.exists():
            report_files.extend(p for p in out_dir.glob("*.md") if p.is_file())
    if not report_files:
        return "[No Ichor Forge report found — last run may have skipped or not started yet]"

    latest_path = max(report_files, key=lambda p: p.stat().st_mtime)
    latest = latest_path.read_text().strip()
    if not latest:
        return f"[Ichor Forge report {latest_path.name} is empty]"

    mtime = datetime.fromtimestamp(latest_path.stat().st_mtime, tz=timezone.utc)
    age = datetime.now(timezone.utc) - mtime
    if age > timedelta(hours=36):
        prefix = (
            f"⚠️ Stale Ichor Forge report: {latest_path.name} "
            f"modified {mtime.strftime('%Y-%m-%d %H:%M UTC')} "
            f"({age.days}d old). Treat as historical unless the next Forge cycle refreshes it.\n"
        )
    else:
        prefix = (
            f"[Ichor Forge report: {latest_path.name} · "
            f"modified {mtime.strftime('%Y-%m-%d %H:%M UTC')}]\n"
        )

    lines = latest.splitlines()
    key = [l for l in lines if any(
        t in l for t in (
            "Analyzed:", "Timespan:", "Interventions:", "Overall block rate:",
            "Models:", "Gates active:", "Per-Gate Metrics", "Detected Patterns",
            "Suggested Adjustments", "## ", "✅", "❌", "⚠️", "🚨",
            "Block rate", "Intervention", "Gate", "Forge",
        )
    )]
    return prefix + ("\n".join(key[:40]) if key else latest[:1500])


def collect_update_check() -> str:
    """Hermes version + any available update."""
    ver = _sh("hermes --version 2>/dev/null || echo unknown")
    update = _sh("hermes update check 2>/dev/null || true")
    if update and "[exit" not in update and update:
        return f"Hermes version: {ver}\n{update[:500]}"
    return f"Hermes version: {ver}"


def collect_git_status() -> str:
    """Git status for the two main repos."""
    results = []
    for repo in [PANTHEON_DIR, ATHENAEUM_DIR]:
        git_dir = os.path.join(repo, ".git")
        if os.path.isdir(git_dir):
            status = _sh(f"cd {repo} && git status --short 2>/dev/null")
            branch = _sh(f"cd {repo} && git branch --show-current 2>/dev/null")
            ahead = _sh(f"cd {repo} && git rev-list --count --left-only '@{{u}}'..HEAD 2>/dev/null")
            behind = _sh(f"cd {repo} && git rev-list --count --right-only '@{{u}}'..HEAD 2>/dev/null")
            label = os.path.basename(repo) or repo
            # rev-list fails (exit 128) when the branch has no upstream set;
            # report it cleanly instead of leaking "[exit 128]" into the brief.
            if ahead.startswith("[exit") or behind.startswith("[exit"):
                sync = "no upstream"
            else:
                sync = f"+{ahead or 0} ahead / -{behind or 0} behind"
            if status:
                results.append(f"**[{label}]** ({branch or '?'}, {sync}):\n```\n{status[:1000]}\n```")
            else:
                results.append(f"**[{label}]** ({branch or '?'}) ✓ clean ({sync})")
        else:
            results.append(f"[{repo}]: not a git repo")
    return "\n\n".join(results) or "[No git repos found]"


# ── Loose threads / day plan (Konan's phone replies) ────────────────


def _loose_threads_path() -> Path:
    return Path("~/.hermes/state/loose-threads.json").expanduser()


def collect_day_plan() -> str:
    """What Konan said he is doing today (from phone replies to the briefing)."""
    try:
        data = json.loads(_loose_threads_path().read_text(encoding="utf-8"))
    except Exception:
        return "(no plan recorded — Konan has not replied to a briefing yet)"
    plans = data.get("plans") or {}
    today = date.today().isoformat()
    yday = (date.today() - timedelta(days=1)).isoformat()
    out: list[str] = []
    if plans.get(today):
        out += ["## Today's plan (from Konan's phone reply)", str(plans[today]).strip(), ""]
    if plans.get(yday) and yday != today:
        out += ["## Yesterday's plan", str(plans[yday]).strip(), ""]
    return "\n".join(out).strip() or "(no plan recorded yet)"


def collect_loose_threads() -> str:
    """Open threads Konan asked to be reminded about: overdue first, then stalest.

    The first few items are marked `last_surfaced` = today so the ledger knows
    they were shown in this briefing.
    """
    try:
        path = _loose_threads_path()
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return "(no loose threads recorded yet)"
    threads = data.get("threads") or []
    today = date.today().isoformat()
    overdue, due_today, rest = [], [], []
    for t in threads:
        if t.get("status") != "open":
            continue
        due = t.get("due") or ""
        if due and due < today:
            overdue.append(t)
        elif due and due == today:
            due_today.append(t)
        else:
            rest.append(t)
    rest.sort(key=lambda t: t.get("last_surfaced") or t.get("created") or "")
    rows = overdue + due_today + rest
    if not rows:
        return "(no open loose threads)"
    shown = rows[:8]
    out = ["## Open loose threads (overdue first, then stalest)"]
    for t in shown:
        created = t.get("created") or ""
        try:
            age = (date.today() - date.fromisoformat(created)).days
        except Exception:
            age = 0
        last = t.get("last_surfaced") or "never"
        due = t.get("due") or ""
        star = "* " if due and due <= today else ""
        due_txt = f", due {due}" if due else ""
        out.append(f"- [{t.get('id')}] {star}{t.get('text')} (open {age}d, last surfaced {last}{due_txt})")
        t["last_surfaced"] = today
    try:
        tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        pass
    return "\n".join(out)


# ── Main ─────────────────────────────────────────────────────────────

# Collector registry — order = output order. Hermes prompt lists these
# in the same order, so the LLM can locate sections predictably.
COLLECTORS: list[tuple[str, str]] = [
    ("TIMESTAMP", "collect_timestamp"),
    ("HADES_REPORT", "collect_hades"),
    ("DAWN_PATROL", "collect_dawn_patrol"),
    ("MEMORY_PIPELINE_HEALTH", "collect_memory_pipeline_health"),
    ("ATHENAEUM_TRIAGE", "collect_triage"),
    ("OVERNIGHT_INBOX", "collect_overnight_inbox"),
    ("HERMES_DOJO_REPORT", "collect_hermes_dojo"),
    ("ICHOR_FORGE_REPORT", "collect_ichor_forge"),
    ("PROSPECT_REMINDER", "collect_prospect_reminder"),
    ("GITHUB_STARS", "collect_github_stars"),
    ("HERMES_AGENT_SUBREDDIT", "collect_hermes_subreddit"),
    ("PROJECT_IDEAS", "collect_project_ideas"),
    ("HERMES_UPDATE", "collect_update_check"),
    ("GIT_STATUS", "collect_git_status"),
]


# ── TheoForge operating picture (Twenty CRM + Google) ────────────────
# Not `_sh`-based: these calls must distinguish "empty" from "failed", and the
# Composio CLI spills large payloads to disk instead of stdout.

COMPOSIO_BIN = os.environ.get("COMPOSIO_BIN", "/home/konan/.local/bin/composio")
# Pinned deliberately: other Gmail connections on this host belong to the legacy
# the.hermes.cruz address, so an unpinned call reads whichever account sorts
# first and the brief reports the wrong mailbox with total confidence.
KONAN_GMAIL_ACCOUNT = os.environ.get("BRIEFING_GMAIL_ACCOUNT", "ca_HpNmlLhekp9e")
# Business mailbox: reception for konan@theoforgesolutions.com (Composio alias
# `hermes-cruz`, the.hermes.cruz@gmail.com). Client replies land here, not in
# konan.rudolph — a brief that reads only the personal box reports "no client
# mail" while a client reply sits unread in this one.
BUSINESS_GMAIL_ACCOUNT = os.environ.get("BRIEFING_BUSINESS_GMAIL_ACCOUNT", "hermes-cruz")
MY_TASKS_LIST_TITLE = os.environ.get("BRIEFING_TASK_LIST", "My Tasks")
LOCAL_TZ = os.environ.get("BRIEFING_TZ", "America/Boise")

# Filled by collect_clients(), read by collect_inbox_mail() so client mail can be
# separated from the rest of the inbox without a second CRM round-trip.
_CLIENT_MATCH: dict[str, set[str]] = {"emails": set(), "domains": set()}


def _env(key: str, default: str = "") -> str:
    """Read an env var, falling back to the shared ``~/.hermes/.env``."""
    val = os.environ.get(key)
    if val:
        return val
    for path in (
        os.path.join(SHARED_HERMES_HOME, ".env"),
        os.path.join(HERMES_HOME, ".env"),
    ):
        try:
            with open(path) as fh:
                for line in fh:
                    line = line.strip()
                    if line.startswith(key + "="):
                        return line.split("=", 1)[1].strip().strip('"').strip("'")
        except OSError:
            continue
    return default


# How long the brief will wait out a shared Gmail quota cooldown (the gate
# default is to skip so watchers don't page). The brief fires at 06:05 while
# gmail_hub's 06:01 poll often trips Google's per-minute quota and sets a
# 5-minute cooldown; skipping made every Google-backed section read
# "unavailable" one minute before the cooldown cleared.
BRIEFING_GATE_WAIT = float(os.environ.get("BRIEFING_GATE_WAIT", "300"))
_LAST_GATE_SKIP = {"at": 0.0, "msg": ""}


def _unavailable_why() -> str:
    """Cause line for an unavailable section: quota skip vs real failure."""
    if _LAST_GATE_SKIP["msg"] and (time.time() - _LAST_GATE_SKIP["at"]) < 15:
        return "Gmail quota cooldown, call skipped"
    return "check the Composio connection"


def _composio(
    slug: str,
    payload: dict,
    account: str | None = None,
    timeout: int = 150,
    wait_for_cooldown: float | None = None,
) -> dict | None:
    """Call a Composio tool and return its ``data`` dict, or None on failure.

    Two CLI behaviours, both verified live, that silently corrupt a briefing:

      * large results are NOT returned inline — the CLI writes them to disk and
        prints ``{"storedInFile": true, "outputFilePath": ...}``. Parsing only
        stdout reports "no mail / no events" for a mailbox that is full.
      * ``--account`` is required when several accounts are connected to the
        same toolkit, or the wrong mailbox/calendar is read.

    A quota cooldown inside ``wait_for_cooldown`` is slept out by the gate; a
    longer one records the skip in ``_LAST_GATE_SKIP`` so the section can say
    it was rate-limited rather than blaming a dead Composio connection.
    """
    cmd = [COMPOSIO_BIN, "execute", slug]
    if account:
        cmd += ["--account", account]
    cmd += ["-d", json.dumps(payload)]
    if wait_for_cooldown is None:
        wait_for_cooldown = BRIEFING_GATE_WAIT
    def _invoke():
        try:
            return gmail_gate.run(cmd, timeout=timeout, wait_for_cooldown=wait_for_cooldown)
        except gmail_gate.GmailRateLimited as exc:
            gmail_gate.skip_note("morning-briefing", exc)
            _LAST_GATE_SKIP["at"] = time.time()
            _LAST_GATE_SKIP["msg"] = str(exc)[:160]
            return None
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return None

    out = None
    for attempt in range(2):
        r = _invoke()
        if r is None:
            return None
        raw = (r.stdout or "").strip()
        if not raw:
            return None
        try:
            out = json.loads(raw)
        except json.JSONDecodeError:
            return None
        if out.get("successful", True):
            break
        blob = (raw + "\n" + (r.stderr or "")).lower()
        if attempt == 0 and "restricted scope" in blob:
            # Composio's intermittent 403 "restricted scope" (token-refresh
            # race) clears on a retry; same 15s debounce as gmail_hub_poll.py.
            gmail_gate._log("morning-briefing: restricted-scope 403, retrying once in 15s")
            time.sleep(15)
            continue
        return None
    if out.get("storedInFile"):
        try:
            with open(out.get("outputFilePath") or "") as fh:
                out = json.load(fh)
        except (OSError, json.JSONDecodeError):
            return None
    data = out.get("data")
    return data if isinstance(data, dict) else None


def _twenty(query: str, variables: dict | None = None, timeout: int = 25) -> dict | None:
    """POST a GraphQL query to the self-hosted Twenty CRM.

    Returns ``{"__error__": ...}`` for transport/auth/GraphQL failures instead of
    None: a CRM that is down must read as "unavailable" in the brief, never as
    "no clients", which is the one failure mode that would quietly blank the
    whole top half of the report.
    """
    base = _env("TWENTY_BASE_URL")
    key = _env("TWENTY_API_KEY")
    if not base or not key:
        return {"__error__": "TWENTY_BASE_URL / TWENTY_API_KEY not set"}
    body = json.dumps({"query": query, "variables": variables or {}}).encode()
    req = urllib.request.Request(
        base.rstrip("/") + "/graphql",
        data=body,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        return {"__error__": f"HTTP {exc.code}"}
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return {"__error__": f"{type(exc).__name__}"}
    if payload.get("errors"):
        first = payload["errors"][0]
        return {"__error__": str(first.get("message", "graphql error"))[:200]}
    return payload.get("data") or {}


def collect_strategic_goals() -> str:
    """Active strategic goals (top 5 by priority) from the shared Ichor DB."""
    db = Path(SHARED_HERMES_HOME) / "ichor.db"
    if not db.exists():
        db = Path(HERMES_HOME) / "ichor.db"
    if not db.exists():
        return "[Ichor goal DB not found — skipping strategic alignment]"
    try:
        import sqlite3

        with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
            rows = conn.execute(
                "SELECT title, description, priority, target_date "
                "FROM strategic_goals WHERE status='active' "
                "ORDER BY priority DESC, id LIMIT 5"
            ).fetchall()
    except (sqlite3.Error, OSError) as exc:
        return f"[strategic goals unavailable: {type(exc).__name__}]"
    if not rows:
        return "[No active strategic goals recorded]"
    out = []
    for title, desc, prio, target in rows:
        first = re.split(r"(?<=\.)\s", (desc or "").strip())[0]
        if len(first) > 220:
            first = first[:220] + "…"
        due = f" · target {target}" if target else ""
        out.append(f"- (p{prio}) {title}{due} — {first}")
    return "\n".join(out)


def _gather_edges(data: dict | None, key: str) -> list[dict]:
    """Pull ``data[key].edges[].node`` out of a Twenty GraphQL result."""
    if not data or "__error__" in data:
        return []
    block = data.get(key) or {}
    return [e.get("node", {}) for e in (block.get("edges") or [])]


def _money(amount: dict | None) -> str:
    """Render Twenty's amountMicros/currencyCode pair."""
    if not amount:
        return ""
    # Twenty returns {"amountMicros": None, "currencyCode": "USD"} for a deal with
    # no amount set; rendering that produced "None USD" in the first live run.
    micros = amount.get("amountMicros")
    if micros in (None, ""):
        return ""
    code = amount.get("currencyCode") or "USD"
    try:
        return f"${int(micros) / 1_000_000:,.2f} {code}"
    except (TypeError, ValueError):
        return f"{micros} {code}"


CLIENTS_QUERY = """
query {
  opportunities(first: 100) {
    edges { node {
      name
      stage
      closeDate
      amount { amountMicros currencyCode }
      company {
        id
        name
        domainName { primaryLinkUrl }
        people(first: 8) { edges { node {
          name { firstName lastName }
          emails { primaryEmail }
          jobTitle
          relationshipType
          source
          metOn
        } } }
        taskTargets(first: 20) { edges { node { task {
          title
          dueAt
          status
        } } } }
        noteTargets(first: 2) { edges { node { note {
          title
          bodyV2 { markdown }
        } } } }
      }
      pointOfContact {
        name { firstName lastName }
        emails { primaryEmail }
        jobTitle
        source
      }
    } }
  }
  companies(first: 25) {
    edges { node {
      id
      name
      domainName { primaryLinkUrl }
      people(first: 8) { edges { node {
        name { firstName lastName }
        emails { primaryEmail }
        jobTitle
        relationshipType
        source
        metOn
      } } }
      taskTargets(first: 20) { edges { node { task {
        title
        dueAt
        status
      } } } }
      noteTargets(first: 2) { edges { node { note {
        title
        bodyV2 { markdown }
      } } } }
    } }
  }
}
"""


def collect_clients() -> str:
    """Clients and pipeline from Twenty — deal state, open work, last note."""
    data = _twenty(CLIENTS_QUERY)
    if data is None or "__error__" in (data or {}):
        reason = (data or {}).get("__error__", "no response")
        return f"[Twenty CRM unavailable: {reason}]"
    # Deals drive the roster: 295+ companies exist, so a company holding an
    # opportunity can sit past the first page of `companies(first: 25)`. Page
    # opportunities first, attach their company node (plus the deal's point of
    # contact when the company card lacks that email), then add the plain
    # company page as directory entries, deduped by id.
    companies: list[dict] = []
    by_id: dict[str, dict] = {}
    for opp in _gather_edges(data, "opportunities"):
        co = dict(opp.get("company") or {})
        cid = co.get("id") or co.get("name") or ""
        if not cid:
            continue
        existing = by_id.get(cid)
        if existing is None:
            existing = co
            existing["opportunities"] = {"edges": []}
            by_id[cid] = existing
            companies.append(existing)
        existing["opportunities"]["edges"].append({"node": opp})
        poc = opp.get("pointOfContact") or {}
        poc_email = (poc.get("emails") or {}).get("primaryEmail")
        people = _gather_edges(existing, "people")
        known = {(p.get("emails") or {}).get("primaryEmail") for p in people}
        if poc.get("name") and poc_email and poc_email not in known:
            people.append(poc)
            existing["people"] = {"edges": [{"node": p} for p in people]}
    for co in _gather_edges(data, "companies"):
        cid = co.get("id") or co.get("name") or ""
        if cid and cid in by_id:
            continue
        co["opportunities"] = {"edges": []}
        if cid:
            by_id[cid] = co
        companies.append(co)
    if not companies:
        return "[Twenty CRM reachable but holds no companies — seed the roster]"

    clients: list[str] = []
    pipeline: list[str] = []
    directory: list[str] = []
    for co in companies:
        name = (co.get("name") or "(unnamed)").strip()
        domain = ((co.get("domainName") or {}).get("primaryLinkUrl") or "").strip()
        people = _gather_edges(co, "people")
        opps = _gather_edges(co, "opportunities")
        tasks = [t.get("task") or {} for t in _gather_edges(co, "taskTargets")]
        notes = [n.get("note") or {} for n in _gather_edges(co, "noteTargets")]

        # A company with no opportunity at all is a directory entry (a card picked up
        # at a networking event), not a client and not pipeline. Counting it in either
        # bucket inflates the pipeline and turns its newsletters into "client mail".
        is_directory = not opps

        if not is_directory:
            for person in people:
                for addr in ((person.get("emails") or {}).get("primaryEmail"),):
                    if addr:
                        _CLIENT_MATCH["emails"].add(addr.lower())
            if domain:
                _CLIENT_MATCH["domains"].add(re.sub(r"^https?://(www\.)?", "", domain).strip("/").lower())

        # A company with nothing but a NEW-stage deal is a prospect, not a client.
        signed = [o for o in opps if (o.get("stage") or "") in ("MEETING", "PROPOSAL", "CUSTOMER")]
        line = [f"**{name}**" + (f" — {domain}" if domain else "")]
        contact_bits = []
        for person in people:
            nm = person.get("name") or {}
            full = " ".join(x for x in (nm.get("firstName"), nm.get("lastName")) if x) or "(unnamed)"
            email = (person.get("emails") or {}).get("primaryEmail")
            role = person.get("jobTitle")
            contact_bits.append(
                full + (f" <{email}>" if email else "") + (f" ({role})" if role else "")
            )
        if contact_bits:
            line.append("  contact: " + " · ".join(contact_bits))
        for opp in opps:
            bits = [f"deal: {opp.get('stage') or '?'} — {opp.get('name') or ''}".rstrip(" —")]
            amount = _money(opp.get("amount"))
            if amount:
                bits.append(amount)
            if opp.get("closeDate"):
                bits.append("close " + str(opp["closeDate"])[:10])
            line.append("  " + " · ".join(bits))
        open_work = [t for t in tasks if (t.get("status") or "TODO") != "DONE"]
        for task in open_work:
            due = f" due {str(task['dueAt'])[:10]}" if task.get("dueAt") else ""
            line.append(f"  open work: [{task.get('status') or 'TODO'}{due}] {task.get('title') or '?'}")
        if is_directory:
            origins = sorted(
                {
                    (person.get("source") or "").strip()
                    for person in people
                    if (person.get("source") or "").strip()
                }
            )
            if origins:
                line.append("  met via: " + " · ".join(origins))
            directory.append("\n".join(line))
            continue
        if notes:
            body = re.sub(r"\s+", " ", (notes[0].get("bodyV2") or {}).get("markdown") or "").strip()
            line.append(f"  latest note: {notes[0].get('title') or ''} — {body[:400]}")
        (clients if signed else pipeline).append("\n".join(line))

    out = ["## Clients"]
    out.extend(clients or ["(none with an active deal)"])
    out.append("")
    out.append("## Pipeline / follow-ups (no active deal yet)")
    out.extend(pipeline or ["(empty)"])
    if directory:
        # Kept last and compact: a growing directory must not crowd the deal picture.
        out.append("")
        out.append(f"## Directory (met, no deal yet — {len(directory)})")
        out.extend(directory)
    return "\n".join(out)


def collect_my_tasks() -> str:
    """Open items in Google Tasks 'My Tasks' — Konan's own actions only."""
    lists = _composio("GOOGLETASKS_LIST_TASK_LISTS", {})
    if lists is None:
        return "[Google Tasks unavailable — " + _unavailable_why() + "]"
    items = lists.get("items") or lists.get("taskLists") or []
    target = next(
        (
            l
            for l in items
            if (l.get("title") or "").strip().lower() == MY_TASKS_LIST_TITLE.lower()
        ),
        None,
    )
    if target is None:
        names = ", ".join((l.get("title") or "?") for l in items) or "(no lists)"
        return f"[Task list '{MY_TASKS_LIST_TITLE}' not found — lists: {names}]"
    data = _composio("GOOGLETASKS_LIST_TASKS", {"tasklist_id": target.get("id")})
    if data is None:
        return "[Google Tasks list read failed]"
    tasks = data.get("items") or data.get("tasks") or []
    # `showCompleted: false` returned ZERO rows on 2026-12-06 while a task
    # existed, so filter here rather than trusting the API flag.
    open_items = [t for t in tasks if (t.get("status") or "needsAction") != "completed"]
    if not open_items:
        return "No open items."
    out = []
    for task in open_items:
        line = f"- {task.get('title') or '(untitled)'}"
        if task.get("due"):
            line += f" · due {str(task['due'])[:10]}"
        note = re.sub(r"\s+", " ", (task.get("notes") or "")).strip()
        if note:
            line += f"\n    notes: {note[:260]}"
        out.append(line)
    return "\n".join(out)


def _fmt_when(node: dict, tz) -> str:
    """Render a Google Calendar start/end node as a local time string."""
    raw = (node or {}).get("dateTime")
    if raw:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if tz is not None:
                dt = dt.astimezone(tz)
            return dt.strftime("%a %d %b %H:%M")
        except ValueError:
            return raw
    return f"{(node or {}).get('date') or '?'} (all day)"


def collect_calendar() -> str:
    """Google Calendar, now-6h .. now+36h, local time."""
    try:
        from zoneinfo import ZoneInfo

        tz = ZoneInfo(LOCAL_TZ)
    except Exception:
        tz = None
    now = datetime.now(tz) if tz is not None else datetime.now(timezone.utc)
    data = _composio(
        "GOOGLECALENDAR_EVENTS_LIST",
        {
            "calendarId": "primary",
            "timeMin": (now - timedelta(hours=6)).isoformat(),
            "timeMax": (now + timedelta(hours=36)).isoformat(),
            "singleEvents": True,
            "orderBy": "startTime",
            "maxResults": 25,
        },
    )
    if data is None:
        return "[Google Calendar unavailable — " + _unavailable_why() + "]"
    events = data.get("items") or []
    if not events:
        return f"[No events from now-6h to now+36h ({LOCAL_TZ})]"
    out = []
    for ev in events:
        summary = ev.get("summary") or "(no title)"
        start, end = _fmt_when(ev.get("start") or {}, tz), _fmt_when(ev.get("end") or {}, tz)
        when = start if start == end else f"{start} → {end.split(' ')[-1]}"
        extra = []
        if ev.get("location"):
            extra.append(str(ev["location"])[:80])
        attendees = ev.get("attendees") or []
        if attendees:
            names = [
                (a.get("email") or "").split("@")[0]
                for a in attendees[:4]
                if not a.get("self")
            ]
            if names:
                extra.append("with " + ", ".join(names))
        out.append(f"- {when} — {summary}" + (f" ({'; '.join(extra)})" if extra else ""))
    return "\n".join(out)


def _sender_address(msg: dict) -> str:
    raw = msg.get("sender") or msg.get("from") or ""
    m = re.search(r"[\w.+-]+@[\w.-]+", str(raw))
    return m.group(0).lower() if m else ""


def collect_inbox_mail() -> str:
    """Last 5 days across personal + business Gmail, split client mail vs rest.

    Client replies arrive at konan@theoforgesolutions.com, which forwards to the
    business box (`hermes-cruz`); the personal box (konan.rudolph) holds bulk
    noise. Scanning only the personal box made the brief report "no client mail"
    while a client reply sat unread in the business one. Client mail is therefore
    the union of both boxes; the rest-of-inbox list stays personal-only so it
    remains readable.
    """
    query = "newer_than:5d -category:promotions -category:social -in:spam -in:trash"
    boxes = [
        ("personal", KONAN_GMAIL_ACCOUNT, 25, True),
        ("business", BUSINESS_GMAIL_ACCOUNT, 50, False),
    ]
    errors: list[str] = []
    client_mail: list[tuple[str, str]] = []
    other_mail: list[tuple[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    total = 0
    for label, account, limit, keep_rest in boxes:
        data = _composio(
            "GMAIL_FETCH_EMAILS",
            {"query": query, "max_results": limit},
            account=account,
        )
        if data is None:
            errors.append(f"{label} ({account})")
            continue
        messages = data.get("messages") or data.get("emails") or []
        total += len(messages)
        for msg in messages:
            addr = _sender_address(msg)
            domain = addr.split("@")[-1] if "@" in addr else ""
            is_client = addr in _CLIENT_MATCH["emails"] or any(
                domain and (domain == d or domain.endswith("." + d))
                for d in _CLIENT_MATCH["domains"]
            )
            stamp = str(msg.get("messageTimestamp") or "")
            key = (addr, str(msg.get("subject") or ""), stamp[:10])
            if key in seen:
                continue
            labels = msg.get("labelIds") or []
            flagged = "UNREAD" if "UNREAD" in labels else "read"
            line = (
                f"- {stamp[:10]} · "
                f"{str(msg.get('sender') or '')[:70]} · "
                f"\"{str(msg.get('subject') or '(no subject)')[:90]}\" · {flagged}"
            )
            # `preview` is a dict ({body, subject, ...}), not a string — str() on it
            # dumped raw Python repr into the brief on the first live run.
            raw_preview = msg.get("preview")
            if isinstance(raw_preview, dict):
                raw_preview = raw_preview.get("body") or raw_preview.get("subject") or ""
            preview = re.sub(r"\s+", " ", str(raw_preview or "")).strip()
            if preview:
                line += f"\n    {preview[:220]}"
            if is_client:
                seen.add(key)
                client_mail.append((stamp, line))
            elif keep_rest:
                seen.add(key)
                other_mail.append((stamp, line))

    if total == 0 and not errors:
        return "[Inbox empty for the last 5 days]"
    if total == 0 and errors:
        return "[Gmail unavailable — " + _unavailable_why() + " for: " + ", ".join(errors) + "]"

    client_mail.sort(key=lambda item: item[0], reverse=True)
    other_mail.sort(key=lambda item: item[0], reverse=True)
    out = ["## Client mail (act on these)"]
    if errors:
        # A failed mailbox must read as failed, never as "no client mail".
        out.append("[Gmail unavailable for: " + ", ".join(errors) + " — client mail may be missing]")
    out.extend([line for _, line in client_mail] or ["(none in the last 5 days)"])
    out.append("")
    out.append(f"## Rest of inbox ({len(other_mail)} items, last 5 days — titles only)")
    out.extend([line for _, line in other_mail[:8]] or ["(none)"])
    return "\n".join(out)


# ── Main ─────────────────────────────────────────────────────────────

# Collector registry — order = output order. The cron prompt lists these sections
# in the same order, so the LLM can locate them predictably. CLIENTS must run
# before INBOX_MAIL: it fills the client address cache the mail split reads.
COLLECTORS: list[tuple[str, str]] = [
    ("TIMESTAMP", "collect_timestamp"),
    ("STRATEGIC_GOALS", "collect_strategic_goals"),
    ("CLIENTS", "collect_clients"),
    ("MY_TASKS", "collect_my_tasks"),
    ("CALENDAR", "collect_calendar"),
    ("DAY_PLAN", "collect_day_plan"),
    ("LOOSE_THREADS", "collect_loose_threads"),
    ("INBOX_MAIL", "collect_inbox_mail"),
    ("OVERNIGHT_INBOX", "collect_overnight_inbox"),
    ("MEMORY_PIPELINE_HEALTH", "collect_memory_pipeline_health"),
    ("ATHENAEUM_TRIAGE", "collect_triage"),
    ("HERMES_DOJO_REPORT", "collect_hermes_dojo"),
    ("ICHOR_FORGE_REPORT", "collect_ichor_forge"),
    ("HADES_REPORT", "collect_hades"),
    ("HERMES_UPDATE", "collect_update_check"),
    ("GIT_STATUS", "collect_git_status"),
]


def _save_gate_source(text: str) -> None:
    """Mirror the collector output to the briefing-gate source snapshot.

    The briefing-gate validator grounds money amounts in the composed brief
    against the *latest collector output* for this cron job
    (~/.hermes/briefing-gate/source/<job_id>.txt). Best effort only: a snapshot
    failure must never break the briefing itself, so every error is swallowed.
    """
    try:
        override = os.environ.get("HERMES_BRIEFING_GATE_DIR")
        base = Path(override).expanduser() if override else Path("~/.hermes/briefing-gate").expanduser()
        source_dir = base / "source"
        source_dir.mkdir(parents=True, exist_ok=True)
        job_id = os.environ.get("HERMES_BRIEFING_GATE_JOB_ID", "0cc80904c7ae")
        target = source_dir / f"{job_id}.txt"
        tmp = target.with_name(f".{target.name}.tmp-{os.getpid()}")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, target)
    except Exception:
        pass


def main() -> None:
    # Buffer every line so the assembled payload can be mirrored to the gate
    # snapshot as well as stdout (byte-identical to the print() form).
    lines: list[str] = []

    def _out(value: object = "") -> None:
        lines.append(str(value))

    for header, func_name in COLLECTORS:
        func = globals().get(func_name)
        _out(f"=== {header} ===")
        if func is None:
            _out(f"[collector '{func_name}' not found]")
            _out()
            continue
        try:
            result = func()
        except Exception as e:
            result = f"[collector error: {type(e).__name__}: {e}]"
        if result:
            _out(result)
        _out()
    text = "\n".join(lines) + "\n"
    sys.stdout.write(text)
    _save_gate_source(text)


if __name__ == "__main__":
    main()
