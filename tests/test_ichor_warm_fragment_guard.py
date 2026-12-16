"""Tests for the Ichor warm-memory fragment guard.

The Tier A extractor slices session transcripts into "subjects", so code
lines, markdown headers, JSON payloads and one-character tokens used to land
in warm_entities as entity names (observed: `"`, ``venv` ``, `# 401 buried`,
`{"output": ...}`). The guard rejects them at the write boundary.

Covered here:
  * the shared predicate (`lib.ichor.fragment_guard.is_fragment_name`) on
    real debris strings measured in the 2026-12-14 warm-tier audit and on
    legitimate short entity names that must survive;
  * `TierAExtractor._drop_fragment_events()` filtering every event type;
  * the defence-in-depth gate inside `_upsert_to_warm()`;
  * `extract_and_store()` leaving zero fragment names in warm_entities.
"""

import os
import tempfile

import pytest

from lib.ichor.fragment_guard import (
    is_fragment_name,
    is_fragment_event,
    is_low_value_name,
    is_slice_name,
)
from lib.ichor_tier_a import TierAExtractor


_WARM_SCHEMA = """
CREATE TABLE IF NOT EXISTS warm_entities (
    id INTEGER PRIMARY KEY,
    category TEXT NOT NULL,
    name TEXT NOT NULL,
    value TEXT NOT NULL,
    importance REAL DEFAULT 50.0,
    trust REAL DEFAULT 50.0,
    maturity TEXT DEFAULT 'validated',
    last_access TEXT,
    related_to TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now')),
    brief TEXT DEFAULT '',
    outline TEXT DEFAULT '',
    UNIQUE (category, name)
)
"""


@pytest.fixture
def db_path():
    path = tempfile.mktemp(suffix=".db")
    yield path
    if os.path.exists(path):
        os.unlink(path)


@pytest.fixture
def extractor(db_path):
    ext = TierAExtractor(db_path=db_path)
    yield ext
    ext.close()


@pytest.fixture
def warm_extractor(extractor):
    """Extractor on a temp DB that has the warm_entities table created."""
    conn = extractor.db.connect()
    conn.execute(_WARM_SCHEMA)
    conn.commit()
    return extractor


class TestFragmentPredicate:
    """The predicate matches the real debris measured in the 2026-12-14 audit."""

    @pytest.mark.parametrize(
        "name",
        [
            '"',
            '" ##',
            '" `',
            '"Visible',
            "`venv`",
            "# 401 buried",
            "# Authentication, permission",
            "dictation cannot start because of:\\n155|-",
            'broken, \\"inherited-condition\\" OR \\"631,455\\"',
            '{"output": "ok"}',
            "ok",           # bare token, memory category
            "x",
            "0 **Status:** Design",
            "%2Fetc%2Fpasswd | 404 (",
            "docs/",        # memory category + leading slash
        ],
    )
    def test_debris_rejected(self, name):
        assert is_fragment_name(name, "reference") is True

    @pytest.mark.parametrize(
        "name,category",
        [
            ("Iris", "person"),
            ("Thoth", "concept"),
            ("Ichor", "project"),
            ("Konan", "person"),
            ("OAuth", "concept"),
            ("hermes-relay", "project"),
            ("PostgreSQL migration plan", "decision"),
            ("pending invoice from client", "follow_up"),
        ],
    )
    def test_real_names_kept(self, name, category):
        assert is_fragment_name(name, category) is False

    def test_empty_name_is_fragment(self):
        assert is_fragment_name("", "blocker") is True
        assert is_fragment_name(None, "blocker") is True

    def test_event_helper_uses_subject(self):
        assert is_fragment_event({"event_type": "reference", "subject": "`venv`"}) is True
        assert is_fragment_event(
            {"event_type": "decision", "subject": "PostgreSQL migration plan"}
        ) is False


class TestDroppedAtWriteTime:
    def test_drop_fragment_events_filters_all_types(self, extractor):
        events = [
            {"event_type": "follow_up", "subject": '"`hermes pairing list` to see'},
            {"event_type": "reference", "subject": '# 401 buried'},
            {"event_type": "commitment", "subject": "pending invoice from client"},
            {"event_type": "decision", "subject": "PostgreSQL migration plan"},
        ]
        kept = extractor._drop_fragment_events(events)
        assert [e["subject"] for e in kept] == [
            "pending invoice from client",
            "PostgreSQL migration plan",
        ]

    def test_warm_upsert_rejects_fragment_subjects(self, warm_extractor):
        events = [
            {
                "event_type": "reference",
                "subject": "# 401 buried",
                "predicate": "reference",
                "object": "https://example.com",
                "confidence": 0.9,
            },
            {
                "event_type": "decision",
                "subject": "PostgreSQL migration plan",
                "predicate": "decision",
                "object": "go with postgres",
                "confidence": 0.9,
            },
        ]
        written = warm_extractor._upsert_to_warm(events, "test-guard-1", "hermes")
        assert written == 1
        conn = warm_extractor.db.connect()
        names = [r[0] for r in conn.execute("SELECT name FROM warm_entities")]
        assert "PostgreSQL migration plan" in names
        assert "# 401 buried" not in names

    def test_extract_and_store_leaves_no_fragments(self, warm_extractor):
        text = (
            'Here is the broken line: `{"output": "error"}` and # 401 buried.\n'
            "Decision: we go with PostgreSQL for the database.\n"
        )
        warm_extractor.extract_and_store(text, "test-guard-2", "hermes", "user")
        conn = warm_extractor.db.connect()
        for (name,) in conn.execute("SELECT name FROM warm_entities"):
            assert not is_fragment_name(name), f"fragment leaked: {name!r}"


class TestCodexDirCase:
    def test_write_god_skills_reuses_existing_lowercase_dir(self, tmp_path, monkeypatch):
        """Codex-God-marvin (not Codex-God-Marvin) is reused for god 'marvin'."""
        import lib.ichor.llm as llm

        (tmp_path / "Codex-God-marvin").mkdir()
        monkeypatch.setattr(llm, "_ATHENAEUM_ROOT", tmp_path)
        llm._write_god_skills("marvin", ["run the gap audit"])
        assert (tmp_path / "Codex-God-marvin" / "skills" / "run-the-gap-audit.md").exists()
        assert not (tmp_path / "Codex-God-Marvin").exists()


class TestSliceGuard:
    """Mid-clause window slices (subject built from 5 words) are rejected."""

    @pytest.mark.parametrize(
        "name",
        [
            "of gods with their m",
            "per-action approval, not just O",
            "The container",
            "main.py:125: is already completed",
        ],
    )
    def test_slices_rejected(self, name):
        assert is_slice_name(name, "blocker") is True

    @pytest.mark.parametrize(
        "name",
        [
            "pending invoice from client",
            "PostgreSQL migration plan",
            "fix CI",
            "Hermes gateway token rotation",
        ],
    )
    def test_clean_subjects_kept(self, name):
        assert is_low_value_name(name, "blocker") is False
