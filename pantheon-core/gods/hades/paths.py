"""Hades paths and constants.

Single source of truth for filesystem locations. Brittleness fix #2
(2026-06-03): replaced hardcoded `os.path.expanduser("~konan")` with an
env-var override + standard `~` fallback. This means the pipeline now
works on any machine that sets `HADES_HOME`, and on this one without
relying on a hardcoded username.
"""

from __future__ import annotations

import os
from pathlib import Path

# Brittleness fix #2: env-overridable home.
# `HADES_HOME` lets you point the pipeline at a different athenaeum for
# staging, testing, or running on a machine where the user isn't `konan`.
# Default keeps the prior behavior (uses `~` for the real home).
REAL_HOME: str = os.environ.get("HADES_HOME") or os.path.expanduser("~")

ATHENAEUM_ROOT: Path = Path(f"{REAL_HOME}/athenaeum")
CHROMA_DIR: Path = Path(f"{REAL_HOME}/.hermes/pantheon/chroma")
GRAPH_DB: Path = Path(f"{REAL_HOME}/.hermes/pantheon/graph.db")
SUGGEST_FILE: Path = Path(f"{REAL_HOME}/.hermes/pantheon/suggested-codexes.json")
HERMES_INBOX: Path = Path(f"{REAL_HOME}/pantheon/gods/messages/hermes")

# Brittleness fix #4: per-phase resumable state file. Hades writes here
# after each phase completes; on startup, completed phases are skipped.
# The file is best-effort — if it's missing or malformed, the run starts
# from scratch (fail-open, not fail-closed).
HADES_STATE_FILE: Path = Path(f"{REAL_HOME}/.hermes/pantheon/hades-state.json")

# Brittleness fix #5: notif-cron decoupled from main cron. The notif
# at 9:15am checks for this file before declaring "all good" — if it's
# older than 24h, the notif should alert instead of rubber-stamping.
HADES_LAST_SUCCESS: Path = Path(f"{REAL_HOME}/.hermes/pantheon/hades-last-success.json")

INDEX_DESCRIPTION: str = (
    "Content in `{path}` is managed by Demeter and Mnemosyne.\n"
    "Files are auto-detected and embedded into the vector store on change."
)

# Files older than this (in days) are archive candidates if not linked in the graph
STALE_THRESHOLD_DAYS: int = 90

# Codex exclusion list — system codices we don't auto-archive
SYSTEM_CODEXES: set[str] = {"Codex-Pantheon"}

# Canonical codex set. This list used to be the ONLY thing health/distill/
# archive swept, so every codex created after it was written was silently
# invisible to the nightly run — 42 `Codex-*` directories existed on disk
# while the report showed 7 (Codex-Apollo: 538 files / 37 undistilled
# sessions, Codex-God-thoth: 1372 files, Codex-User: 147 files all ignored).
# Discovery below replaces the hardcoded list; `_EXPLICIT_CODEXES` is kept as
# a floor so staging runs and fresh checkouts still resolve.
_EXPLICIT_CODEXES: list[str] = [
    "Codex-Forge", "Codex-Pantheon", "Codex-Infrastructure",
    "Codex-SKC", "Codex-Fiction", "Codex-Asclepius", "Codex-General",
]

# Aggregation output, not a source corpus — re-scannning it would re-distill
# already-distilled content and flood the stale-candidate list.
_SKIP_CODEX_DIRS: set[str] = {"Codex-Distilled"}


def _discover_codexes() -> list[str]:
    """Every `Codex-*` directory under ATHENAEUM_ROOT, plus the explicit floor."""
    discovered: list[str] = []
    try:
        entries = sorted(ATHENAEUM_ROOT.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        entries = []
    for entry in entries:
        if not entry.name.startswith("Codex-") or not entry.is_dir():
            continue
        if entry.name in _SKIP_CODEX_DIRS:
            continue
        discovered.append(entry.name)
    for name in _EXPLICIT_CODEXES:
        if name not in discovered:
            discovered.append(name)
    return discovered


KNOWN_CODEXES: list[str] = _discover_codexes()

# Bulk corpora that must never dominate the stale-candidate triage list.
# These stay in health/distill (they are real codexes with real sessions), but
# their files are reference data rather than curatable knowledge — 8,359
# Codex-Tax-US files alone were 47% of a 12,054-entry stale list, which makes
# the list useless for deciding what to archive. Override without a code edit:
#   HADES_STALE_SKIP_CODEXES="Codex-Tax-US,Codex-Other"
STALE_SKIP_CODEXES: set[str] = {
    name.strip()
    for name in os.environ.get(
        "HADES_STALE_SKIP_CODEXES", "Codex-Tax-US"
    ).split(",")
    if name.strip()
}

EMBEDDABLE_EXTS: set[str] = {".md", ".txt", ".json", ".yaml", ".yml"}
DISTILLED_DIR_NAME: str = "distilled"
ARCHIVE_DIR_NAME: str = "archive"
SESSIONS_DIR_NAME: str = "sessions"
