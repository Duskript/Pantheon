"""Ichor Tier A — Zero-LLM Regex Extraction Engine.

Fires on compaction events (configurable threshold, default 40%).
Extracts structured events from conversation text using compiled regex patterns.
Events are stored in the ichor_events table via IchorDB for instant FTS5 search.

Usage:
    extractor = TierAExtractor()
    count = extractor.extract_and_store(text, session_id, god_name="apollo")

P4d (2026-06-15): batch-merge + reclassify for over-fragmentation.
  - _merge_adjacent_events() merges same-type events from the same session
    whose raw_text windows overlap, collapsing N fragments into 1 event.
  - _downgrade_noisy_blockers() reclassifies low-confidence blocker events
    as follow_up when the batch is large and the raw_text looks like task
    language (fix, implement, test, etc.) rather than a gating issue.
"""

import difflib
import logging
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from lib.ichor_db import (
    IchorDB,
    auto_generate_tiers,
    content_hash as _content_hash,
)
from lib.ichor_temporal import newer_than_sql
from lib.ichor_patterns import PATTERNS, EVENT_TYPE_META, ALL_TYPES
from lib.ichor.fragment_guard import is_fragment_name, is_low_value_name

logger = logging.getLogger("ichor_tier_a")

# Events below this confidence are discarded
CONFIDENCE_FLOOR = 0.5

# Default path for the Ichor database
ICHOR_DB_PATH = os.path.expanduser("~/.hermes/ichor.db")

# ── System-session guard (2026-09-17) ─────────────────────────────────────
# Cron/runner sessions are machine-generated: their transcripts contain the
# job prompt, the collector/injected context, and tool scaffolding. Regex
# extraction turns that scaffolding into junk "blocker"/"reference" events
# (the observed inbox pollution: literal prompt fragments like
# "HARD FAILURE RULE" classified as blockers). The gateway already passes
# skip_memory=True for cron sessions; this guard enforces the same invariant
# at the extraction choke point so every caller (provider sync_turn /
# on_session_end, inactivity nudge, scripts) honours it.
SYSTEM_SESSION_PREFIXES = ("cron_", "run_", "hook_", "webhook_", "subagent_")


# Upstream half of the 2026-09-21 dedupe work: refuse to re-store identical
# content. Measured before this: 88% of the surviving memory was byte-identical
# duplication and one prompt fragment had been stored 19,108 times, because the
# extractor ran on every turn and stored the same text again each time. The
# content_hash column (see ichor-content-hash-migrate.py) makes the check an
# indexed lookup. Duplicates are dropped, not merged blindly: the first stored
# copy stays canonical and gets its importance nudged instead.
CONTENT_DEDUPE_WINDOW_DAYS: int = 30


def _find_duplicate_id(db, content_hash: str) -> Optional[int]:
    """Row id of an identical event stored inside the dedupe window, else None.

    Fails open (returns None) so a lookup problem - including a database that
    has not had the content_hash migration applied yet - can never block a
    memory write.
    """
    try:
        conn = db.connect()
        row = conn.execute(
            # Normalised window (see lib/ichor_temporal.CREATED_AT_SHAPES):
            # the raw column compared to a same-shaped literal is only
            # correct to the DAY, which would let a duplicate from just
            # outside the window slip through. The content_hash index still
            # drives the plan, so this costs nothing on the write path.
            f"SELECT id FROM ichor_events WHERE content_hash = ? "
            f"AND {newer_than_sql('created_at', days=CONTENT_DEDUPE_WINDOW_DAYS)} LIMIT 1",
            (content_hash,),
        ).fetchone()
        return int(row[0]) if row else None
    except Exception as exc:  # noqa: BLE001 - never block a write
        logger.debug("content dedupe lookup skipped: %s", exc)
        return None


def _is_system_session(session_id: str) -> bool:
    return bool(session_id) and session_id.startswith(SYSTEM_SESSION_PREFIXES)

# ── Merge threshold for adjacent fragment collapse (P4d) ─────────────────
# Two same-type events from the same session are merged if their raw_text
# windows have a similarity ratio >= this threshold (0.0-1.0, difflib).
ADJACENT_MERGE_THRESHOLD = 0.40

# ── Batch size threshold for noisy-blocker reclassification (P4d) ────────
# When a single session produces this many events in one extract_and_store
# call, low-confidence blockers are scrutinised for task-language reclassification.
BATCH_SIZE_RECLASSIFY = 10

# ── Task-language trigger words for blocker→follow_up reclassification ───
# If a low-confidence blocker's raw_text contains more task words than
# blocking/gating words, it's probably describing work to do, not a blocker.
_TASK_WORDS = frozenset({
    "fix", "implement", "add", "update", "test", "review", "refactor",
    "build", "create", "write", "deploy", "rework", "improve", "change",
    "modify", "adjust", "configure", "migrate", "upgrade", "replace",
    "rewrite", "clean", "cleanup", "simplify", "extract", "consolidate",
    "TODO", "FIXME", "HACK", "XXX", "to-do", "todo",
})

# ── Gating/blocking trigger words that signal a real blocker ─────────────
_BLOCK_WORDS = frozenset({
    "stuck", "blocked", "can't figure", "can't find", "can't get",
    "cannot proceed", "blocking me", "showstopper", "dealbreaker",
    "halted", "impassable", "dead end", "roadblock", "brick wall",
    "no way forward", "at a standstill",
})


# ── Junk-blocker filter (2026-09-25) ─────────────────────────────────────
# The blocker patterns match error-ish words inside tool output, source
# code, prompt fragments and gateway metadata, so the store filled with
# fragments like `"exit_code": 0} {"output": "..."` and `102|  except
# Exception`. Measured over 9,799 historical blockers: ~84% are non-prose
# fragments. Blocker baseline_confidence is 0.8, so every blocker lands
# >=0.70 and _downgrade_noisy_blockers (threshold 0.65) never fires --
# content, not confidence, has to decide. Fragments are DROPPED, not
# reclassified: they are noise, not follow-ups.
_JUNK_BLOCKER_RE = re.compile(
    r'exit_code|"output"|"stdout"|"stderr"|prompt_preview|Gateway message origin'
    r'|Traceback \(most recent call last\)|Ran \d+ tests|FAILED \(failures='
    r'|\d+\|'
    r'|\\n|\\"|\\u[0-9a-f]{4}|\\x1b|\[\d+m'
    r'|[{}\[\]<>]|```|`[\w_]+`',
    re.M,
)


def _alpha_ratio(text: str) -> float:
    """Share of characters that are letters or whitespace (prose-ness)."""
    stripped = text.strip()
    if not stripped:
        return 1.0
    return sum(ch.isalpha() or ch.isspace() for ch in stripped) / len(stripped)


def _is_junk_blocker(raw_text: str) -> bool:
    """True when a blocker's raw_text is a code/tool/transcript fragment."""
    text = (raw_text or "").strip()
    if len(text) < 12:
        return True
    if _JUNK_BLOCKER_RE.search(text):
        return True
    return len(text) >= 40 and _alpha_ratio(text) < 0.72

# Default importance (0-100) seeded at Tier A insert time, indexed by
# event_type. Higher = more retrieval-worthy on day-zero before any
# access/confirm/contradict signals have had a chance to move it.
# Defined here in Tier A (Q3 answer, msg_20260612_073307_marvin) rather
# than imported from lib.ichor_score to avoid a hard dep between Tier A
# and the unified score module, which is still a half-shipped refactor
# (see Codex-God-thoth/research/ichor-consolidation-spec/report.md §1a).
# When ichor_score.compute_score() becomes the canonical path, this
# dict gets folded into the unified TYPE_PRIORITY table there.
TYPE_IMPORTANCE: Dict[str, int] = {
    "blocker":     70,   # active obstacle — high retrieval weight
    "commitment":  60,   # followed-up items
    "decision":    55,   # rationale + outcomes
    "correction":  50,   # "I was wrong about X" — high trust signal
    "insight":     50,   # synthesized learnings
    "preference":  45,   # user prefs — moderate
    "follow_up":   45,   # open items
    "fact":        40,   # verified facts
    "reference":   35,   # links, citations
}

# Default trust (0-100) seeded at Tier A insert time. Tier A doesn't
# have access/confirm signals so trust starts at 50 (neutral); the
# daily maintenance + forge cycles move it based on user behavior.
DEFAULT_TRUST: int = 50


def _ensure_gods_path() -> None:
    """Add ~/pantheon/pantheon-core/ to sys.path so GraphClient is importable."""
    gods_path = str(Path.home() / "pantheon" / "pantheon-core")
    if gods_path not in sys.path:
        sys.path.insert(0, gods_path)


class TierAExtractor:
    """Zero-LLM regex extraction engine. Fires on compaction events.

    Extracts decisions, commitments, facts, preferences, corrections,
    insights, blockers, references, and follow-ups from conversation text.
    """

    def __init__(self, db: Optional[IchorDB] = None, db_path: str = ""):
        """Initialize with optional existing IchorDB connection.

        Args:
            db: Existing IchorDB instance. If None, creates one.
            db_path: Path to ichor.db. Defaults to ~/.hermes/ichor.db.
        """
        if db is not None:
            self.db = db
        else:
            path = db_path or ICHOR_DB_PATH
            self.db = IchorDB(db_path=path)
        self.db.connect()

    # ── Core extraction ──────────────────────────────────────────────────

    def extract_from_text(
        self,
        text: str,
        session_id: str,
        god_name: str = "",
        speaker: str = "",
    ) -> List[Dict]:
        """Extract events from a single text segment.

        Args:
            text: Raw conversation text to scan.
            session_id: Current session identifier.
            god_name: Name of the god processing this text.
            speaker: 'user' or 'assistant' — affects confidence baseline.

        Returns:
            List of event dicts with confidence >= CONFIDENCE_FLOOR.
        """
        if not text or not text.strip():
            return []

        results: List[Dict] = []
        seen: Dict[Tuple[str, str], Dict] = {}  # (event_type, subject) -> event

        # User messages get higher baseline confidence
        baseline = 0.9 if speaker.lower() in ("user", "human", "") else 0.6

        for event_type in ALL_TYPES:
            patterns = PATTERNS.get(event_type, [])
            meta = EVENT_TYPE_META.get(event_type, {})
            type_baseline = meta.get("baseline_confidence", 0.7)

            for pattern in patterns:
                for match in pattern.finditer(text):
                    self._process_match(
                        match=match,
                        event_type=event_type,
                        text=text,
                        baseline=baseline,
                        type_baseline=type_baseline,
                        speaker=speaker,
                        session_id=session_id,
                        god_name=god_name,
                        results=results,
                        seen=seen,
                    )

        return results

    def _process_match(
        self,
        match: re.Match,
        event_type: str,
        text: str,
        baseline: float,
        type_baseline: float,
        speaker: str,
        session_id: str,
        god_name: str,
        results: List[Dict],
        seen: Dict,
    ) -> None:
        """Process a single regex match into an event if it passes confidence."""
        matched_text = match.group(0).strip()

        # Calculate confidence
        confidence = (baseline + type_baseline) / 2

        # Bonus for user-originated exact-ish matches
        if speaker.lower() in ("user", "human", ""):
            confidence += 0.05

        # Penalty for very short matches (likely noise)
        if len(matched_text) < 6:
            confidence -= 0.15

        confidence = max(0.1, min(round(confidence, 2), 1.0))

        if confidence < CONFIDENCE_FLOOR:
            return

        # Extract surrounding context
        context = _extract_context(text, match.start(), match.end())

        # Extract subject noun phrase before the match
        subject = _extract_subject(text, match.start(), match.end())

        # Dedup: same (event_type, subject) gets merged with confidence boost
        dedup_key = (event_type, subject.lower() if subject else matched_text.lower())
        if dedup_key in seen:
            existing = seen[dedup_key]
            existing["confidence"] = min(existing["confidence"] + 0.05, 1.0)
            existing["occurrences"] = existing.get("occurrences", 1) + 1
            return

        event = {
            "event_type": event_type,
            "subject": subject or matched_text,
            "predicate": event_type,
            "object": matched_text,
            "confidence": confidence,
            "raw_text": context[:300],
            "speaker": speaker,
            "session_id": session_id,
            "god_name": god_name,
            "occurrences": 1,
        }
        seen[dedup_key] = event
        results.append(event)

    # ── Segment-level extraction ─────────────────────────────────────────

    def extract_from_segment(
        self,
        user_msg: str,
        assistant_msg: str,
        session_id: str,
        god_name: str = "",
    ) -> List[Dict]:
        """Extract from a user+assistant exchange pair.

        User messages get higher baseline confidence.
        """
        results: List[Dict] = []
        seen: Dict = {}

        # User messages
        for ev in self.extract_from_text(
            user_msg, session_id, god_name, speaker="user"
        ):
            key = (ev["event_type"], ev["subject"].lower())
            if key not in seen:
                seen[key] = ev
                results.append(ev)

        # Assistant messages
        for ev in self.extract_from_text(
            assistant_msg, session_id, god_name, speaker="assistant"
        ):
            key = (ev["event_type"], ev["subject"].lower())
            if key not in seen:
                seen[key] = ev
                results.append(ev)

        return results

    # ── P4d: Post-extraction merge and reclassify ────────────────────────

    def _merge_adjacent_events(self, events: List[Dict]) -> List[Dict]:
        """Merge same-type events from the same session whose raw_text overlaps.

        When a large text blob produces many small events of the same type
        (e.g., 200+ blocker fragments from one code review), adjacent fragments
        with overlapping raw_text windows are merged into a single event.

        Strategy:
          1. Group events by (event_type, session_id).
          2. Sort each group by fingerprint (middle 40 chars of raw_text) so
             overlapping fragments sort near each other.
          3. Walk sorted list with a sliding window (±WINDOW_SIZE neighbors);
             merge pairs whose raw_text similarity (difflib ratio) exceeds
             ADJACENT_MERGE_THRESHOLD.
          4. Merge each connected component into a single event.

        Returns:
            Deduplicated list with overlapping fragments collapsed.
        """
        if len(events) <= 1:
            return events

        # Sort key: middle portion of raw_text as a position proxy.
        # Overlapping windows share their middle sections even when
        # the ends differ, so this groups fragments correctly.
        def _fingerprint(raw: str) -> str:
            if len(raw) < 40:
                return raw
            mid = len(raw) // 2
            return raw[mid - 20 : mid + 20]

        # Group by (event_type, session_id)
        groups: Dict[Tuple[str, str], List[Dict]] = {}
        for ev in events:
            key = (ev.get("event_type", ""), ev.get("session_id", ""))
            groups.setdefault(key, []).append(ev)

        merged: List[Dict] = []
        for group in groups.values():
            n = len(group)
            if n <= 1:
                merged.extend(group)
                continue

            # Sort by fingerprint so overlapping fragments cluster together
            group.sort(key=lambda e: _fingerprint(e.get("raw_text", "")))

            # Union-find for connected components
            parent = list(range(n))

            def find(x: int) -> int:
                while parent[x] != x:
                    parent[x] = parent[parent[x]]
                    x = parent[x]
                return x

            def union(a: int, b: int) -> None:
                ra, rb = find(a), find(b)
                if ra != rb:
                    parent[rb] = ra

            # Sliding window: only compare within WINDOW_SIZE neighbors
            # after sorting by fingerprint. Overlapping fragments cluster
            # tightly; distant fragments won't overlap.
            WINDOW_SIZE = 15
            for i in range(n):
                raw_i = group[i].get("raw_text", "")
                if not raw_i:
                    continue
                limit = min(n, i + WINDOW_SIZE + 1)
                for j in range(i + 1, limit):
                    raw_j = group[j].get("raw_text", "")
                    if not raw_j:
                        continue
                    ratio = difflib.SequenceMatcher(None, raw_i, raw_j).ratio()
                    if ratio >= ADJACENT_MERGE_THRESHOLD:
                        union(i, j)

            # Collect components
            components: Dict[int, List[Dict]] = {}
            for i, ev in enumerate(group):
                root = find(i)
                components.setdefault(root, []).append(ev)

            # Merge each component
            for comp in components.values():
                if len(comp) == 1:
                    merged.append(comp[0])
                else:
                    result = comp[0]
                    for other in comp[1:]:
                        result = self._merge_two_events(result, other)
                    merged.append(result)

        return merged

    @staticmethod
    def _merge_two_events(a: Dict, b: Dict) -> Dict:
        """Merge two events of the same type into one combined event.

        - raw_text: longer of the two keeps more context.
        - subject: longer of the two is more descriptive.
        - confidence: average of the two.
        - occurrences: sum.
        """
        raw_a = a.get("raw_text", "")
        raw_b = b.get("raw_text", "")
        subj_a = a.get("subject", "")
        subj_b = b.get("subject", "")

        return {
            "event_type": a["event_type"],
            "subject": subj_a if len(subj_a) >= len(subj_b) else subj_b,
            "predicate": a.get("predicate", b.get("predicate", "")),
            "object": (raw_a if len(raw_a) >= len(raw_b) else raw_b)[:300],
            "confidence": round(
                (a.get("confidence", 0.5) + b.get("confidence", 0.5)) / 2, 2
            ),
            "raw_text": (raw_a if len(raw_a) >= len(raw_b) else raw_b)[:300],
            "speaker": a.get("speaker", b.get("speaker", "")),
            "session_id": a.get("session_id", b.get("session_id", "")),
            "god_name": a.get("god_name", b.get("god_name", "")),
            "occurrences": a.get("occurrences", 1) + b.get("occurrences", 1),
        }

    def _downgrade_noisy_blockers(self, events: List[Dict]) -> List[Dict]:
        """Reclassify low-confidence blockers as follow_up in large batches.

        When a single session produces a large batch of events (≥
        BATCH_SIZE_RECLASSIFY), low-confidence (0.50-0.65) blocker events
        whose raw_text contains more task-oriented language than gating/blocking
        language are reclassified as follow_up.

        This prevents noise from overwhelming the subconscious engine when
        one large document (code review, build plan, etc.) generates many
        regex matches that look like errors but are actually task descriptions.

        Returns:
            Events list with some blocker→follow_up reclassifications applied.
        """
        if len(events) < BATCH_SIZE_RECLASSIFY:
            return events

        reclassified = 0
        for ev in events:
            if ev.get("event_type") != "blocker":
                continue
            confidence = ev.get("confidence", 1.0)
            if confidence > 0.65:
                continue  # High-confidence blockers are kept

            raw_text = (ev.get("raw_text") or "").lower()

            # Count task-oriented vs blocking language in the raw_text
            task_score = sum(1 for w in _TASK_WORDS if w.lower() in raw_text)
            block_score = sum(1 for w in _BLOCK_WORDS if w.lower() in raw_text)

            # Reclassify if task language dominates
            if task_score > block_score:
                ev["event_type"] = "follow_up"
                ev["predicate"] = "follow_up"
                reclassified += 1

        if reclassified:
            logger.debug(
                "P4d reclassify: %d blockers → follow_up (batch size %d)",
                reclassified, len(events),
            )

        return events

    def _shadow_jev_admission(
        self,
        events: List[Dict],
        session_id: str,
        god_name: str,
    ) -> None:
        """Phase-1 shadow gate: record Jev's admission verdict next to the regex one.

        Measurement only. The regex verdict is attached to each event as
        ``_jev_regex_drop`` before the call and stripped afterwards, so the shadow
        log can compute disagreement without any change to what gets stored.
        Enable with JEV_GATE=1; a disabled gate costs one env lookup.
        """
        try:
            from lib import jev_shadow  # noqa: PLC0415 - keep import cost off the disabled path
        except Exception:
            return
        if not events or not jev_shadow.enabled():
            return
        for ev in events:
            ev["_jev_regex_drop"] = bool(
                ev.get("event_type") == "blocker"
                and _is_junk_blocker(ev.get("raw_text", ""))
            )
        try:
            jev_shadow.shadow_admission(
                events, session_id=session_id, god_name=god_name, source="tier_a"
            )
        finally:
            for ev in events:
                ev.pop("_jev_regex_drop", None)

    def _drop_junk_blockers(self, events: List[Dict]) -> List[Dict]:
        """Drop blocker events whose raw_text is a code/tool fragment.

        Complements _downgrade_noisy_blockers: that one reclassifies
        low-confidence *prose* that is really a task; this one removes
        non-prose fragments that are not blockers of any kind.
        """
        kept: List[Dict] = []
        dropped = 0
        for ev in events:
            if ev.get("event_type") == "blocker" and _is_junk_blocker(ev.get("raw_text", "")):
                dropped += 1
                continue
            kept.append(ev)
        if dropped:
            logger.debug("junk-blocker filter: dropped %d fragment(s)", dropped)
        return kept

    def _drop_fragment_events(self, events: List[Dict]) -> List[Dict]:
        """Drop events whose subject name is transcript debris, any type.

        The junk-blocker filter only guards `blocker`; the same line-slice
        subjects (`# 401 buried`, ``venv` ``, `{"output": ...`, one-char
        tokens) leak through follow_up / reference / commitment just as
        well and outrank real memories in recall.
        """
        kept: List[Dict] = []
        dropped = 0
        for ev in events:
            subject = (ev.get("subject") or "").strip()
            event_type = str(ev.get("event_type") or "")
            if is_low_value_name(subject, event_type):
                dropped += 1
                continue
            kept.append(ev)
        if dropped:
            logger.debug("fragment-name filter: dropped %d fragment(s)", dropped)
        return kept

    # ── Store extraction results ─────────────────────────────────────────

    def extract_and_store(
        self,
        text: str,
        session_id: str,
        god_name: str = "",
        speaker: str = "",
    ) -> int:
        """Extract from text + insert into ichor_events table.

        Args:
            text: Conversation text to scan.
            session_id: Current session identifier.
            god_name: Name of the god.
            speaker: 'user' or 'assistant'.

        Returns:
            Number of events stored.
        """
        if _is_system_session(session_id):
            return 0
        events = self.extract_from_text(text, session_id, god_name, speaker)

        # P4d: post-extraction cleanup (merge adjacent fragments + reclassify)
        events = self._merge_adjacent_events(events)
        events = self._downgrade_noisy_blockers(events)
        self._shadow_jev_admission(events, session_id, god_name)
        events = self._drop_junk_blockers(events)
        # Fragment-name gate: drop transcript debris subjects (code lines,
        # markdown headers, one-char tokens) for every event type, so warm
        # memory stops filling with non-entities.
        events = self._drop_fragment_events(events)

        return self._store_events(events, session_id, god_name)

    def extract_and_store_segment(
        self,
        user_msg: str,
        assistant_msg: str,
        session_id: str,
        god_name: str = "",
    ) -> int:
        """Extract from user+assistant exchange + store in ichor_events.

        Returns:
            Number of events stored.
        """
        if _is_system_session(session_id):
            return 0
        events = self.extract_from_segment(
            user_msg, assistant_msg, session_id, god_name
        )

        # P4d: post-extraction cleanup
        events = self._merge_adjacent_events(events)
        events = self._downgrade_noisy_blockers(events)
        self._shadow_jev_admission(events, session_id, god_name)
        events = self._drop_junk_blockers(events)
        # Fragment-name gate: same filter as extract_and_store, applied to
        # the user+assistant segment path.
        events = self._drop_fragment_events(events)

        return self._store_events(events, session_id, god_name)

    def _store_events(
        self,
        events: List[Dict],
        session_id: str,
        god_name: str = "",
    ) -> int:
        """Store a list of extracted events in the database and upsert to WARM.

        P4b: writes to BOTH ichor_events (legacy, kept for back-compat) AND
        cold_events (new 5-tier schema, the canonical home going forward).
        """
        count = 0
        deduped = 0
        for ev in events:
            try:
                _raw_for_hash = ev.get("raw_text", "") or ""
                _dup_id = _find_duplicate_id(self.db, _content_hash(_raw_for_hash))
                if _dup_id is not None:
                    # Identical content already stored inside the window. Keep
                    # one canonical row: nudge its score/timestamp instead of
                    # writing a duplicate. Safe for the FTS index because
                    # ichor_events_au is column-filtered, so a non-text update
                    # no longer rewrites the document.
                    try:
                        conn_bump = self.db.connect()
                        conn_bump.execute(
                            "UPDATE ichor_events SET importance = MIN(100, importance + 1), "
                            "last_access = datetime('now') WHERE id = ?",
                            (_dup_id,),
                        )
                        conn_bump.commit()
                    except Exception as bump_exc:  # noqa: BLE001
                        logger.debug("dedupe score bump failed (non-fatal): %s", bump_exc)
                    deduped += 1
                    continue
                self.db.insert_event(
                    session_id=session_id,
                    event_type=ev["event_type"],
                    subject=ev["subject"],
                    predicate=ev.get("predicate", ev["event_type"]),
                    object=ev.get("object", ""),
                    confidence=ev["confidence"],
                    source="tier_a",
                    raw_text=ev.get("raw_text", ""),
                    god_name=god_name or ev.get("god_name", ""),
                )
                count += 1

                # P4b: also write to cold_events (the canonical v2 table)
                try:
                    conn = self.db.connect()
                    # B1: derive brief + outline from raw_text (heuristic, L0/L1)
                    _raw = ev.get("raw_text", "") or ""
                    _brief, _outline = auto_generate_tiers(_raw)
                    cur = conn.execute(
                        """INSERT INTO cold_events
                               (event_type, category, name, confidence, importance,
                                trust, raw_text, brief, outline, speaker, session_id, god_name,
                                direction, peer_god, created_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))""",
                        (
                            ev["event_type"],
                            ev["event_type"],  # category = event_type for now
                            ev.get("subject", ""),
                            ev.get("confidence", 0.5),
                            # Q3 (msg_20260612_073307_marvin): seed importance
                            # by event_type at insert time. Replaces the
                            # previous 50.0 default + "P0b's seed handles
                            # it later" TODO that was never wired.
                            float(TYPE_IMPORTANCE.get(ev["event_type"], 50)),
                            float(DEFAULT_TRUST),  # neutral; cycles move it
                            _raw,
                            _brief,
                            _outline,
                            ev.get("speaker", ""),
                            session_id,
                            god_name or ev.get("god_name", ""),
                            "unknown",
                            "",
                        ),
                    )
                    # P4b: also keep memory_fts in sync (no triggers on cold_events)
                    try:
                        conn.execute(
                            """INSERT INTO memory_fts (rowid, content, category, name, event_type)
                               VALUES (?, ?, ?, ?, ?)""",
                            (
                                cur.lastrowid,
                                ev.get("raw_text", ""),
                                ev["event_type"],
                                ev.get("subject", ""),
                                ev["event_type"],
                            ),
                        )
                    except Exception as fts_exc:
                        logger.debug("memory_fts insert failed (non-fatal): %s", fts_exc)
                except Exception as cold_exc:
                    logger.debug("cold_events insert failed (non-fatal): %s", cold_exc)

            except Exception as e:
                logger.warning("Failed to store event: %s", e)

        # Upsert extracted entities into warm_entities (P4b: replaces graph sync)
        try:
            warm_count = self._upsert_to_warm(events, session_id, god_name)
            if warm_count:
                logger.debug(
                    "WARM upsert: %d entities written for session %s",
                    warm_count, session_id[:8],
                )
        except Exception as e:
            logger.debug("WARM upsert failed (non-fatal): %s", e)

        return count

    # ── WARM upsert (replaces graph sync, P4b) ───────────────────────

    def _upsert_to_warm(
        self,
        events: List[Dict],
        session_id: str,
        god_name: str = "",
    ) -> int:
        """Upsert extracted entities into the warm_entities table.

        For each unique subject in the extracted events:
          1. INSERT into warm_entities with UNIQUE(category, name) — Rule 43
          2. ON CONFLICT, bump importance by +2 and update trust

        Returns the number of rows upserted.
        """
        try:
            conn = self.db.connect()
        except Exception:
            return 0

        count = 0
        seen: Set[str] = set()

        for ev in events:
            subject = (ev.get("subject") or "").strip()
            confidence = ev.get("confidence", 0.0)
            event_type = ev.get("event_type", "event")
            object_text = (ev.get("object") or "").strip()
            predicate = (ev.get("predicate") or "").strip()
            if not subject or confidence < CONFIDENCE_FLOOR:
                continue
            # Second gate (defence in depth): never let a fragment name reach
            # warm_entities, even when a caller passes events straight to this
            # method without going through _drop_fragment_events(). The guard
            # rejects leading punctuation, embedded backticks/newlines and
            # code signatures such as `{"output": ...}` or `12|`.
            if is_low_value_name(subject, event_type):
                logger.debug("fragment-name filter: skipped warm upsert for %r", subject[:40])
                continue
            key = subject.lower()
            if key in seen:
                continue
            seen.add(key)

            related_to = None
            if session_id:
                related_to = f"session:{session_id[:20]}"
            if god_name:
                related_to = (related_to + "," if related_to else "") + f"god:{god_name}"

            value = (predicate + " " + object_text).strip() if object_text else subject

            try:
                # B1: brief = value (it IS the essence of the entity),
                # outline = value capped at 500 chars
                _b, _o = auto_generate_tiers(value)
                conn.execute(
                    """INSERT INTO warm_entities
                           (category, name, value, importance, trust, maturity,
                            related_to, brief, outline, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                       ON CONFLICT(category, name) DO UPDATE SET
                           value = CASE WHEN excluded.trust > warm_entities.trust
                                        THEN excluded.value
                                        ELSE warm_entities.value END,
                           importance = MIN(100, warm_entities.importance + 2),
                           trust = CASE WHEN excluded.trust > warm_entities.trust
                                        THEN MIN(100, warm_entities.trust + 2)
                                        ELSE MAX(0, warm_entities.trust - 1) END,
                           related_to = COALESCE(warm_entities.related_to, excluded.related_to),
                           brief = excluded.brief,
                           outline = excluded.outline,
                           updated_at = datetime('now')""",
                    (event_type, subject, value[:200], 50.0, confidence * 100,
                     "validated", related_to, _b, _o)
                )
                count += 1
            except Exception as exc:
                logger.debug("WARM upsert failed for '%s': %s", subject, exc)

        if count:
            try:
                conn.commit()
            except Exception:
                pass

        return count

    # ── Close ────────────────────────────────────────────────────────────

    def close(self) -> None:
        """Close the database connection."""
        self.db.close()


# ── Helper functions ───────────────────────────────────────────────────


def _raw_texts_overlap(a: str, b: str, min_ngram: int = 8) -> bool:
    """Check whether two raw_text windows overlap in the source text.

    Extracts all N-grams from the shorter text and checks whether any
    appear in the longer text.  The N-gram size adapts to text length:
      - Texts < 50 chars: n=8  (catches partial overlaps)
      - Texts 50-120 chars: n=12
      - Texts >= 120 chars: n=16 (longer windows need larger match)

    Overlapping sliding windows from the same source text always share
    at least one contiguous substring, so N-gram containment is an
    excellent proxy for overlap.  Using Python's native (C-level) `in`
    substring search against a set of unique N-grams is dramatically
    faster than difflib for large batches.

    Returns True if the texts share an N-gram of sufficient length.
    """
    if not a or not b:
        return False
    shorter = a if len(a) < len(b) else b
    longer = b if len(a) < len(b) else a

    # Adaptive N-gram size: larger for longer texts to avoid false positives
    # from short common phrases (e.g., "the test", "should be")
    ngram = min_ngram
    if len(shorter) >= 120:
        ngram = 16
    elif len(shorter) >= 50:
        ngram = 12

    ngram = min(ngram, len(shorter))
    if ngram < 4:
        return shorter in longer

    # Build a set of unique N-grams from the shorter text (dedup)
    ngrams = {shorter[i:i + ngram] for i in range(len(shorter) - ngram + 1)}
    # Check each N-gram against the longer text — Python's `in` is
    # implemented in C with Two-Way/BMH substring search.
    return any(ng in longer for ng in ngrams)


# Extra span each way when snapping a match's context outward to a sentence
# boundary. Bounded so a long unpunctuated blob (tool output, code) still
# falls back to the plain +/-80 window instead of swallowing the whole turn.
_CONTEXT_SNAP = 60


def _extract_context(text: str, match_start: int, match_end: int) -> str:
    """Extract surrounding context, snapped outward to sentence boundaries.

    A raw +/-80 window sliced mid-word and mid-clause, so stored blockers
    read as fragments ("Those are independent"). Snap outward to the nearest
    sentence boundary within _CONTEXT_SNAP chars; if none is near (code,
    tool output), keep the plain window - the junk-blocker filter drops
    those cases.
    """
    start = max(0, match_start - 80)
    end = min(len(text), match_end + 80)

    lower = max(0, start - _CONTEXT_SNAP)
    for i in range(start, lower - 1, -1):
        if text[i] in ".!?\n":
            start = i + 1
            break

    upper = min(len(text), end + _CONTEXT_SNAP)
    for i in range(end, upper):
        if text[i] in ".!?\n":
            end = i + 1
            break

    return text[start:end].strip()


def _extract_subject(text: str, match_start: int, match_end: int) -> str:
    """Extract the likely subject noun phrase before the match.

    Walks backward from the match to find the subject of the sentence.
    """
    before = text[:match_start].strip()
    if not before:
        return ""

    # Find last sentence boundary before the match
    sentence_breaks = [i for i, c in enumerate(before) if c in ".!?"]
    if sentence_breaks:
        before = before[sentence_breaks[-1] + 1 :].strip()

    # Take last 3-5 meaningful words as subject context
    words = before.split()
    if len(words) > 5:
        words = words[-5:]

    # Filter out stop words at the end
    stop_words = {
        "the", "a", "an", "to", "for", "of", "in", "on", "at",
        "is", "was", "are", "were", "be", "been", "being",
        "have", "has", "had", "do", "does", "did",
        "will", "would", "could", "should", "may", "might",
        "and", "or", "but", "if", "so", "then", "that",
        "this", "it", "we", "i", "you", "they", "he", "she",
    }
    while words and words[-1].lower() in stop_words:
        words = words[:-1]

    if words:
        return " ".join(words)
    return ""


def create_extractor(db_path: str = "") -> TierAExtractor:
    """Convenience factory for creating a TierAExtractor."""
    return TierAExtractor(db_path=db_path)
