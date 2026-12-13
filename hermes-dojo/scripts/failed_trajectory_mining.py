#!/usr/bin/env python3
"""Failed Trajectory Mining — find the most common failure modes each week.

Precision gate (added 2026-11-29): the ichor_events stream is overwhelmingly
regex-derived (``source='tier_a'``), so a bare keyword hit is NOT evidence of a
failure — it is usually report prose that happens to use the word "failed".
A pattern is only promoted when it clears a corroboration test, and patterns
that are really one ingest batch are collapsed to a single occurrence.

See skill ``hermes-dojo-prevention/failed-trajectory-mining-precision``.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

HERMES_HOME = Path.home() / ".hermes"
ICHOR_DB = HERMES_HOME / "ichor.db"
DOJO_DIR = Path.home() / "pantheon" / "hermes-dojo"
FAILURE_LOG = DOJO_DIR / "logs" / "failure_patterns.jsonl"

FAILURE_EVENT_TYPES = ("blocker", "correction")
FAILURE_KEYWORDS = (
    "error:", "traceback", "failed", "timeout", "retry",
    "exception", "moduleNotFoundError", "importError",
    "operation timed out", "connection refused",
    "permission denied", "no such file",
    "could not", "unable to", "cannot",
)

MIN_OCCURRENCES: int = 2
MAX_PATTERNS: int = 5

# --- Corroboration: a real failure leaves one of these behind -----------------
# Deliberately excludes bare `HTTP 2xx` — a 200 is a success, yet the old
# `HTTP \\d{3}` clause counted it as a failure signature.
CONCRETE_SIGNATURES: Tuple[re.Pattern, ...] = (
    re.compile(r"\b\w+(?:Error|Exception)\b"),
    re.compile(r"Traceback \(most recent call last\)"),
    re.compile(r"exit code \d+"),
    re.compile(r"\bexit 12[0-9]\b"),
    re.compile(r"HTTP [45]\d{2}"),
    re.compile(r"\b(?:ModuleNotFoundError|ImportError|OperationalError|"
               r"AssertionError|TimeoutError|ConnectionError|ConnectError)\b"),
    # Auth walls arrive as a 200-shaped JSON body, not an `*Error` token, so the
    # clauses above miss them. Measured 2026-12-13: god-notify's
    # `{"error":"Authentication required"}` burned 3+ blocker rows over 5 days
    # and this miner reported 0 patterns throughout.
    re.compile(r"Authentication required", re.I),
    re.compile(r'"error"\s*:\s*"(?:[^"]*\b(?:unauthorized|forbidden|auth\w*)\b[^"]*)"', re.I),
)

# The miner's own output / sibling monitor dumps get re-ingested as tier_a
# blocker rows; counting them measures the dojo's own exhaust.
ECHO_PATTERNS: Tuple[re.Pattern, ...] = (
    re.compile(r"\(\d+ occurrences\)"),
    re.compile(r"Gods: \{"),
    re.compile(r"Types: \["),
    re.compile(r"\bSample:"),
    re.compile(r"retry_patterns\s*[:=]\s*\["),
    re.compile(r"correction_samples"),
    re.compile(r"Treat single-keyword patterns"),
)

CODE_SHAPE = re.compile(r"\d+\||\{\}|\[\[|\]\]|\\n|\\u[0-9a-fA-F]{4}")

# Cheap SQL hints used to pull *concrete-signature* rows out of event types the
# miner does not normally read (reference / digest_entry / follow_up). The verbatim
# error often survives only in a god's reference or digest row, while the in-scope
# blocker row just says "the API path failed" -- plain prose the gate rejects.
# Measured 2026-12-13: god-notify's auth wall lived in `reference` rows for two
# weeks while the 7d blocker window held no corroborable row at all.
#
# Deliberately NARROW. A first cut also hinted on "%Error:%", "%exit code%",
# "%HTTP 4__%" and pulled 1,352 "HTTP 403 probe" health-check rows and 84 digest
# rows about 429s -- telemetry and prose, not failures. Recall is not worth that.
CONCRETE_SQL_HINTS: Tuple[str, ...] = (
    "%Authentication required%",
)

# A negative probe is a *success*: "opencode-go reachable (HTTP 403 probe, 0
# consecutive failures)" proves the opposite of an outage. Without this guard the
# `HTTP [45]\d{2}` signature promotes every reachability probe as a failure.
NEGATIVE_PROBE: Tuple[re.Pattern, ...] = (
    re.compile(r"HTTP [45]\d{2}\s+probe", re.I),
    re.compile(r"probe[^.]{0,40}0 consecutive failures", re.I),
    re.compile(r"\breachable\b[^.]{0,30}HTTP [45]\d{2}", re.I),
)


def _alpha_ratio(text: str) -> float:
    """Fraction of non-space characters that are alphabetic."""
    solid = [c for c in text if not c.isspace()]
    if not solid:
        return 0.0
    return sum(1 for c in solid if c.isalpha()) / len(solid)


def _is_echo(text: str) -> bool:
    """True when the row is the miner's / a monitor's own output."""
    return any(p.search(text) for p in ECHO_PATTERNS)


def _has_concrete_signature(text: str) -> bool:
    """True when the text carries a real, machine-shaped error signal."""
    return any(p.search(text) for p in CONCRETE_SIGNATURES)


def _is_prose_artifact(text: str, subject: str) -> bool:
    """Prose that still names a concrete artifact (file:line, script, exit code)."""
    if _alpha_ratio(text) < 0.9:
        return False
    if len(text.split()) < 8:
        return False
    if CODE_SHAPE.search(text) or "`" in text:
        return False
    # Must name *where* the failure happened, not merely assert that it did.
    return bool(re.search(r"[\w./-]+\.(?:py|sh|js|ts|json|md|db)\b|:\d+\b", text))


def _is_corroborated(ev: Dict[str, Any]) -> bool:
    """Apply the precision gate from the prevention skill.

    Three independent traps are rejected here, each measured rather than assumed:

    1. Echo — the miner's own output or a sibling monitor dump re-ingested as a
       tier_a row. Counting it measures the dojo's exhaust, not a failure.
    2. Negative probe — `HTTP 403 probe` from a health check means the endpoint was
       *reachable* and answered. The `HTTP [45]\\d{2}` signature cannot tell a probe
       apart from an outage, so it is filtered explicitly.
    3. Bare prose — a tier_a sentence that merely uses the word "failed".
    """
    subject = ev.get("subject") or ""
    raw = ev.get("raw_text") or ""
    text = f"{subject} {raw}"

    if _is_echo(text):
        return False
    # A deliberate negative probe proves reachability; it is not a failure event.
    # The auth-wall check is exempted so a real wall in the same row still counts.
    if (any(p.search(text) for p in NEGATIVE_PROBE)
            and not re.search(r"Authentication required", text, re.I)):
        return False
    # 1. Authored by a god/manual source rather than the tier_a regex extractor.
    if (ev.get("source") or "") != "tier_a":
        return True
    # 2. A concrete error signature anywhere in the row.
    if _has_concrete_signature(text):
        return True
    # 3. Prose that names the concrete artifact that failed.
    return _is_prose_artifact(raw, subject)


def _failure_signature(subject: str, raw_text: str) -> str:
    """Prefer a concrete error token; fall back to the first keyword hit."""
    text = f"{subject} {raw_text}"
    concrete = re.search(r"\b\w+(?:Error|Exception)\b", text)
    if concrete:
        return concrete.group(0).lower()
    http = re.search(r"HTTP [45]\d{2}", text)
    if http:
        return http.group(0).upper()
    lowered = text.lower()
    for kw in FAILURE_KEYWORDS:
        if kw in lowered:
            return kw
    words = [w for w in subject.lower().split() if len(w) > 2]
    return words[0] if words else "unknown"


def _collapse_batches(events: List[Dict[str, Any]]) -> Tuple[int, int]:
    """Return (independent_count, largest_batch_size).

    If >=70% of hits share one minute they are a single ingest batch, not N
    independent failures.
    """
    if not events:
        return 0, 0
    minutes = Counter((e.get("created_at") or "")[:16] for e in events)
    minute, biggest = minutes.most_common(1)[0]
    if biggest >= 0.7 * len(events):
        return 1, biggest
    return len(events), biggest


# --- Artifact clustering: a shared WORD is not a shared failure -----------------
_TOKEN_RE = re.compile(r"[A-Za-z][\w./-]{4,}[A-Za-z0-9_]")
# Generic error types are the *signature*, not the artifact causing it.
_GENERIC_TOKENS = frozenset({"typeerror", "valueerror", "runtimeerror", "keyerror",
                             "attributeerror", "assertionerror", "exception",
                             "error", "traceback"})


def _artifact_tokens(text: str) -> set:
    """Code-shaped identifiers in ``text``: ``FooteredReply``, ``browser_exec``,
    ``session_id``, ``gateway/run_turn.py``. Plain lowercase English is dropped,
    so two unrelated rows sharing only ``TypeError`` share no artifact."""
    tokens = set()
    for raw in _TOKEN_RE.findall(text or ""):
        tok = raw.strip("./-")
        if len(tok) < 6 or tok.lower() in _GENERIC_TOKENS:
            continue
        has_inner_upper = any(c.isupper() for c in tok[1:])
        if not (has_inner_upper or "_" in tok or "/" in tok or "-" in tok
                or "." in tok):
            continue
        tokens.add(tok.lower())
    return tokens


def _cluster_by_artifact(sig: str, events: List[Dict[str, Any]]) -> List[List[Dict]]:
    """Split one signature group into clusters that share a code artifact.

    Measured 2026-12-06: ``typeerror`` (2) mixed report prose about
    ``browser_exec`` with a real ``FooteredReply.__new__()`` crash. Events with
    no code token stay singletons -- prose recurrence alone is not a pattern.
    """
    clusters: List[Dict[str, Any]] = []
    for ev in events:
        toks = _artifact_tokens(f"{ev.get('subject') or ''} {ev.get('raw_text') or ''}")
        if not toks:
            clusters.append({"tokens": set(), "events": [ev]})
            continue
        for c in clusters:
            if c["tokens"] and c["tokens"] & toks:
                c["tokens"] |= toks
                c["events"].append(ev)
                break
        else:
            clusters.append({"tokens": set(toks), "events": [ev]})
    return [c["events"] for c in sorted(clusters, key=lambda c: -len(c["events"]))]


def find_failure_patterns(
    db_path: str | None = None,
    days: int = 7,
    reference_now: datetime | None = None,
    raw_mode: bool = False,
) -> Dict[str, Any]:
    path = Path(db_path or ICHOR_DB)
    if not path.exists():
        return {"patterns": [], "total_events_scanned": 0, "error": "db not found"}

    now = reference_now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=days)).isoformat()

    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row

    type_ph = ", ".join("?" for _ in FAILURE_EVENT_TYPES)
    rows = conn.execute(
        f"SELECT id, subject, raw_text, god_name, event_type, importance, created_at, source "
        f"FROM ichor_events "
        f"WHERE event_type IN ({type_ph}) "
        f"  AND created_at >= ? "
        f"ORDER BY created_at DESC "
        f"LIMIT 5000",
        (*FAILURE_EVENT_TYPES, cutoff),
    ).fetchall()
    # Out-of-scope event types are read *only* where a cheap SQL hint says the row
    # carries a machine-shaped error. Same corroboration gate applies afterwards,
    # so prose in reference/digest rows still cannot become a pattern.
    #
    # `health_check` is excluded outright: it is ~27k rows/week of probe telemetry
    # whose "HTTP 403 probe" lines are successes, and it floods the signature
    # counter (measured 2026-12-13: 1,352 false occurrences from one widened pass).
    hint_ph = " OR ".join("raw_text LIKE ?" for _ in CONCRETE_SQL_HINTS)
    out_of_scope = conn.execute(
        f"SELECT id, subject, raw_text, god_name, event_type, importance, created_at, source "
        f"FROM ichor_events "
        f"WHERE event_type NOT IN ({type_ph}, 'health_check') "
        f"  AND created_at >= ? "
        f"  AND ({hint_ph}) "
        f"ORDER BY created_at DESC "
        f"LIMIT 5000",
        (*FAILURE_EVENT_TYPES, cutoff, *CONCRETE_SQL_HINTS),
    ).fetchall()
    seen_ids = {r["id"] for r in rows}
    rows = list(rows) + [r for r in out_of_scope if r["id"] not in seen_ids]
    # Coverage check: a newest-N slice is not the window. 2026-12-06 measured
    # 1,051 in-window rows against the old LIMIT 500 -> 52% uninspected, and the
    # rows past the cap held the week's only new corroborated signature.
    in_window = conn.execute(
        f"SELECT COUNT(*) FROM ichor_events "
        f"WHERE event_type IN ({type_ph}) AND created_at >= ?",
        (*FAILURE_EVENT_TYPES, cutoff),
    ).fetchone()[0] + len(out_of_scope)
    conn.close()

    text_matches: List[Dict[str, Any]] = []
    rejected = 0
    for row in rows:
        rec = dict(row)
        raw = (rec["raw_text"] or "").lower()
        text = f"{rec.get('subject') or ''} {rec.get('raw_text') or ''}"
        # A concrete signature is itself sufficient evidence; the keyword list is
        # only a cheap prefilter and misses rows that name an error without prose
        # mood words ("Authentication required", "exit code 1").
        if not any(kw in raw for kw in FAILURE_KEYWORDS) and not _has_concrete_signature(text):
            continue
        if raw_mode or _is_corroborated(rec):
            text_matches.append(rec)
        else:
            rejected += 1

    if not text_matches:
        return {
            "patterns": [],
            "total_events_scanned": len(rows),
            "rows_in_window": in_window,
            "rejected_uncorroborated": rejected,
        }

    by_sig: Dict[str, List[Dict]] = defaultdict(list)
    for ev in text_matches:
        sig = _failure_signature(
            ev.get("subject", ""),
            ev.get("raw_text", ""),
        )
        by_sig[sig].append(ev)

    patterns: List[Dict[str, Any]] = []
    for sig, events in sorted(by_sig.items(), key=lambda x: -len(x[1])):
        for cluster in _cluster_by_artifact(sig, events):
            independent, batch = _collapse_batches(cluster)
            # A single ingest batch cannot clear the recurrence threshold on its own.
            if independent < MIN_OCCURRENCES:
                continue
            gods = Counter(e.get("god_name", "") for e in cluster)
            sample_raw = (cluster[0].get("raw_text") or "")[:200].replace("\n", " ")
            patterns.append({
                "signature": sig,
                "occurrences": independent,
                "raw_occurrences": len(cluster),
                "largest_batch": batch,
                "god_distribution": dict(gods.most_common(3)),
                "artifacts": sorted(_artifact_tokens(
                    " ".join(f"{e.get('subject') or ''} {e.get('raw_text') or ''}"
                             for e in cluster)))[:5],
                "sample_id": cluster[0]["id"],
                "sample_raw": sample_raw,
                "event_types": list({e.get("event_type", "") for e in cluster}),
            })
            if len(patterns) >= MAX_PATTERNS:
                break
        if len(patterns) >= MAX_PATTERNS:
            break

    return {
        "patterns": patterns,
        "total_events_scanned": len(rows),
        "rows_in_window": in_window,
        "rejected_uncorroborated": rejected,
    }


def log_pattern(pattern: Dict[str, Any], action: str = "analyzed") -> None:
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "action": action,
        "signature": pattern.get("signature", ""),
        "occurrences": pattern.get("occurrences", 0),
    }
    FAILURE_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(FAILURE_LOG, "a") as fh:
        fh.write(json.dumps(entry) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description="Failed Trajectory Mining")
    ap.add_argument("--days", type=int, default=7, help="Look-back window (default: 7)")
    ap.add_argument("--db", default=str(ICHOR_DB), help="Path to ichor.db")
    ap.add_argument("--json", action="store_true", help="Output JSON instead of text")
    ap.add_argument(
        "--raw",
        action="store_true",
        help="Disable the corroboration gate (pre-2026-11-29 behaviour, noisy)",
    )
    args = ap.parse_args()

    result = find_failure_patterns(
        db_path=args.db, days=args.days, raw_mode=args.raw
    )

    if args.json:
        print(json.dumps(result, indent=2, default=str))
        return

    scanned = result.get("total_events_scanned", 0)
    in_window = result.get("rows_in_window", scanned)
    rejected = result.get("rejected_uncorroborated", 0)
    coverage = "" if in_window == scanned else f" of {in_window} in-window"
    print(
        f"Scanned {scanned}{coverage} events, found {len(result.get('patterns', []))} "
        f"failure pattern(s); rejected {rejected} uncorroborated keyword hit(s)."
    )
    for p in result.get("patterns", []):
        print(f"PATTERN: {p['signature']} ({p['occurrences']} occurrences)")
        print(f"  Gods: {p['god_distribution']}")
        print(f"  Types: {p['event_types']}")
        print(f"  Artifacts: {p.get('artifacts') or ['(none)']}")
        if p.get("raw_occurrences", p["occurrences"]) != p["occurrences"]:
            print(
                f"  Note: {p['raw_occurrences']} rows collapsed to "
                f"{p['occurrences']} independent (one ingest batch of {p['largest_batch']})"
            )
        print(f"  Sample: {p['sample_raw'][:150]}")
        print()


if __name__ == "__main__":
    main()
