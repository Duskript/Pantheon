"""Fragment guard — reject transcript debris before it becomes a memory row.

The Tier A extractor slices session transcripts into "subjects" with a
fixed backward word window, so code lines, markdown headers, JSON payloads
and tool output land in `warm_entities` (and `cold_events` / `ichor_events`)
as entity names: `"` , ``venv` ``, `# 401 buried`, `"output": "..."`,
`dictation cannot start because of:\n155|-`. They pass every NOT NULL check,
carry ordinary importance, and outrank real memories in recall.

The guard is a name-level predicate shared by every extractor write path:

    is_fragment_name(name, category) -> True when the name is debris

Rules (any one match => fragment):
  * empty name;
  * leading punctuation (quote, backtick, pipe, #, >, bracket, slash, ...);
  * backtick / embedded newline / escaped-newline (`\\n`) inside;
  * code / tool-output signature (quotes, braces, `exit_code`, `12|`, ```);
  * shorter than 6 chars outside a structured entity category (bare token);
  * long name whose alpha ratio is below 0.72 (code soup, not prose).

Entity categories (`person`, `concept`, `project`, ...) are exempt from the
length rule only, so real short names such as `Iris` or `Thoth` survive.
"""

from __future__ import annotations

import re
from typing import Mapping, Optional

# Categories that hold real named entities rather than transcript phrases.
ENTITY_CATEGORIES = frozenset(
    {
        "person",
        "concept",
        "project",
        "organization",
        "tool",
        "service",
        "entity",
        "file",
        "task",
        "document",
        "github_repo",
        "role",
        "url",
        "company",
        "product",
        "technology",
        "location",
        "system",
    }
)

# First character of a truncated line / code snippet / markdown artifact.
_LEADING_JUNK = frozenset("\"'`|#>~@$%^&*+=[]{}()\\/-")

# Code / tool-output signatures (mirrors the junk-blocker regex).
_CODE_SIG_RE = re.compile(
    r'exit_code|"output"|"stdout"|"stderr"|prompt_preview'
    r'|Traceback \(most recent call last\)|Ran \d+ tests|FAILED \(failures='
    r'|\d+\|'
    r'|\\n|\\"|\\u[0-9a-f]{4}|\\x1b|\[\d+m'
    r'|[{}\[\]<>]|```|`[\w_]+`',
    re.M,
)

MIN_NAME_LEN = 6
MIN_ALPHA_RATIO = 0.72
LOW_ALPHA_MIN_LEN = 12


def _alpha_ratio(text: str) -> float:
    stripped = text.strip()
    if not stripped:
        return 1.0
    return sum(ch.isalpha() or ch.isspace() for ch in stripped) / len(stripped)


def _punct_ratio(text: str) -> float:
    """Share of characters that are punctuation/symbols (non alnum, non space)."""
    stripped = text.strip()
    if not stripped:
        return 0.0
    return sum(1 for ch in stripped if not ch.isalnum() and not ch.isspace()) / len(stripped)


def is_fragment_name(name: Optional[str], category: str = "") -> bool:
    """True when `name` is transcript debris, not an entity name."""
    n = (name or "").strip()
    if not n:
        return True
    if n[0] in _LEADING_JUNK:
        return True
    if "`" in n or "\n" in n or "\\n" in n:
        return True
    if _CODE_SIG_RE.search(n):
        return True
    if len(n) < MIN_NAME_LEN and (category or "") not in ENTITY_CATEGORIES:
        return True
    # Code soup: long name with little prose, plus punctuation density or no
    # spaces at all. The punctuation/no-space qualifier keeps mixed-case
    # labels such as "test pref B5-12345" or "Phase 4.0b PR #35" alive.
    if len(n) >= LOW_ALPHA_MIN_LEN and _alpha_ratio(n) < MIN_ALPHA_RATIO:
        if _punct_ratio(n) > 0.12 or " " not in n:
            return True
    return False


def is_fragment_event(ev: Mapping) -> bool:
    """True when an extracted event's subject is debris.

    Checks `subject` first and falls back to `object` for events that only
    carry a matched phrase.
    """
    subject = ev.get("subject") or ev.get("object") or ""
    return is_fragment_name(subject, str(ev.get("event_type") or ""))


# ── Slice guard (2026-12-14) ────────────────────────────────────────────
# Tier A builds `subject` with a fixed 5-word backward window, so even
# well-formed prose subjects are usually mid-clause slices: "of gods with
# their m", "per-action approval, not just O", "The container". They pass
# the fragment guard but are not usable entities. A slice is detected by:
#   * first word is a lowercase/function stop word (mechanical window cut);
#   * last token is a dangling 1-2 char fragment;
#   * trailing open punctuation or file:line prefix.
# 46,981 of 89,795 residual rows matched this on 2026-12-14 and were purged
# (backup table warm_entities_backup_20261214_slices).
_STOP_WORDS = frozenset(
    """of to in and the a an for with as that this it is are was were be been
    being by on at from but or so then when while if which who whom whose
    what how why where there here these those their them they we i you he she
    his her its our your my me us do does did have has had will would could
    should may might can shall not no yes also just very""".split()
)

_FILE_LINE_RE = re.compile(r"\.(py|ts|tsx|js|json|md|sh|yaml|yml|sql|txt|html|css):\d+")


def is_slice_name(name: Optional[str], category: str = "") -> bool:
    """True when the subject looks like a mid-clause transcript slice."""
    t = (name or "").strip()
    if not t:
        return True
    words = t.split()
    if not words:
        return True
    if words[0].lower().strip(",.:;)(") in _STOP_WORDS:
        return True
    last = words[-1].strip(",.:;)]\"'")
    if len(last) <= 2 and (len(last) == 1 or last.islower()):
        return True
    if t[-1] in ',|(;:[/\\':
        return True
    if _FILE_LINE_RE.search(t):
        return True
    return False


def is_low_value_name(name: Optional[str], category: str = "") -> bool:
    """Combined write-time gate: fragment debris or mid-clause slice."""
    return is_fragment_name(name, category) or is_slice_name(name, category)
