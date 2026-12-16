"""
IchorMemoryProvider — merges pantheon-shared-facts + Ichor into one MemoryProvider.

Provides:
- prefetch(): Tiered retrieval from 4 backends (FTS5, ChromaDB, Graph, Events)
- sync_turn(): Tier A extraction + event storage per turn
- on_pre_compress: Regex extraction from messages about to be compressed
  (absorbed from pantheon-shared-facts)
- on_memory_write: Mirror memory tool writes to ichor_events + digest entries
  (absorbed from pantheon-shared-facts)
- on_delegation: Capture subagent task+result as ichor_events
- on_session_end: Bulk Tier A extraction + session summary
- on_turn_start: Cadence counters, periodic maintenance
- system_prompt_block(): Inject shared context decisions
- get_tool_schemas(): Expose ichor_store, ichor_retrieve, ichor_forget
- handle_tool_call(): Dispatch tool calls
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from agent.memory_provider import MemoryProvider

from .shared_facts import (
    _context_file,
    _decisions_dir,
    _ensure_dirs,
    _get_user_id,
    extract_key_sentences,
    guess_domain,
    save_decision,
    score_priority,
)

# P1d: unified scoring override (priority → importance)
def _ensure_pantheon_path_for_scoring() -> None:
    import sys
    pl = str(Path.home() / "pantheon")
    if pl not in sys.path:
        sys.path.insert(0, pl)

try:
    _ensure_pantheon_path_for_scoring()
    from lib.ichor_score import priority_to_importance  # type: ignore
except Exception as _e:  # pragma: no cover
    priority_to_importance = None  # type: ignore
    logger.debug("priority_to_importance import failed (non-fatal): %s", _e)

logger = logging.getLogger("ichor-memory-provider")

# ── Paths ──────────────────────────────────────────────────────────────
_HERMES_HOME = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes"))
_SHARED_HERMES = Path.home() / ".hermes"
_PANTHEON_SHARED = Path.home() / "pantheon" / "shared"
_PANTHEON_LIB = Path.home() / "pantheon"
_ICHOR_DB = _SHARED_HERMES / "ichor.db"
_CHROMA_DIR = _SHARED_HERMES / "pantheon" / "chroma"
_GRAPH_DB = _SHARED_HERMES / "pantheon" / "graph.db"

# Stop words for entity extraction in prefetch T3
_STOP_WORDS: set = {
    "the", "a", "an", "to", "for", "of", "in", "on", "at",
    "is", "was", "are", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did",
    "will", "would", "could", "should", "may", "might",
    "and", "or", "but", "if", "so", "then", "that",
    "this", "it", "we", "i", "you", "they", "he", "she",
    "with", "from", "as", "by", "not", "no",
    # Interrogatives / discourse markers.  These are capitalised at the start
    # of a sentence, so without them every question contributed junk anchors
    # ("What", "How", "Who", "Tell") to the T3 graph walk.  Added 2026-09-17.
    "what", "how", "who", "whom", "when", "where", "why", "which", "whose",
    "tell", "please", "let", "lets", "hi", "hello", "hey", "thanks", "ok",
    "okay", "yes", "sure", "maybe", "well", "also", "just", "here", "there",
    "about", "into", "over", "under", "again", "still", "much", "many",
    "some", "any", "all", "one", "two", "now", "today", "tomorrow",
}

def _display_form_rank(text: str) -> int:
    """How canonical a spelling looks: Mixed > lower > UPPER.

    The alias table stores every casing of the same name ('konan', 'Konan',
    'KONAN'). Anchors are surfaced in the injected context, so the fallback
    should report the readable spelling rather than whichever row SQLite
    happened to return first.
    """
    if text[:1].isupper() and not text.isupper():
        return 2
    if text.islower():
        return 1
    return 0


def _remember_name(names: Dict[str, str], text: str) -> None:
    """Keep the best-cased spelling for a lowercase name key."""
    key = text.lower()
    current = names.get(key)
    if current is None or _display_form_rank(text) > _display_form_rank(current):
        names[key] = text


def _known_entity_names() -> Dict[str, str]:
    """lowercase name/alias -> canonical display form, cached for a few minutes.

    Backs the T3 lowercase fallback. Read-only and bounded: ~1.4k aliases plus
    the active entity names. Any failure returns the previous map (or {}) --
    the fallback then contributes nothing, which is exactly the pre-fix
    behaviour, so a broken lookup can never break a turn.
    """
    cached = _KNOWN_NAMES_CACHE
    now = time.time()
    if cached["map"] and (now - cached["built_at"]) < _KNOWN_NAMES_TTL_SECONDS:
        return cached["map"]

    names: Dict[str, str] = {}
    try:
        conn = sqlite3.connect(str(_ICHOR_DB))
        try:
            for (alias,) in conn.execute("SELECT alias FROM entity_aliases"):
                text = str(alias or "").strip()
                if len(text) >= _KNOWN_NAME_MIN_LEN:
                    _remember_name(names, text)
            for (name,) in conn.execute(
                "SELECT name FROM entities "
                "WHERE status = 'active' AND name IS NOT NULL"
            ):
                text = str(name or "").strip()
                if len(text) >= _KNOWN_NAME_MIN_LEN:
                    _remember_name(names, text)
        finally:
            conn.close()
    except Exception as e:
        logger.debug("T3 known-name map build failed (non-fatal): %s", e)
        return cached["map"] or {}

    cached["map"] = names
    cached["built_at"] = now
    return names


# ── T3 (graph tier) tuning — added 2026-09-17 with Fix A ────────────────
# The per-turn hot path walks a bounded, index-backed BFS so a dense hub
# (konan owns 1,033 live edges) can never stall a turn.
_T3_MIN_CONFIDENCE = 0.5
_T3_MAX_NODES = 40
_T3_MAX_EDGES = 80
_T3_FANOUT = 25
_T3_TIMEOUT_MS = 400
_T3_MAX_RESULTS = 12
_T3_MAX_ENTITIES = 8
_T3_MAX_START_ENTITIES = 4
# Same-name sibling facets walked per candidate name. Entity fragmentation is
# structural here (merges only fold same-type rows), so one anchor id per name
# hides most of the graph: 6 active 'thoth' rows, 11 'pantheon', 6 'mercer'.
_T3_MAX_FACETS = 3
# Memo for the T3 alias->id lookup.  Caches misses too: a miss is the
# expensive case, not the cheap one.
_T3_RESOLVE_CACHE_MAX = 256
# T0 prefetch cache: bounded so a long-lived gateway cannot accumulate entries,
# and keyed on content tokens rather than the raw query string (see _cache_key).
_T0_CACHE_MAX = 512

# ── T3 lowercase fallback (audit item 7, 2026-09-21) ────────────────────
# `_extract_named_entities` is a capitalisation heuristic, and chat is typed
# lowercase: "how does ichor handle memory for konan?" returned 0 entities and
# therefore never walked the graph at all, while the same sentence capitalised
# returned 12 rows. T3 was dead for the way people actually type -- the tier
# reported "12" in every health report because the probe used a capitalised
# string.
#
# The fallback below matches the query against names the graph ALREADY KNOWS
# (`entity_aliases` -- the same table `_resolve_entity_id` consults -- plus
# active `entities.name`) instead of guessing at case. An unknown lowercase word
# still yields nothing, so this cannot invent anchors. It runs ONLY when the
# case-sensitive passes produced no entities, which keeps the capitalised path
# byte-identical by construction.
_KNOWN_NAMES_TTL_SECONDS = 300
_KNOWN_NAMES_CACHE: dict = {"built_at": 0.0, "map": {}}
_KNOWN_NAME_MIN_LEN = 3
_KNOWN_NAME_MAX_MATCHES = 64   # bound the scan on a pathological query
_CACHE_STOPWORDS = frozenset(
    "the a an and or of to in for on with is are was were be been being it its "
    "this that these those i you he she they we my your our their at by from as "
    "not no do does did can could should would will just about into over than "
    "then there here what which who whom when where why how all any both each "
    "few more most other some such only own same so too very s t don now".split()
)

# ── Fix B: reinforcement-on-traverse ──────────────────────────────────
# Each surfaced edge moves this fraction of the remaining distance to 1.0.
# 0.25 => a zeroed edge reaches ~0.68 after four real recalls, which puts
# it back inside the decay window instead of staying a permanent zero.
_REINFORCE_ALPHA = 0.25
_REINFORCE_MAX_PER_TURN = 12

# Capitalised token/phrase extraction (not NER — a heuristic).
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'\u2019\-]*")
_POSSESSIVE_RE = re.compile(r"\bmy\s+([A-Za-z][A-Za-z\-]*)", re.IGNORECASE)
_KONAN_POSSESSIVE_RE = re.compile(
    r"\bkonan(?:'|\u2019)s\s+([A-Za-z][A-Za-z\-]*)", re.IGNORECASE
)

# Relation nouns the possessive pass understands.
_RELATION_NOUNS = (
    "brother", "sister", "father", "mother", "son", "daughter", "wife",
    "husband", "partner", "girlfriend", "boyfriend", "ex-wife", "manager",
    "colleague", "co-founder", "coworker", "co-worker", "boss", "friend",
)

# relation noun -> tuple(person aliases). Built once per process from the
# person_roots tree; never raises.
_RELATION_PHRASE_TABLE: Optional[Dict[str, tuple]] = None


def _relationship_section(body: str) -> str:
    """Return the body of the `## Relationship` section, or ''."""
    lines = body.splitlines()
    out: List[str] = []
    inside = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("## "):
            if inside:
                break
            inside = stripped.lower().lstrip("# ").strip() == "relationship"
            continue
        if inside:
            out.append(line)
    return "\n".join(out)


def _load_relation_phrase_table() -> Dict[str, tuple]:
    """Build relation-noun -> person-alias map from the person_roots tree.

    Only the ``## Relationship`` section of ``RELATIONSHIP_TO_KONAN.md`` is
    scanned.  That matters: "Fia is Sammy's mother" appears under
    ``## What Konan has said``, and scanning the whole document would map
    ``mother`` -> Fia.  The dedicated section says "Girlfriend / partner".
    """
    global _RELATION_PHRASE_TABLE
    if _RELATION_PHRASE_TABLE is not None:
        return _RELATION_PHRASE_TABLE

    table: Dict[str, List[str]] = {}
    # Home-relative so a client install reads its own Athenaeum, not the operator's.
    root = Path.home() / "athenaeum" / "Codex-User" / "relationships"
    try:
        folders = sorted(
            p for p in root.iterdir() if p.is_dir() and not p.name.startswith("_")
        )
    except OSError as e:
        logger.debug("person_roots scan skipped (non-fatal): %s", e)
        _RELATION_PHRASE_TABLE = {}
        return _RELATION_PHRASE_TABLE

    for folder in folders:
        doc = folder / "RELATIONSHIP_TO_KONAN.md"
        if not doc.is_file():
            continue
        try:
            body = doc.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        section = _relationship_section(body)
        if not section:
            continue
        low = section.lower()
        for noun in _RELATION_NOUNS:
            if re.search(r"\b" + re.escape(noun) + r"\b", low):
                table.setdefault(noun, []).append(folder.name)

    _RELATION_PHRASE_TABLE = {k: tuple(v) for k, v in table.items()}
    return _RELATION_PHRASE_TABLE


def _ensure_pantheon_path() -> None:
    """Add ~/pantheon/ to sys.path for Ichor imports."""
    if str(_PANTHEON_LIB) not in sys.path:
        sys.path.insert(0, str(_PANTHEON_LIB))


# ═══════════════════════════════════════════════════════════════════════
# IchorMemoryProvider
# ═══════════════════════════════════════════════════════════════════════


class IchorMemoryProvider(MemoryProvider):
    """Unified memory provider with tiered retrieval, extraction, and sharing."""

    def __init__(self) -> None:
        _ensure_pantheon_path()
        self._session_id: str = ""
        self._god_name: str = ""
        self._turn_counter: int = 0
        self._cadence: dict = {
            "full_recall": 3,     # Every 3 turns: T2+T3+T4
            "fast_recall": 1,     # Every turn: T0+T1
            "extract_every": 1,   # Every turn: Tier A extraction
            "synthesis": 10,      # Every 10 turns: LLM synthesis
        }
        self._cache: dict = {}    # T0 query cache (content-token keyed)
        self._cache_hits: int = 0
        self._cache_misses: int = 0
        self._cache_invalidations: int = 0
        self._entity_id_cache: dict = {}  # T3 alias->id memo (incl. misses)
        self._entity_facet_cache: dict = {}  # T3 name->[canonical, siblings] memo
        self._extractor = None    # Lazy-loaded TierAExtractor
        self._scorer = None       # Lazy-loaded HybridScorer

        # ── Shared-facts state (absorbed) ──
        _decisions_dir().parent.mkdir(parents=True, exist_ok=True)
        _decisions_dir().mkdir(parents=True, exist_ok=True)
        logger.info("IchorMemoryProvider initialized (user=%s)", _get_user_id())

    # ──────────────────────────────────────────────────────────────────
    # Phase 0 (Ichor consolidation spec — Thoth 2026-06-08):
    # Wire lib.ichor_memory_score into the provider lifecycle. Three
    # integration points consume these helpers:
    #   prefetch()        -> self._apply_score("access", ids) on retrieval
    #   sync_turn()       -> self._apply_score("seed",  ids) on extraction
    #   on_memory_write() -> self._apply_score("confirm", ids) on save
    #
    # All score operations are best-effort. A failure in the score
    # side-effect (DB locked, module import fail, etc.) must NEVER break
    # the memory system itself. Errors are logged at debug level and
    # swallowed. The base import is done lazily inside _apply_score()
    # to avoid a hard dependency on the score module at import time.
    # ──────────────────────────────────────────────────────────────────
    _TYPE_IMPORTANCE = {
        # Default importance by event type. Mirrors the table that will
        # live in lib/ichor_score.py in Phase 1; duplicated here to keep
        # P0 free of the P1 dependency. Keep in sync.
        "blocker": 70, "commitment": 60, "decision": 55,
        "correction": 50, "insight": 50, "preference": 45,
        "follow_up": 45, "fact": 40, "reference": 35,
    }

    def _apply_score(self, action: str, event_ids) -> None:
        """Dispatch to lib.ichor_memory_score for access/confirm/seed.

        action="access"  -> on_access() boosts importance on each event
                            (called from prefetch on every retrieval)
        action="confirm" -> on_confirm() boosts trust on each event
                            (called from on_memory_write on agent saves)
        action="seed"    -> set importance from TYPE_IMPORTANCE for
                            events still at the schema default (50.0),
                            which are freshly-inserted Tier A events.
                            Already-customized events are left alone so
                            we don\'t clobber confirm-boosted values.
        """
        if not event_ids:
            return
        try:
            from lib.ichor_memory_score import (
                on_access, on_confirm, ensure_schema, get_db_connection,
            )  # type: ignore[import-untyped]
            # _ICHOR_DB is the shared ichor.db (paths fixed at module top)
            conn = get_db_connection(str(_ICHOR_DB))
            try:
                ensure_schema(conn)
                ids = [int(e) for e in event_ids]
                if action == "access":
                    for eid in ids:
                        on_access(conn, eid)
                elif action == "confirm":
                    for eid in ids:
                        on_confirm(conn, eid)
                elif action == "seed":
                    placeholders = ",".join("?" * len(ids))
                    rows = conn.execute(
                        f"SELECT id, event_type FROM ichor_events "
                        f"WHERE id IN ({placeholders}) AND importance = 50.0",
                        ids,
                    ).fetchall()
                    for r in rows:
                        imp = self._TYPE_IMPORTANCE.get(
                            r["event_type"] or "", 50
                        )
                        conn.execute(
                            "UPDATE ichor_events SET importance = ? WHERE id = ?",
                            (imp, r["id"]),
                        )
                    conn.commit()
            finally:
                conn.close()
        except Exception as e:
            logger.debug(
                "ichor_memory_score %s failed (non-fatal): %s", action, e
            )

    @staticmethod
    def _result_event_ids(results) -> list:
        """Extract ichor_event row ids from prefetch result dicts.

        Prefetch result ids are formatted as \'fts5:<id>\', \'chroma:<id>\',
        \'graph:<id>\', etc. The row id is the trailing integer after the
        last \':\'. Returns a list of ints, dropping anything that doesn\'t
        parse cleanly.
        """
        ids = []
        for r in results or []:
            rid = r.get("id", "")
            if not rid:
                continue
            try:
                eid = int(rid.rsplit(":", 1)[-1])
                ids.append(eid)
            except (ValueError, IndexError):
                continue
        return ids

    @property
    def name(self) -> str:
        return "ichor"

    def is_available(self) -> bool:
        """Always available — local filesystem + SQLite."""
        return True

    # ── Lifecycle hooks ─────────────────────────────────────────────

    def initialize(self, session_id: str, **kwargs) -> None:
        """Set up per-session state."""
        self._session_id = session_id
        self._turn_counter = 0
        self._god_name = kwargs.get("agent_identity", "")
        # Read cadence config if available
        config = kwargs.get("config", {})
        ichor_config = config.get("memory", {}).get("ichor", {})
        cadence = ichor_config.get("cadence", {})
        if cadence:
            self._cadence.update(cadence)
        logger.debug("Ichor initialize session=%s god=%s", session_id[:8], self._god_name)

    def shutdown(self) -> None:
        """Clean shutdown — close extractor's DB connection."""
        if self._extractor is not None:
            try:
                self._extractor.close()
            except Exception:
                pass
            self._extractor = None
        self._cache.clear()

    # ── Tiered retrieval ────────────────────────────────────────────

    def prefetch(self, query: str, *, session_id: str = "", cross_god: bool = False) -> str:
        """Tiered retrieval before each turn.

        T0: Query cache — free, always runs first
        T1: FTS5 keyword — cheap, runs every turn
        T2: ChromaDB semantic — runs per cadence or when T1 is low-confidence
        T3: Graph walk — runs per cadence when named entities detected
        T4: LLM reflect — runs only on SYNTHESIS cadence

        Args:
            query: The user message to find relevant context for.
            session_id: Optional session ID override.
            cross_god: If True, include peer→peer observations. Default False
                       (keeps them filtered out for privacy/safety).

        Returns formatted context block, or empty string if nothing relevant.
        """
        if not query or not query.strip():
            return ""

        t_recall_start = time.time()
        is_full = (self._turn_counter % self._cadence["full_recall"] == 0)

        # ── T0: Query cache ──
        cache_key = self._cache_key(query)
        if cache_key in self._cache:
            cached = self._cache[cache_key]
            if cached.get("confidence", 0) >= 0.9:
                self._cache_hits += 1
                return cached["text"]  # Perfect hit, skip everything
        self._cache_misses += 1

        # ── T1: FTS5 keyword (always) ──
        t1_results = self._query_fts5(query, limit=5)
        t1_confidence = max((r.get("score", 0) for r in t1_results), default=0)

        all_results = list(t1_results)

        # ── OOD gate — NON-TERMINAL since 2026-09-17 (Fix E) ──
        # This used to return empty context the moment T1 was empty or scored
        # below 0.3, so T2/T3/T4 never ran in exactly the case they exist for:
        # the question is phrased differently from the stored text.  A weak T1
        # now only suppresses the T1-only early exit below; the remaining tiers
        # still get their chance and the fused result decides what to inject.
        t1_is_strong = bool(t1_results) and t1_confidence >= 0.3

        # If T1 is definitive, stop here
        if t1_is_strong and t1_confidence >= 0.8 and not is_full:
            # Filter out peer→peer unless cross_god
            if not cross_god:
                t1_results = [r for r in t1_results if r.get("direction") != "peer→peer"]
            if t1_results:
                return self._format_context(t1_results)
            return self._format_empty_context()

        # ── T2: warm entity lookup (was: ChromaDB semantic) ──
        # The slot kept its cadence, not its dead backend: `_query_chroma` has
        # returned [] since P4a while its docstring claimed replacement by a
        # "WARM entity lookup" that was never written. T2 now runs that lookup
        # over `warm_entities` (FTS5-indexed, quality-gated).
        if is_full or t1_confidence < 0.6:
            t2_results = self._query_warm(query, limit=5)
            all_results.extend(t2_results)

        # ── T3: Graph walk ──
        if entities := self._extract_named_entities(query):
            t3_results = self._query_graph(entities, depth=2)
            all_results.extend(t3_results)

        # ── T4: LLM reflect ──
        t4_text = ""
        if is_full and self._turn_counter % self._cadence["synthesis"] == 0:
            t4_text = self._llm_synthesize(query, all_results)

        # Privacy: peer→peer observations stay filtered unless cross_god, on
        # EVERY path.  With the gate non-terminal they can now arrive via a
        # weak-T1 turn, not only via the T1-only early exit above.
        if not cross_god:
            all_results = [
                r for r in all_results if r.get("direction") != "peer→peer"
            ]

        # Fuse + cache
        fused = self._fuse_results(all_results)

        # Fix B: only the entries that actually reach the injected context
        # count as a recall.  _format_context caps at 5, so reinforce that
        # same head of the list -- otherwise a fetched-then-dropped walk
        # would inflate edges that were never seen.
        self._reinforce_edges(fused[:5])
        if len(self._cache) >= _T0_CACHE_MAX:
            # bound memory in a process that lives for weeks: drop the oldest
            oldest = min(self._cache.items(),
                         key=lambda kv: kv[1].get("timestamp", 0))[0]
            del self._cache[oldest]
        self._cache[cache_key] = {
            "text": self._format_context(fused) + ("\n" + t4_text if t4_text else ""),
            "confidence": max((r.get("score", 0) for r in fused), default=0),
            "timestamp": time.time(),
        }

        # Phase 0 (Ichor consolidation): boost importance on every event
        # that the user is about to see. Frequently-retrieved events are
        # more important than never-retrieved ones, which the daily
        # decay cycle preserves over time. on_access() increments
        # importance by IMPORTANCE_ACCESS_BOOST and stamps last_access.
        self._apply_score("access", self._result_event_ids(all_results))

        # Telemetry on the full-recall cadence only: enough to measure recall
        # quality and latency over time, without a row per turn.
        if is_full:
            self._log_recall(query, fused, t_recall_start, cross_god)

        return self._cache[cache_key]["text"]

    def sync_turn(self, user_content: str, assistant_content: str, *, session_id: str = "") -> None:
        """Extract events from completed turn via Tier A regex engine."""
        if not user_content and not assistant_content:
            return

        sid = session_id or self._session_id
        if not sid:
            return

        try:
            extractor = self._get_extractor()
            count = extractor.extract_and_store_segment(
                user_msg=user_content or "",
                assistant_msg=assistant_content or "",
                session_id=sid,
                god_name=self._god_name,
            )
            if count:
                logger.debug("Tier A extracted %d events from turn", count)
                # New memory landed: drop cached prefetches so the next turn
                # sees it immediately rather than after the 5-minute TTL.
                self._invalidate_cache(reason="turn write")
        except Exception as e:
            logger.debug("Tier A extraction failed (non-fatal): %s", e)

        # Phase 0 (Ichor consolidation): seed importance for the events
        # Tier A just inserted. Tier A returns a count, not ids, so we
        # query for the most-recent events in this session and let
        # _apply_score("seed") handle the importance mapping.
        # Best-effort; never break the turn on a score side-effect.
        try:
            from lib.ichor_db import IchorDB  # type: ignore[import-untyped]
            # _ICHOR_DB is the shared ichor.db (paths fixed at module top)
            db = IchorDB(db_path=str(_ICHOR_DB))
            db.connect()
            try:
                recent = db.query_by_session(sid)
            finally:
                db.close()
            recent_ids = [
                e["id"] for e in (recent or [])
                if e.get("importance", 50.0) == 50.0
            ][:20]  # cap
            if recent_ids:
                self._apply_score("seed", recent_ids)
        except Exception as e:
            logger.debug("ichor seed after sync_turn failed (non-fatal): %s", e)

    # ── Optional hooks ──────────────────────────────────────────────

    def on_turn_start(self, turn_number: int, message: str, **kwargs) -> None:
        """Increment turn counter, flush stale cache entries."""
        self._turn_counter = turn_number

        # Flush cache entries older than 5 minutes
        now = time.time()
        stale_keys = [
            k for k, v in self._cache.items()
            if now - v.get("timestamp", 0) > 300
        ]
        for k in stale_keys:
            del self._cache[k]

        # Report effectiveness periodically so the hit rate is observable
        # instead of assumed (the old cache had no counters at all).
        if turn_number and turn_number % 50 == 0:
            stats = self.cache_stats()
            logger.info("T0 cache: hits=%d misses=%d hit_rate=%.2f entries=%d "
                        "invalidations=%d", stats["hits"], stats["misses"],
                        stats["hit_rate"], stats["entries"],
                        stats["invalidations"])

    def on_pre_compress(self, messages: List[Dict[str, Any]]) -> str:
        """Extract decisions/facts from messages about to be compressed.

        Absorbed from pantheon-shared-facts plugin. Uses the same regex
        priority scoring, domain classification, and Jaccard dedup.

        Instead of just saving to decisions/ folder, ALSO runs Tier A
        extraction on the same messages for structured event storage.

        Returns empty string (we don't modify compression summary).
        """
        if not messages:
            return ""

        saved_count = 0
        extractor = self._get_extractor()

        for msg in messages:
            role = msg.get("role", "")
            content = msg.get("content", "")

            if not isinstance(content, str) or not content.strip():
                continue
            if role not in ("user", "assistant"):
                continue

            # ── Shared-facts decision extraction ──
            priority = score_priority(content)
            if priority >= 4:
                domain = guess_domain(content)
                tags = [role, domain]
                decision_text = extract_key_sentences(content, priority)
                if decision_text:
                    filepath = save_decision(
                        content=decision_text,
                        priority=priority,
                        domain=domain,
                        tags=tags,
                        source="compression",
                    )
                    if filepath:
                        saved_count += 1

            # ── Tier A structured extraction (P1d) ──
            # _ICHOR_DB is the shared ichor.db (paths fixed at module top)
            stored = 0
            try:
                import sqlite3
                from lib.ichor_tier_a import TierAExtractor  # type: ignore
                shared_ext = TierAExtractor(db_path=str(_ICHOR_DB))
                stored = shared_ext.extract_and_store(
                    text=content,
                    session_id=self._session_id,
                    god_name=self._god_name,
                    speaker=role,
                )
            except Exception as _tier_err:
                logger.debug("P1d shared Tier A store failed (non-fatal): %s", _tier_err)
                stored = 0

            # P1d: priority → importance override on the just-stored events.
            # If the message scored priority ≥ 4, override the seeded
            # TYPE_IMPORTANCE default with the priority-derived value.
            if stored and priority >= 4 and priority_to_importance is not None:
                try:
                    target_imp = priority_to_importance(priority)
                    with sqlite3.connect(str(_ICHOR_DB), timeout=5) as conn:
                        cur = conn.execute(
                            "SELECT id FROM ichor_events "
                            "WHERE session_id = ? AND god_name = ? "
                            "ORDER BY id DESC LIMIT ?",
                            (self._session_id, self._god_name, stored),
                        )
                        ids = [r[0] for r in cur.fetchall()]
                        if ids:
                            placeholders = ",".join("?" for _ in ids)
                            conn.execute(
                                f"UPDATE ichor_events SET importance = ? "
                                f"WHERE id IN ({placeholders})",
                                [target_imp, *ids],
                            )
                            conn.commit()
                            logger.debug(
                                "P1d override: %d events set to importance=%d "
                                "(priority=%d, session=%s)",
                                len(ids), target_imp, priority,
                                self._session_id[:8] if self._session_id else "?",
                            )
                except Exception as _ovr_err:
                    logger.debug("P1d priority override failed (non-fatal): %s", _ovr_err)

        if saved_count:
            logger.info("Saved %d decisions from pre-compress (%d msgs)", saved_count, len(messages))

        return ""  # Don't modify compression summary

    def on_memory_write(
        self,
        action: str,
        target: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Capture explicit memory tool writes as ichor_events + digest entries.

        Absorbed from pantheon-shared-facts. Routes through MemoryTrait.store()
        for forge/digest integration.
        """
        if not content or not content.strip():
            return

        priority = score_priority(content)
        if priority < 5:
            return

        domain = guess_domain(content)

        # Store as ichor_event with explicit direction
        try:
            from lib.ichor_hybrid import MemoryTrait  # type: ignore[import-untyped]
            trait = MemoryTrait()
            direction = metadata.get("write_origin", "agent") if metadata else "agent"

            trait.store(
                namespace="pantheon",
                key=f"mem-{int(time.time())}",
                content=content[:500],
                category="digest_entry" if action == "add" else "correction",
                session_id=self._session_id,
                god_name=self._god_name,
                metadata={
                    "direction": direction,
                    "action": action,
                    "domain": domain,
                },
            )
        except Exception as e:
            logger.debug("Memory write mirror failed (non-fatal): %s", e)

        # Phase 0 (Ichor consolidation): an explicit agent memory write
        # is a confirm signal. Boost trust on the stored event by
        # querying for the just-stored event (content prefix + recency)
        # and calling on_confirm() on its row id. Best-effort.
        try:
            from lib.ichor_db import IchorDB  # type: ignore[import-untyped]
            # _ICHOR_DB is the shared ichor.db (paths fixed at module top)
            db = IchorDB(db_path=str(_ICHOR_DB))
            db.connect()
            try:
                head = content[:80]
                # Use parameter binding; the head may contain % or _
                # which are LIKE wildcards, so escape them.
                head_escaped = (
                    head.replace("\\", "\\\\")
                        .replace("%", "\\%")
                        .replace("_", "\\_")
                )
                rows = db._conn.execute(
                    "SELECT id FROM ichor_events "
                    "WHERE raw_text LIKE ? ESCAPE '\\' "
                    "ORDER BY id DESC LIMIT 1",
                    (head_escaped + "%",),
                ).fetchall()
            finally:
                db.close()
            if rows:
                self._apply_score("confirm", [rows[0]["id"]])
        except Exception as e:
            logger.debug("ichor confirm after memory write failed (non-fatal): %s", e)

    def on_delegation(self, task: str, result: str, *,
                      child_session_id: str = "", **kwargs) -> None:
        """Capture subagent delegation as an ichor_event.

        When a god delegates to another god, this captures:
        - What task was delegated (subject)
        - What result came back (object)
        - Direction = agent→god
        - Peer god = target of delegation

        This enables cross-god observation sharing.
        """
        if not task:
            return

        try:
            from lib.ichor_hybrid import MemoryTrait  # type: ignore[import-untyped]
            trait = MemoryTrait()

            # Extract target god from task if available
            target_god = kwargs.get("target_god", "unknown")

            trait.store(
                namespace="pantheon",
                key=f"deleg-{int(time.time())}",
                content=f"Task: {task[:300]}\nResult: {result[:200] if result else '(no result)'}",
                category="insight",
                session_id=self._session_id,
                god_name=self._god_name,
                metadata={
                    "direction": "agent→god",
                    "peer_god": target_god,
                    "child_session_id": child_session_id,
                },
            )
        except Exception as e:
            logger.debug("Delegation capture failed (non-fatal): %s", e)

    def on_session_end(self, messages: List[Dict[str, Any]]) -> None:
        """Bulk Tier A extraction on the full session at end.

        Processes the entire conversation for events that individual
        turn-by-turn extraction might miss (multi-turn patterns,
        resolved decisions, commitments that materialized over time).
        """
        if not messages:
            return

        extractor = self._get_extractor()
        combined_text = ""

        for msg in messages:
            content = msg.get("content", "")
            if isinstance(content, str) and content.strip():
                combined_text += content + "\n"

        if not combined_text.strip():
            return

        try:
            count = extractor.extract_and_store(
                text=combined_text,
                session_id=self._session_id,
                god_name=self._god_name,
                speaker="assistant",  # Bulk pass, lower confidence baseline
            )

            # Generate a session summary event
            try:
                from lib.ichor_hybrid import MemoryTrait  # type: ignore[import-untyped]
                trait = MemoryTrait()
                trait.store(
                    namespace="pantheon",
                    key=f"session-end-{int(time.time())}",
                    content=f"Session {self._session_id[:8]} ended with {len(messages)} messages. "
                            f"Tier A extracted {count} events.",
                    category="insight",
                    session_id=self._session_id,
                    god_name=self._god_name,
                    metadata={"event": "session_end", "message_count": len(messages)},
                )
            except Exception:
                pass

            logger.info("Session-end extraction: %d events from %d messages", count, len(messages))
        except Exception as e:
            logger.debug("Session-end extraction failed: %s", e)

    def on_session_switch(
        self,
        new_session_id: str,
        *,
        parent_session_id: str = "",
        reset: bool = False,
        **kwargs,
    ) -> None:
        """Handle session ID rotation.

        Updates internal session_id to the new one. On reset, also clears
        the turn counter and cache.
        """
        self._session_id = new_session_id
        if reset:
            self._turn_counter = 0
            self._cache.clear()
        logger.debug("Ichor session switch: %s (reset=%s)", new_session_id[:8], reset)

    def system_prompt_block(self) -> str:
        """Inject shared context into system prompt.

        Reads CONTEXT_{user_id}.md (regenerated by 15-min cron).
        Same logic as pantheon-shared-facts.
        """
        ctx_path = _context_file()
        if not ctx_path.exists():
            ctx_path = _PANTHEON_SHARED / "CONTEXT.md"
        if not ctx_path.exists():
            return ""
        try:
            return ctx_path.read_text().strip()
        except OSError:
            return ""

    # ── Tool schemas ────────────────────────────────────────────────

    def get_tool_schemas(self) -> List[Dict[str, Any]]:
        """Expose ichor memory tools to the agent."""
        return [
            {
                "name": "ichor_store",
                "description": "Store a memory entry in Ichor's fused memory system. "
                              "Auto-routes to correct backend based on category.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "key": {"type": "string", "description": "Unique key for the entry"},
                        "content": {"type": "string", "description": "Content to store"},
                        "category": {
                            "type": "string",
                            "enum": ["fact", "preference", "decision", "commitment",
                                    "insight", "blocker", "follow_up", "correction", "reference"],
                            "default": "fact",
                        },
                    },
                    "required": ["key", "content"],
                },
            },
            {
                "name": "ichor_retrieve",
                "description": "Query all memory backends with fused scoring. "
                              "Auto-selects tier based on query complexity.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Search query"},
                        "limit": {"type": "integer", "default": 5},
                        "backends": {
                            "type": "string",
                            "default": "fts5,chroma,graph,events",
                            "description": "Comma-separated backend list",
                        },
                    },
                    "required": ["query"],
                },
            },
            {
                "name": "ichor_forget",
                "description": "Delete a memory entry from all backends by key.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "key": {"type": "string", "description": "Key of entry to delete"},
                    },
                    "required": ["key"],
                },
            },
        ]

    def handle_tool_call(self, tool_name: str, args: Dict[str, Any], **kwargs) -> str:
        """Dispatch tool calls to Ichor backends."""
        from lib.ichor_hybrid import MemoryTrait  # type: ignore[import-untyped]

        trait = MemoryTrait()

        if tool_name == "ichor_store":
            result = trait.store(
                namespace="pantheon",
                key=args["key"],
                content=args.get("content", ""),
                category=args.get("category", "fact"),
                session_id=self._session_id,
                god_name=self._god_name,
            )
            return json.dumps(result)

        elif tool_name == "ichor_retrieve":
            backends = [b.strip() for b in args.get("backends", "fts5,chroma,graph,events").split(",")]
            result = trait.retrieve(
                query=args["query"],
                limit=args.get("limit", 5),
                backends=backends,
            )
            return json.dumps(result)

        elif tool_name == "ichor_forget":
            result = trait.forget(namespace="pantheon", key=args["key"])
            return json.dumps(result)

        return json.dumps({"error": f"Unknown tool: {tool_name}", "success": False})

    # ── Internal query methods for prefetch tiering ─────────────────

    def _query_fts5(self, query: str, limit: int = 5) -> List[Dict]:
        """T1: FTS5 keyword search on P4 memory_fts (mirrors cold_events)."""
        try:
            import sqlite3
            # FTS5 syntax: hyphens/dots/colons are column-op tokens.
            # Sanitize by quoting each whitespace-separated token with double-quotes
            # and ANDing them. e.g. "p4-step-411" -> \"p4-step-411\".
            import re
            tokens = re.findall(r"[A-Za-z0-9_]+", query)
            if not tokens:
                return []

            # ------------------------------------------------------------------
            # Stop-word filter BEFORE the AND — the reason T1 returned 0 for
            # any real sentence.
            #
            # FTS5 receives every token ANDed together, so a natural-language
            # question could never match anything: "How does Ichor handle
            # memory for Konan?" was sent as
            #     "How" AND "does" AND "Ichor" AND "handle" AND "memory"
            #     AND "for" AND "Konan"
            # and no stored row contains all seven. Measured 2026-09-20 against
            # the same index: natural-language form -> 0 hits, "ichor memory" ->
            # 5 hits.
            #
            # `_STOP_WORDS` has existed since 2026-09-17 (added for the T3 entity
            # pass) but was never applied to T1, so the tier stayed narrow while
            # looking healthy.
            #
            # Fallback: when the query is ENTIRELY stop words, keep the raw token
            # list. Those queries behaved a particular way before this change and
            # there is no better token set to fall back to -- silently turning
            # them into a no-op would be a new defect, not a fix.
            # ------------------------------------------------------------------
            content_tokens = [t for t in tokens if t.lower() not in _STOP_WORDS]
            if content_tokens:
                tokens = content_tokens

            sanitized = " ".join(f'"{t}"' for t in tokens)

            conn = sqlite3.connect(str(_ICHOR_DB))
            conn.row_factory = sqlite3.Row
            sql = """
                SELECT
                    ce.id            AS id,
                    ce.event_type    AS event_type,
                    ce.category      AS category,
                    ce.name          AS name,
                    ce.confidence    AS confidence,
                    ce.importance    AS importance,
                    ce.raw_text      AS raw_text,
                    ce.session_id    AS session_id,
                    ce.god_name      AS god_name,
                    ce.direction     AS direction,
                    ce.peer_god      AS peer_god,
                    fts.rank         AS fts_rank
                FROM memory_fts fts
                JOIN cold_events ce ON ce.rowid = fts.rowid
                WHERE memory_fts MATCH ?
                ORDER BY fts.rank
                LIMIT ?
                """
            # Pass 1 — AND (every token must co-occur). Precision first.
            rows = [dict(r) for r in conn.execute(sql, (sanitized, limit)).fetchall()]

            # Pass 2 — relaxed OR, only when the AND pass found nothing.
            #
            # FTS5's implicit AND means a real sentence matched nothing at all:
            # "How does Ichor handle memory for Konan?" reduces to
            # ichor AND handle AND memory AND konan, and ZERO rows in
            # memory_fts contain all four (measured 2026-09-20: ichor+memory 1506,
            # ichor+konan 2749, all four 0). A tier that is precise-but-empty is
            # worse than useless here: T1 is the always-on tier.
            #
            # bm25 ranking does the ranking work, so the OR pass returns the rows
            # that overlap the most tokens first.
            relaxed = False
            if not rows and len(tokens) > 1:
                relaxed = True
                expr = " OR ".join(f'"{t}"' for t in tokens)
                rows = [dict(r) for r in conn.execute(sql, (expr, limit)).fetchall()]
            conn.close()

            # FTS5 rank is negative (lower = better); convert to 0..1 score
            if not rows:
                return []
            min_rank = min(r["fts_rank"] for r in rows)
            max_rank = max(r["fts_rank"] for r in rows)
            span = (max_rank - min_rank) or 1.0
            results = []
            for r in rows:
                # Normalize: best (most negative) -> 1.0, worst -> 0.0
                score = round((max_rank - r["fts_rank"]) / span, 3)
                entry = {
                    "id": f"fts5:{r['id']}",
                    "score": score,
                    "backend": "fts5",
                    "type": r.get("event_type", ""),
                    "title": r.get("name", ""),
                    "snippet": (r.get("raw_text") or "")[:300],
                    "direction": r.get("direction", "unknown"),
                    "peer_god": r.get("peer_god", ""),
                }
                if relaxed:
                    # A relaxed row must never look like a confident T1 hit.
                    # Scores here are RELATIVE to this result set, so the best
                    # OR row would otherwise normalize to 1.0, satisfy
                    # prefetch()'s `confidence >= 0.8` test, and early-exit with
                    # only weak T1 evidence -- skipping the T2/T3 tiers that
                    # exist precisely for a re-worded question. Halved scores
                    # stay below both the 0.8 early-exit and the 0.6 "strong"
                    # threshold, while RRF fusion (rank-based) still lets these
                    # rows compete.
                    entry["score"] = round(score * 0.5, 3)
                    entry["match"] = "relaxed"
                results.append(entry)
            return results
        except Exception as e:
            logger.debug("FTS5 query failed: %s", e)
            return []

    def _query_chroma(self, query: str, limit: int = 5) -> List[Dict]:
        """T2: ChromaDB semantic search — REMOVED in P4a.

        ChromaBackend and _Embedder were deleted in P4a. Semantic search
        is replaced by FTS5 (memory_fts) + the WARM entity lookup in
        `_query_warm` (wired 2026-09-20). This shim is kept so any external
        caller of the old name degrades to [] instead of raising; prefetch()
        no longer calls it.
        """
        return []

    def _query_warm(self, query: str, limit: int = 5) -> List[Dict]:
        """T2: WARM entity lookup over `warm_entities` — the tier that never was.

        `warm_entities` is the Rule-43 "single source of truth per (category,
        name)" table (188,762 rows) and this docstring's predecessor claimed it
        replaced semantic search — but nothing ever read it, and it had no index
        beyond `category`/`importance`, so a lookup would have been a full-table
        scan.

        Now indexed (`warm_entities_fts`, external-content FTS5 + triggers) and
        quality-gated: 97.4% of the table is the naive extractor's echo
        (`blocker crash`, `commitment TODO`), and only ~3.9k rows are
        entity-shaped. Injecting the rest would present text fragments as
        knowledge. The gate lives in `WarmEntitiesBackend` so the scorer, the MCP
        tools and this tier all make the same decision.

        Best-effort: any failure returns [] and the turn continues.
        """
        try:
            _ensure_pantheon_path()
            from lib.ichor_hybrid import WarmEntitiesBackend  # type: ignore[import-untyped]
        except Exception as e:
            logger.debug("Warm tier import failed (non-fatal): %s", e)
            return []

        backend = getattr(self, "_warm_backend", None)
        if backend is None:
            try:
                backend = WarmEntitiesBackend()
            except Exception as e:
                logger.debug("Warm tier init failed (non-fatal): %s", e)
                return []
            self._warm_backend = backend

        try:
            hits = backend.search(query, limit=limit)
        except Exception as e:
            logger.debug("Warm tier query failed (non-fatal): %s", e)
            return []

        return [
            {
                "id": h.get("id", ""),
                "score": float(h.get("score", 0.0)),
                "backend": "warm",
                "type": h.get("type", ""),
                "title": h.get("title", ""),
                "snippet": h.get("snippet", ""),
                "direction": "unknown",
                "peer_god": "",
            }
            for h in hits
        ]

    def _query_graph(self, entities: List[str], depth: int = 2) -> List[Dict]:
        """T3: typed ER graph walk over the ichor.db entity graph.

        WIRED 2026-09-17 (Fix A).  This was a no-op shim (`return []`) whose
        docstring claimed replacement by a "WARM entity lookup" that was never
        written -- so the relational half of the retriever was structurally
        absent and prefetch() was FTS5-only.

        Each candidate name is anchored on its canonical entity id through
        `entity_resolve.resolve` (which consults `entity_aliases` first), then
        walked with `traversal.graph_query_by_id` -- the Phase-2 bounded,
        index-backed BFS -- rather than `traverse()`, whose recursive CTE joins
        on `source_id = ? OR target_id = ?` and has a documented timeout
        history on dense hubs (konan owns 1,033 live edges).

        Returns one entry per (neighbour, relation) edge in the same dict shape
        `all_results` already carries, so T4 synthesis is unchanged.
        """
        if not entities:
            return []

        try:
            _ensure_pantheon_path()
            from lib.ichor.entities import entity_resolve  # type: ignore[import-untyped]
            from lib.ichor.entities import traversal  # type: ignore[import-untyped]
        except Exception as e:
            logger.debug("T3 graph tier import failed (non-fatal): %s", e)
            return []

        try:
            conn = sqlite3.connect(str(_ICHOR_DB))
            conn.row_factory = sqlite3.Row
        except Exception as e:
            logger.debug("T3 graph tier db open failed (non-fatal): %s", e)
            return []

        results: List[Dict] = []
        seen: set = set()
        try:
            for name in entities[:_T3_MAX_START_ENTITIES]:
                # Fragment-aware anchoring: 1,854 lowercase names carry more
                # than one active entity (11 'pantheon' rows, 6 'thoth' rows,
                # ...). `_resolve_entity_id` answers with exactly ONE id, so
                # every edge hanging off a sibling facet was invisible to T3
                # for that query. Walk the canonical id plus its same-name
                # siblings, bounded by `_T3_MAX_FACETS`.
                for start_id in self._resolve_entity_facets(name):
                    if len(results) >= _T3_MAX_RESULTS:
                        break

                    try:
                        sub = traversal.graph_query_by_id(
                            conn,
                            int(start_id),
                            depth=depth,
                            min_confidence=_T3_MIN_CONFIDENCE,
                            max_nodes=_T3_MAX_NODES,
                            max_edges=_T3_MAX_EDGES,
                            fanout=_T3_FANOUT,
                            timeout_ms=_T3_TIMEOUT_MS,
                        )
                    except Exception as e:
                        logger.debug("T3 graph_query_by_id(%s) failed: %s", start_id, e)
                        continue

                    nodes = {n.get("id"): n for n in sub.get("nodes", [])}
                    anchor = nodes.get(int(start_id)) or {}
                    anchor_name = anchor.get("name") or name
                    described: Dict[int, str] = {}

                    for edge in sub.get("edges", []):
                        src, tgt = edge.get("source"), edge.get("target")
                        other_id = tgt if src == int(start_id) else src
                        if other_id is None or other_id == int(start_id):
                            continue
                        other = nodes.get(other_id)
                        if other is None:
                            continue

                        rel = edge.get("type") or "related_to"
                        key = (other_id, rel)
                        if key in seen:
                            continue
                        seen.add(key)

                        other_name = other.get("name") or f"id={other_id}"
                        snippet = (other.get("summary") or "").strip()
                        if not snippet:
                            # Fix D (zero-LLM half): 76% of entities have no summary,
                            # so describe the node from its own typed neighbourhood
                            # rather than emitting a content-free fallback.  Memoised
                            # per call -- at most _T3_MAX_RESULTS lookups.
                            if other_id not in described:
                                described[other_id] = self._neighborhood_descriptor(
                                    conn, other_id
                                )
                            snippet = described[other_id]
                        if not snippet:
                            snippet = (
                                f"{other.get('type', 'entity')} linked to "
                                f"{anchor_name} via '{rel}'"
                            )
                        results.append({
                            "id": f"graph:{other_id}:{rel}",
                            "score": float(edge.get("confidence") or 0.0),
                            "backend": "graph",
                            "type": other.get("type", ""),
                            "title": f"{anchor_name} --{rel}--> {other_name}",
                            "snippet": snippet[:300],
                            "direction": "unknown",
                            # Fix B: the exact row to reinforce if this hit
                            # survives fusion into the injected context.
                            "edge": {
                                "source": int(edge.get("source") or 0),
                                "target": int(edge.get("target") or 0),
                                "type": rel,
                            },
                        })
                        if len(results) >= _T3_MAX_RESULTS:
                            break
                    if len(results) >= _T3_MAX_RESULTS:
                        break
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001 — closing must never mask a result
                pass

        if results:
            logger.debug("T3 graph tier returned %d relational hits", len(results))
        return results
    def _extract_named_entities(self, text: str) -> List[str]:
        """Capitalised phrases for graph walking, plus a possessive pass.

        Not NER -- a capitalisation + stop-word heuristic.  Two defects fixed
        2026-09-17 (Fix A):

        1. The old sentence-position guard tested `len(candidates) == 0`, which
           is only true before the *first* candidate is appended.  Every
           capitalized token seen while the list was still empty was dropped,
           so for a typical short message the tier returned [] and T3 never
           ran.  Sentence-initial proper nouns are now kept; `_STOP_WORDS`
           does the filtering.
        2. There was no possessive/pronoun pass, so "my brother" or "my
           partner" never anchored on a person.  `_relation_phrase_entities`
           now maps them through the person_roots relationship sections.
        """
        tokens = _WORD_RE.findall(text or "")
        entities: List[str] = []

        # Multi-word capitalised runs first: "Konan Ross Rudolph".
        run: List[str] = []
        for tok in tokens:
            if tok[:1].isupper() and tok.lower() not in _STOP_WORDS:
                run.append(tok)
            else:
                if len(run) >= 2:
                    entities.append(" ".join(run))
                run = []
        if len(run) >= 2:
            entities.append(" ".join(run))

        # Single capitalised tokens, possessive suffix stripped
        # ("Konan's" -> "Konan").
        for tok in tokens:
            if not tok[:1].isupper() or tok.lower() in _STOP_WORDS:
                continue
            entities.append(re.sub(r"(?:'|\u2019)s$", "", tok))

        entities.extend(self._relation_phrase_entities(text))

        # Lowercase fallback (item 7). Gated on an EMPTY result so capitalised
        # input keeps its exact previous behaviour: this fix is additive by
        # construction, and the eval harness measures the delta on the
        # lowercase path only.
        if not entities:
            entities.extend(self._known_name_entities(tokens))

        out: List[str] = []
        seen: set = set()
        for cand in sorted(set(entities), key=len, reverse=True):
            cand = cand.strip()
            key = cand.lower()
            if not cand or key in seen:
                continue
            seen.add(key)
            out.append(cand)
        return out[:_T3_MAX_ENTITIES]

    def _known_name_entities(self, tokens: List[str]) -> List[str]:
        """Entities found by matching KNOWN graph names case-insensitively.

        Complements the capitalisation heuristic for lowercase input (see the
        T3 lowercase fallback note): "konan" is not recognisable by case, but it
        IS a name the graph knows. Longest match wins, so a full alias is
        preferred over its first token; the caller caps the list anyway.

        Evidence-based by design -- only names present in `entity_aliases` /
        `entities` can be returned, so a lowercase word that is not an entity
        contributes nothing.
        """
        if not tokens:
            return []
        known = _known_entity_names()
        if not known:
            return []

        lowered = [t.lower() for t in tokens]
        found: List[str] = []
        seen: set = set()
        consumed: set = set()   # token positions already covered by a match
        for size in (3, 2, 1):
            if size > len(lowered):
                continue
            for i in range(len(lowered) - size + 1):
                span = set(range(i, i + size))
                if span & consumed:
                    # "Kanban Board" already matched, so neither "kanban" nor
                    # "Board" is added again: sub-token repeats only inflate the
                    # graph fan-out with the same neighbourhood.
                    continue
                words = lowered[i:i + size]
                cand = " ".join(words)
                if len(cand) < _KNOWN_NAME_MIN_LEN or cand in seen:
                    continue
                if all(w in _CACHE_STOPWORDS for w in words):
                    # 'about'/'what' exist as junk entities in the graph; a
                    # stopword is not an anchor, however it is spelled.
                    continue
                canonical = known.get(cand)
                if canonical is None:
                    continue
                seen.add(cand)
                consumed |= span
                found.append(canonical)
                if len(found) >= _KNOWN_NAME_MAX_MATCHES:
                    return found
        return found

    def _relation_phrase_entities(self, text: str) -> List[str]:
        """Resolve possessive relation phrases ("my brother") to people.

        Absence of this pass is why "my brother" / "my partner" never reached
        the graph tier even when the edge existed.  Unknown relations and
        unmatched people are skipped silently -- this is best-effort.
        """
        if not text:
            return []
        relations = {m.group(1).lower() for m in _POSSESSIVE_RE.finditer(text)}
        relations.update(
            m.group(1).lower() for m in _KONAN_POSSESSIVE_RE.finditer(text)
        )
        if not relations:
            return []
        table = _load_relation_phrase_table()
        found: List[str] = []
        for rel in relations:
            found.extend(table.get(rel, ()))
        return found
    def _neighborhood_descriptor(self, conn, entity_id: int) -> str:
        """Compact structural one-liner for an entity that has no summary.

        Fix D, zero-LLM half.  14,093 of 18,427 entities carry an empty
        `summary`, so a graph hit on one of them rendered as a content-free
        "<type> linked to <anchor> via '<rel>'".  This reads the entity's
        immediate typed neighbourhood -- its own top relations and the names of
        what sits on the other end -- so the injected context says something
        about the node, not just about the hop.

        Reads only.  It deliberately does NOT write `summary`: a semantic
        backfill needs to be able to distinguish "never summarised" from
        "summarised", and derived text in that column would destroy the signal.

        Returns "" when the entity has no qualifying edges.
        """
        try:
            rows = conn.execute(
                "SELECT r.type_id AS rel, "
                "       CASE WHEN r.source_id = ? THEN r.target_id "
                "            ELSE r.source_id END AS other "
                "FROM relationships r "
                "WHERE (r.source_id = ? OR r.target_id = ?) "
                "  AND r.provisional = 0 "
                "  AND r.confidence >= ? "
                "  AND (r.valid_to IS NULL OR r.valid_to > datetime('now')) "
                "ORDER BY r.confidence DESC, r.weight DESC "
                "LIMIT 40",
                (entity_id, entity_id, entity_id, _T3_MIN_CONFIDENCE),
            ).fetchall()
            if not rows:
                return ""

            other_ids = list({r["other"] for r in rows if r["other"]})
            if not other_ids:
                return ""
            placeholders = ",".join("?" * len(other_ids))
            names = {
                r["id"]: r["name"]
                for r in conn.execute(
                    f"SELECT id, name FROM entities WHERE id IN ({placeholders})",
                    other_ids,
                )
            }

            parts: List[str] = []
            seen_rels: set = set()
            for r in rows:
                rel = r["rel"]
                if rel in seen_rels:
                    continue
                seen_rels.add(rel)
                target = names.get(r["other"])
                if target:
                    parts.append(f"{rel} {target}")
                if len(parts) == 3:
                    break
            if not parts:
                return ""
            return "linked via " + "; ".join(parts)
        except Exception as e:
            logger.debug("neighbourhood descriptor failed for %s: %s", entity_id, e)
            return ""

    def _reinforce_edges(self, entries: List[Dict]) -> int:
        """Fix B: move surfaced edges' `weight` toward 1.0.  Returns rows touched.

        Decay is otherwise a one-way door.  `dream.py` halves `weight` every 7
        days (archive threshold 0.1, so ~23 days to zero), `_relationships_to_decay`
        selects `WHERE weight > 0` -- so a zeroed edge is never revisited -- and
        nothing in the codebase restores weight.  26,952 of 27,096 edges had
        reached 0.0 and become permanently invisible to any weight-filtered query.

        An edge that keeps being recalled should not decay out of existence.
        Reinforcement uses an exponential approach to 1.0
        (`w += (1 - w) * _REINFORCE_ALPHA`) so it is self-limiting and can never
        overshoot.  Provenance is marked `traverse_reinforced` so reinforced
        edges stay countable and auditable against the decay selector.

        Best-effort: a failure here must never break a turn.
        """
        triples = []
        for entry in entries or []:
            if entry.get("backend") != "graph":
                continue
            edge = entry.get("edge") or {}
            src, tgt, rel = edge.get("source"), edge.get("target"), edge.get("type")
            if not src or not tgt or not rel:
                continue
            triples.append((src, tgt, rel))
        if not triples:
            return 0

        touched = 0
        try:
            conn = sqlite3.connect(str(_ICHOR_DB))
            try:
                for src, tgt, rel in triples[:_REINFORCE_MAX_PER_TURN]:
                    cur = conn.execute(
                        "UPDATE relationships "
                        "   SET weight = weight + (1.0 - weight) * ?, "
                        "       provenance = 'traverse_reinforced', "
                        "       updated_at = datetime('now') "
                        " WHERE source_id = ? AND target_id = ? AND type_id = ? "
                        "   AND weight < 1.0",
                        (_REINFORCE_ALPHA, src, tgt, rel),
                    )
                    touched += cur.rowcount
                conn.commit()
            finally:
                conn.close()
            if touched:
                logger.debug("Fix B: reinforced %d edge(s)", touched)
        except Exception as e:
            logger.debug("Fix B reinforcement failed (non-fatal): %s", e)
        return touched

    def _resolve_entity_facets(self, name: str) -> List[int]:
        """Canonical id for `name`, plus its same-name active sibling facets.

        Entity fragmentation is structural in this graph: 1,854 lowercase names
        hold more than one active row (11 'pantheon', 6 'thoth', 6 'mercer'),
        because merges only ever fold same-type rows and L2 extraction creates a
        new (name, type_id) pair for free. `_resolve_entity_id` returns one id,
        so a query anchored on "Thoth" reached one of six facets' edges.

        Returns the canonical id first (when one resolves), then the remaining
        active same-name rows ordered by id, capped at `_T3_MAX_FACETS`.
        Memoised including misses, exactly like `_resolve_entity_id`.
        """
        key = (name or "").strip().lower()
        if not key:
            return []
        sentinel = object()
        cached = self._entity_facet_cache.get(key, sentinel)
        if cached is not sentinel:
            return cached

        ids: List[int] = []
        canonical = self._resolve_entity_id(name)
        if canonical:
            ids.append(int(canonical))
        try:
            conn = sqlite3.connect(str(_ICHOR_DB))
            conn.row_factory = sqlite3.Row
            try:
                rows = conn.execute(
                    "SELECT id FROM entities WHERE LOWER(name) = ? AND status = 'active' "
                    "ORDER BY id",
                    (key,),
                ).fetchall()
            finally:
                conn.close()
            for r in rows:
                rid = int(r["id"])
                if rid not in ids:
                    ids.append(rid)
        except Exception as e:  # noqa: BLE001 -- facet lookup is an enhancement
            logger.debug("T3 facet lookup(%r) failed (non-fatal): %s", name, e)

        # Walk the densest facet first. The 12-slot result budget is global,
        # so a stub anchor walked first fills every slot with its own thin
        # neighbourhood -- or, when the stub has no edges at all, returns
        # nothing and the sibling facets are never reached. 152 of the alias
        # rows pruned on 2026-09-19 pointed at zero-edge anchors, so this is
        # not hypothetical. Degrees come from the indexed source_id/target_id
        # counts; the sort is stable, so ties keep canonical-first order.
        if len(ids) > 1:
            pool = ids[:8]
            try:
                conn = sqlite3.connect(str(_ICHOR_DB))
                try:
                    degrees = {}
                    for eid in pool:
                        degrees[int(eid)] = int(conn.execute(
                            "SELECT (SELECT COUNT(*) FROM relationships "
                            "         WHERE source_id = ? AND valid_to IS NULL) "
                            "     + (SELECT COUNT(*) FROM relationships "
                            "         WHERE target_id = ? AND valid_to IS NULL)",
                            (int(eid), int(eid)),
                        ).fetchone()[0])
                    ids = sorted(pool, key=lambda eid: -degrees.get(int(eid), 0))
                finally:
                    conn.close()
            except Exception as e:  # noqa: BLE001 -- ordering is an optimisation
                logger.debug("T3 facet ordering(%r) failed (non-fatal): %s", name, e)

        ids = ids[:_T3_MAX_FACETS]
        if len(self._entity_facet_cache) < _T3_RESOLVE_CACHE_MAX:
            self._entity_facet_cache[key] = ids
        return ids

    def _resolve_entity_id(self, name: str) -> Optional[int]:
        """Memoized, cheap alias -> canonical entity id for the T3 hot path.

        `entity_resolve.resolve()` is the full resolver, and it is correct -- but
        its last fallback scans EVERY active entity and `json.loads` each
        `aliases` column.  Measured on the live graph: ~8 ms on a hit, ~85 ms on
        a miss.  T3 resolves up to `_T3_MAX_START_ENTITIES` names per turn, so on
        the hot path the miss case is the one that matters.

        This fast path answers from the two indexed lookups that cover what
        Fix C now maintains -- `entity_aliases` (case-insensitive) and
        `entities.name` -- plus the `merged_into` hop, and caches the answer
        *including misses*.  It deliberately skips the O(N) `entities.aliases`
        JSON scan: that path is legacy (it is what left `entity_aliases` empty in
        the first place) and its cost is not affordable per turn.

        Returns the canonical entity id, or None.
        """
        key = (name or "").strip().lower()
        if not key:
            return None
        sentinel = object()
        cached = self._entity_id_cache.get(key, sentinel)
        if cached is not sentinel:
            return cached

        eid: Optional[int] = None
        try:
            from lib.ichor.entities import entity_resolve  # type: ignore[import-untyped]

            _ensure_pantheon_path()
            conn = sqlite3.connect(str(_ICHOR_DB))
            conn.row_factory = sqlite3.Row
            try:
                row = conn.execute(
                    "SELECT canonical_entity_id FROM entity_aliases "
                    "WHERE LOWER(alias) = ? LIMIT 1",
                    (key,),
                ).fetchone()
                if row is not None:
                    eid = int(row["canonical_entity_id"])
                else:
                    row = conn.execute(
                        "SELECT id, status, merged_into FROM entities "
                        "WHERE LOWER(name) = ? ORDER BY id LIMIT 1",
                        (key,),
                    ).fetchone()
                    if row is not None:
                        if row["status"] == "merged" and row["merged_into"]:
                            eid = int(row["merged_into"])
                        elif row["status"] == "active":
                            eid = int(row["id"])
            finally:
                conn.close()

            if eid is None:
                # Rare fallback (alias lives only in the legacy JSON column).
                # Bounded so one odd name cannot stall a turn indefinitely.
                eid = entity_resolve.resolve(name, db_path=str(_ICHOR_DB))
        except Exception as e:
            logger.debug("T3 resolve(%r) failed (non-fatal): %s", name, e)
            eid = None

        if len(self._entity_id_cache) < _T3_RESOLVE_CACHE_MAX:
            self._entity_id_cache[key] = eid
        return eid

    def _llm_synthesize(self, query: str, results: List[Dict]) -> str:
        """T4: Cross-memory synthesis via LLM.

        Only called on synthesis cadence. Produces a prose summary
        connecting multiple memory entries. Wires into the opencode-go
        credential pool so cost rolls through the existing infrastructure
        (rotation, exhaustion tracking, fallbacks). Falls back gracefully
        on any failure — synthesis is a quality-of-life feature, never
        blocks the agent run.
        """
        if not results:
            return ""
        # Lazy import to keep plugin import-time fast and avoid hard dep
        try:
            from agent.credential_pool import load_pool
        except Exception as e:
            logger.debug("_llm_synthesize: credential pool import failed (non-fatal): %s", e)
            return ""

        # Build a candidate list of (api_key, base_url, cred) tuples
        # to try in order. We try the credential pool first because it
        # has rotation/healthy-key tracking, and fall back to the env
        # var. For each candidate, if the call returns 429 we mark that
        # credential exhausted (when we have a cred object) and try the
        # next one. The first 200 wins.
        candidates: list[tuple[str, str, Any]] = []  # (key, url, cred)
        try:
            from agent.credential_pool import load_pool
            pool = load_pool("opencode-go")
            if pool and pool.has_credentials():
                for c in pool.entries():
                    key = (getattr(c, "runtime_api_key", "") or "").strip()
                    if not key:
                        continue
                    url = (getattr(c, "runtime_base_url", "") or "https://opencode.ai/zen/go/v1").strip()
                    candidates.append((key, url, c))
        except Exception:
            pass

        # Env-var fallback
        try:
            from hermes_cli.config import get_env_value_prefer_dotenv
            env_key = (get_env_value_prefer_dotenv("OPENCODE_GO_API_KEY") or "").strip()
            env_url = (
                get_env_value_prefer_dotenv("OPENCODE_GO_BASE_URL")
                or "https://opencode.ai/zen/go/v1"
            ).strip()
            if env_key and not any(k == env_key for k, _, _ in candidates):
                candidates.append((env_key, env_url, None))
        except Exception:
            pass

        if not candidates:
            return ""

        # Pick a cheap default model. minimax-m3 is the active default; if
        # the pool has a different default_model we honor it, else fall back.
        model = "minimax-m3"
        try:
            import yaml as _yaml
            # Read the active profile's own config (HERMES_HOME) rather than a
            # fixed install path: on a client box that path does not exist, and a
            # silent except would leave a model the box does not serve.
            with open(_HERMES_HOME / "config.yaml") as f:
                _raw = _yaml.safe_load(f) or {}
            _default = (
                _raw.get("providers", {}).get("opencode-go", {}).get("default_model")
                or _raw.get("model", {}).get("default")
            )
            if isinstance(_default, str) and _default.strip():
                model = _default.strip()
        except Exception:
            pass

        # Build a tight prompt: the user query + the top 5 retrieved events.
        # We deliberately cap input to keep synthesis cheap — one every 5
        # turns means 1 of every 5 turns adds this cost, not all of them.
        top = results[:5]
        evidence_lines = []
        for r in top:
            subj = r.get("subject") or ""
            obj = r.get("object") or ""
            score = r.get("score", 0)
            if subj or obj:
                evidence_lines.append(f"- [{score:.2f}] {subj} {obj}".strip())
        if not evidence_lines:
            return ""
        evidence = "\n".join(evidence_lines)

        prompt = (
            "You are a memory synthesizer. Given a user query and 3-5 relevant "
            "past events, write 1-2 sentences (max 60 words) that connect the "
            "user's current question to the most useful prior context. Be "
            "specific — name the prior decision/insight if relevant. Skip if "
            "the prior context is not actually useful for the current query. "
            "Return empty string if nothing connects.\n\n"
            f"USER QUERY:\n{query[:500]}\n\n"
            f"RELEVANT PRIOR EVENTS:\n{evidence}"
        )

        try:
            import json as _json
            import httpx
            import re as _re
            body = {
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 800,  # headroom: reasoning-style models eat 300+ on internal thinking
                "temperature": 0.2,
                # Some opencode-go models have reasoning on by default. We
                # can't disable it portably, so we just give them enough
                # max_tokens to think AND answer.
            }
            # Try each candidate credential in order. The first 200 wins.
            # 429s mark the exhausted credential (if we have a cred obj)
            # and we move to the next one. After the loop, give up.
            resp_body = None
            last_status = 0
            for api_key, base_url, cred in candidates:
                with httpx.Client(timeout=12.0) as client:
                    resp = client.post(
                        f"{base_url.rstrip('/')}/chat/completions",
                        json=body,
                        headers={
                            "Content-Type": "application/json",
                            "Authorization": f"Bearer {api_key}",
                        },
                    )
                last_status = resp.status_code
                if resp.status_code == 429:
                    # Mark exhausted if we have a cred object
                    if cred is not None and getattr(cred, "id", None):
                        try:
                            from agent.credential_pool import load_pool as _lp
                            _p = _lp("opencode-go")
                            if _p:
                                _p.mark_exhausted(cred.id, error_code=429, reason="GoUsageLimitError")
                        except Exception:
                            pass
                    logger.debug(
                        "_llm_synthesize: key %s returned 429, trying next",
                        getattr(cred, "id", "env") if cred else "env",
                    )
                    continue
                if resp.status_code >= 400:
                    # Other error — log and try next
                    logger.debug(
                        "_llm_synthesize: key %s returned %d, trying next",
                        getattr(cred, "id", "env") if cred else "env",
                        resp.status_code,
                    )
                    continue
                resp_body = resp.json()
                break

            if resp_body is None:
                logger.debug(
                    "_llm_synthesize: all %d candidate(s) failed (last=%d)",
                    len(candidates), last_status,
                )
                return ""
            content = (
                resp_body.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
                .strip()
            )
            # Strip <think>...</think> blocks if the model used
            # reasoning-style output (minimax-m3 dumps its thinking into
            # content). The actual answer follows the closing tag.
            cleaned = _re.sub(r"<think>.*?</think>", "", content, flags=_re.DOTALL).strip()
            if not cleaned:
                # Some models put reasoning at the start and the answer
                # after; try the last paragraph as a fallback.
                parts = [p.strip() for p in content.split("\n\n") if p.strip()]
                if parts:
                    cleaned = parts[-1]
            if cleaned and len(cleaned) > 5:
                logger.debug(
                    "T4 synthesis: %d chars from %s (cadence=1/%d)",
                    len(cleaned), model, self._cadence["synthesis"],
                )
                return cleaned
            return ""
        except Exception as e:
            logger.debug("_llm_synthesize: API call failed (non-fatal): %s", e)
            return ""

    def _fuse_results(self, results: List[Dict]) -> List[Dict]:
        """RRF fusion + dedup of multi-backend results."""
        if not results:
            return []

        # Normalize scores within each backend
        from lib.ichor_hybrid import _normalize_scores  # type: ignore[import-untyped]
        results = _normalize_scores(results)

        # RRF: Reciprocal Rank Fusion
        backend_groups: Dict[str, List] = {}
        for r in results:
            b = r.get("backend", "unknown")
            if b not in backend_groups:
                backend_groups[b] = []
            backend_groups[b].append(r)

        # Rank within each backend, apply RRF
        for b, items in backend_groups.items():
            items.sort(key=lambda x: x.get("score", 0), reverse=True)
            for rank, item in enumerate(items):
                item["rrf_score"] = 1.0 / (60 + rank)  # RRF constant k=60

        # Merge by id, deduplicate
        seen = set()
        fused = []
        for item in sorted(results, key=lambda x: x.get("rrf_score", 0), reverse=True):
            doc_id = item.get("id", "")
            if doc_id not in seen:
                seen.add(doc_id)
                item["fused_score"] = round(item.get("rrf_score", 0), 3)
                fused.append(item)

        return fused

    def _format_context(self, results: List[Dict]) -> str:
        """Format fused results as BARE recalled-memory text.

        Never self-wrap. Hermes owns the fence: it calls ``sanitize_context()``
        on the provider's return value, and that regex strips a
        ``<memory-context>...</memory-context>`` span *including its interior*
        (``agent/memory_manager.py``), then ``build_memory_context_block()``
        re-wraps whatever survives. So a self-wrapped payload arrived empty --
        measured 2026-09-20: 919 chars in, 0 chars out, 177/177 fenced blocks on
        disk hollow. Return plain text and let Hermes fence it; the bare form
        survives intact with payload. (A ``[System note: ...]`` line is equally
        wrong here: Hermes supplies its own.)
        """
        if not results:
            return ""

        lines: List[str] = []
        for r in results[:5]:  # Cap at 5 entries to prevent context bloat
            backend_icon = {"fts5": "🔍", "chroma": "🧠", "graph": "🔗",
                            "events": "📋", "warm": "📚"}
            icon = backend_icon.get(r.get("backend", ""), "📄")
            lines.append(f"  {icon} [{r.get('title', 'untitled')}]")
            if r.get("snippet"):
                lines.append(f"    {r['snippet'][:200]}")
            lines.append("")

        return "\n".join(lines).rstrip()

    def _format_empty_context(self) -> str:
        """Return empty string — no context to inject."""
        return ""

    def _log_recall(self, query: str, fused: list, t0: float,
                    cross_god: bool) -> None:
        """Persist one recall row to `recall_log` so recall is measurable.

        `recall_log` had NO writer: the table held 9 rows, all from 2026-08-06/07,
        so nothing could answer "is recall working / is the hit rate good" from
        data. Rows are written on the full-recall cadence only (every
        `full_recall` turns, default 3) rather than every turn, because the
        whole point of the 2026-09-21 work was to stop writing rows we do not
        need. `ichor_daily_maintenance` already prunes this table by age.

        Best-effort: a telemetry failure must never affect a turn.
        """
        try:
            import json as _json
            ids = [r.get("id") for r in fused[:10]]
            scores = [round(float(r.get("score", 0)), 4) for r in fused[:10]]
            lanes = sorted({r.get("tier") or r.get("lane") or "unknown"
                            for r in fused})
            con = sqlite3.connect(str(_ICHOR_DB), timeout=5)
            try:
                con.execute(
                    "INSERT INTO recall_log (query_text, god_name, lanes_used,"
                    " total_ms, top_result_ids, top_result_scores,"
                    " retrieval_metadata_json, backends_requested_json,"
                    " candidate_counts_json, rerank_status)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (query[:500], self._god_name or "unknown",
                     _json.dumps(lanes), round((time.time() - t0) * 1000, 1),
                     _json.dumps(ids), _json.dumps(scores),
                     _json.dumps({"cross_god": bool(cross_god),
                                  "results": len(fused)}),
                     _json.dumps(lanes), _json.dumps({"fused": len(fused)}),
                     "disabled"))
                con.commit()
            finally:
                con.close()
        except Exception as exc:  # noqa: BLE001 - telemetry is never fatal
            logger.debug("recall_log write skipped (non-fatal): %s", exc)

    def _cache_key(self, query: str) -> str:
        """Content-token cache key.

        Was `md5(query.lower().strip())`, which only ever matched a
        byte-identical query: real conversation does not repeat verbatim inside
        the 5-minute TTL, so T0 was write-only overhead with an unmeasurable
        hit rate. Keying on the sorted set of content tokens lets paraphrases
        and reordered questions hit, which is what a topic-level prefetch cache
        is for. Single-token queries (greetings, "ok") deliberately do not
        collide with stored context.
        """
        tokens = re.findall(r"[a-z0-9_]+", (query or "").lower())
        content = sorted({t for t in tokens
                          if len(t) > 1 and t not in _CACHE_STOPWORDS})
        if len(content) < 2:
            # too little signal to risk a cross-query collision: make it unique
            return hashlib.md5(
                f"raw:{query.strip().lower()}".encode()).hexdigest()[:16]
        return hashlib.md5(" ".join(content).encode()).hexdigest()[:16]

    def _invalidate_cache(self, reason: str = "") -> None:
        """Drop cached prefetches so newly written memory is visible at once.

        Called after a turn writes new events; without it a repeat query would
        keep serving pre-write context until the 5-minute TTL expired.
        """
        if self._cache:
            self._cache_invalidations += 1
            logger.debug("T0 cache invalidated (%s): %d entries dropped",
                         reason or "unspecified", len(self._cache))
        self._cache.clear()

    def cache_stats(self) -> dict:
        """T0 cache effectiveness, so the hit rate is measurable not guessed."""
        total = self._cache_hits + self._cache_misses
        return {
            "hits": self._cache_hits,
            "misses": self._cache_misses,
            "hit_rate": round(self._cache_hits / total, 4) if total else 0.0,
            "entries": len(self._cache),
            "invalidations": self._cache_invalidations,
        }

    def _get_extractor(self):
        """Lazy-init TierAExtractor."""
        if self._extractor is None:
            try:
                from lib.ichor_tier_a import TierAExtractor  # type: ignore[import-untyped]
                self._extractor = TierAExtractor(db_path=str(_ICHOR_DB))
            except Exception as e:
                logger.debug("TierAExtractor init failed: %s", e)
                self._extractor = False  # sentinel
        return self._extractor if self._extractor else None

    def get_config_schema(self) -> List[Dict[str, Any]]:
        """Ichor provider has optional cadence config."""
        return [
            {
                "key": "ichor.cadence.full_recall",
                "description": "Turns between full (T2+T3+T4) recall passes",
                "required": False,
                "default": 3,
            },
            {
                "key": "ichor.cadence.synthesis",
                "description": "Turns between LLM synthesis passes",
                "required": False,
                "default": 10,
            },
        ]


# ── Plugin registration ───────────────────────────────────────────────


def get_provider_instance() -> MemoryProvider:
    """Return a singleton provider instance for Hermes Agent discovery."""
    return IchorMemoryProvider()
