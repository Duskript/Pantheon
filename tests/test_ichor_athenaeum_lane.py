#!/usr/bin/env python3
"""`athenaeum` lane: the Athenaeum note corpus wired into ichor_retrieve.

The Athenaeum is the document layer of the Ichor memory stack, but before this
lane `ichor_retrieve` could reach exactly 30 rows of it — `reference_knowledge`,
the Codex INDEX.md maps. The ~6,700 notes those maps describe were only
reachable by path (`athenaeum_read`) or through the link graph, never by recall.

`scripts/athenaeum_docs_index.py` builds `athenaeum_docs` + `athenaeum_docs_fts`
in `~/.hermes/ichor.db`; `lib.ichor_hybrid.AthenaeumDocsBackend` is the lane
that queries them.

What these tests pin:

  1. **Row shape.** `id` is `athenaeum:<path>`, `backend` is `athenaeum`, the
     source is the path relative to the Athenaeum root, and scores descend and
     stay within 0..1.
  2. **Text match is real FTS, not substring luck.** A word present in the body
     ranks the note; a bare fragment of a word does not.
  3. **Link degree is part of the score.** Two notes with identical text, one
     with inbound links, must rank the linked one first — that is the link
     graph layer showing up in retrieval.
  4. **Graceful degradation.** A database without the tables returns `[]`
     instead of raising; the lane must never take a query down.
  5. **Registration.** The lane registers in `HybridScorer._backends` by default
     and is absent when `ICHOR_ATHENAEUM_ENABLED=false` (rollback without a
     restart).

Hermetic: a temp SQLite database built in the test. No live DB, no network.

Run with the venv that has the real backends:

    cd /home/konan/pantheon
    PYTHONPATH=/home/konan/.hermes/vendor/zvec:/home/konan/pantheon \\
      /usr/local/lib/hermes-agent/venv/bin/python3 tests/test_ichor_athenaeum_lane.py
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PANTHEON = Path("/home/konan/pantheon")
if str(PANTHEON) not in sys.path:
    sys.path.insert(0, str(PANTHEON))

import lib.ichor_hybrid as hybrid  # noqa: E402
from lib.ichor_hybrid import AthenaeumDocsBackend  # noqa: E402

SCHEMA = """
CREATE TABLE athenaeum_docs (
    id         INTEGER PRIMARY KEY,
    path       TEXT UNIQUE NOT NULL,
    codex      TEXT,
    title      TEXT,
    body       TEXT,
    mtime      REAL,
    size       INTEGER,
    links_out  INTEGER DEFAULT 0,
    links_in   INTEGER DEFAULT 0,
    updated_at TEXT
);
CREATE VIRTUAL TABLE athenaeum_docs_fts USING fts5(
    title, body,
    content='athenaeum_docs',
    content_rowid='id',
    tokenize='porter unicode61'
);
CREATE TRIGGER athenaeum_docs_fts_ai AFTER INSERT ON athenaeum_docs BEGIN
    INSERT INTO athenaeum_docs_fts(rowid, title, body)
    VALUES (new.id, coalesce(new.title, ''), coalesce(new.body, ''));
END;
CREATE TRIGGER athenaeum_docs_fts_ad AFTER DELETE ON athenaeum_docs BEGIN
    INSERT INTO athenaeum_docs_fts(athenaeum_docs_fts, rowid, title, body)
    VALUES ('delete', old.id, coalesce(old.title, ''), coalesce(old.body, ''));
END;
"""

ROWS = [
    ("Codex-Pantheon/distilled/concepts/conductor-v2-operational.md",
     "Conductor v2 — operational runbook",
     "Conductor v2 exposes nine MCP endpoints and runs eight systemd services. "
     "The proton gate decides when a workflow token may advance.", 3, 2),
    ("Codex-Forge/distilled/concepts/proton-note-orphan.md",
     "Proton note (orphan)",
     "The proton gate decides when a workflow token may advance.", 0, 0),
    ("Codex-SKC/lyrics/song-notes.md",
     "Song notes",
     "Nothing about gates or endpoints here, only verse and chorus.", 0, 1),
]


class _Fixture:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "ichor.db")
        conn = sqlite3.connect(self.db)
        conn.executescript(SCHEMA)
        for path, title, body, out_n, in_n in ROWS:
            conn.execute(
                "INSERT INTO athenaeum_docs (path, codex, title, body, links_out, links_in) "
                "VALUES (?,?,?,?,?,?)",
                (path, path.split("/", 1)[0], title, body, out_n, in_n),
            )
        conn.commit()
        conn.close()

    def backend(self) -> AthenaeumDocsBackend:
        return AthenaeumDocsBackend(db_path=Path(self.db))

    def cleanup(self):
        self.tmp.cleanup()


class TestAthenaeumLaneSearch(unittest.TestCase):
    def setUp(self):
        self.fx = _Fixture()
        self.be = self.fx.backend()

    def tearDown(self):
        self.fx.cleanup()

    def test_returns_shaped_rows(self):
        rows = self.be.search("conductor endpoints", limit=5)
        self.assertTrue(rows)
        top = rows[0]
        self.assertTrue(top["id"].startswith("athenaeum:"))
        self.assertEqual(top["backend"], "athenaeum")
        self.assertEqual(top["type"], "athenaeum_note")
        self.assertTrue(top["source"].endswith(".md"))
        self.assertTrue(0.0 <= top["score"] <= 1.0)
        scores = [r["score"] for r in rows]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_text_match_finds_the_note(self):
        rows = self.be.search("proton gate workflow token", limit=5)
        paths = {r["source"] for r in rows}
        self.assertIn("Codex-Pantheon/distilled/concepts/conductor-v2-operational.md", paths)
        self.assertIn("Codex-Forge/distilled/concepts/proton-note-orphan.md", paths)

    def test_link_degree_breaks_the_tie(self):
        # Two notes with IDENTICAL title and body, differing only in links_in
        # (3 vs 0). Identical text means identical bm25, so the only signal
        # left is the link-degree term: the linked note must rank first.
        # This is the link graph showing up in recall ranking.
        conn = sqlite3.connect(self.fx.db)
        conn.execute(
            "INSERT INTO athenaeum_docs (path, codex, title, body, links_out, links_in) "
            "VALUES (?,?,?,?,?,?)",
            ("Codex-Forge/distilled/concepts/tie-orphan.md", "Codex-Forge",
             "Tie note", "quartz lantern protocol lookup", 0, 0),
        )
        conn.execute(
            "INSERT INTO athenaeum_docs (path, codex, title, body, links_out, links_in) "
            "VALUES (?,?,?,?,?,?)",
            ("Codex-Forge/distilled/concepts/tie-linked.md", "Codex-Forge",
             "Tie note", "quartz lantern protocol lookup", 0, 3),
        )
        conn.commit()
        conn.close()

        rows = self.be.search("quartz lantern protocol lookup", limit=5)
        order = [r["source"] for r in rows]
        self.assertEqual(order[0], "Codex-Forge/distilled/concepts/tie-linked.md")
        self.assertEqual(order[1], "Codex-Forge/distilled/concepts/tie-orphan.md")
        by_src = {r["source"]: r for r in rows}
        linked = by_src["Codex-Forge/distilled/concepts/tie-linked.md"]
        orphan = by_src["Codex-Forge/distilled/concepts/tie-orphan.md"]
        self.assertGreater(linked["score"], orphan["score"])
        self.assertEqual(linked["links_in"], 3)
        self.assertEqual(orphan["links_in"], 0)

    def test_partial_word_does_not_match(self):
        # FTS, not substring: "conduc" is not the token "conductor".
        rows = self.be.search("conduc", limit=5)
        self.assertEqual(rows, [])

    def test_limit_is_honoured(self):
        rows = self.be.search("the", limit=1)
        self.assertLessEqual(len(rows), 1)

    def test_empty_query_returns_nothing(self):
        self.assertEqual(self.be.search("", limit=5), [])

    def test_missing_tables_degrade_to_empty(self):
        empty = os.path.join(self.fx.tmp.name, "empty.db")
        sqlite3.connect(empty).close()
        be = AthenaeumDocsBackend(db_path=Path(empty))
        self.assertEqual(be.search("conductor endpoints", limit=5), [])
        self.assertFalse(be.health())

    def test_health_reports_table_presence(self):
        self.assertTrue(self.be.health())


class _StubBackend:
    def __init__(self, *a, **kw):
        pass

    def search(self, *a, **kw):
        return []

    def health(self):
        return True


class TestAthenaeumLaneRegistration(unittest.TestCase):
    def _build(self, enabled: str):
        env = {"ICHOR_ATHENAEUM_ENABLED": enabled}
        stubs = ("FTS5Backend", "EventsBackend", "GraphBackend", "LiveGraphBackend",
                 "KnowledgePagesBackend", "L2ReferenceBackend", "WarmEntitiesBackend")
        patches = [mock.patch.dict(os.environ, env, clear=False)]
        patches += [mock.patch.object(hybrid, name, _StubBackend) for name in stubs]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return hybrid.HybridScorer()

    def test_lane_registers_by_default(self):
        scorer = self._build("true")
        self.assertIn("athenaeum", scorer._backends)
        self.assertIsInstance(scorer._backends["athenaeum"], AthenaeumDocsBackend)

    def test_lane_absent_when_disabled(self):
        scorer = self._build("false")
        self.assertNotIn("athenaeum", scorer._backends)

    def test_weight_lives_in_extra_weights_not_the_pinned_dict(self):
        # The C2 drift gate pins WEIGHTS keys; a new lane there fails the gate.
        # The athenaeum lane must therefore be weighted from the extra dict.
        self.assertNotIn("athenaeum", hybrid.WEIGHTS)
        self.assertIn("athenaeum", hybrid._EXTRA_BACKEND_WEIGHTS)
        self.assertGreater(hybrid._EXTRA_BACKEND_WEIGHTS["athenaeum"], 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
