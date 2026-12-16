"""Regression: a retired (SUPERSEDED) codex must never be re-adopted by Hades.

The bug this pins
-----------------
Merging a codex into another left the old directory on disk. On a
case-sensitive filesystem that is exactly what happens to a title-case twin
(``Codex-God-Marvin`` vs ``Codex-God-marvin``), and the merge left behind a
``SUPERSEDED`` banner in the old ``INDEX.md``.

Hades ignored that banner. ``_discover_codexes()`` globbed every
``Codex-*`` directory and ``health.ensure_index_files()`` then wrote stub
``INDEX.md`` files into *any* subdirectory missing one — including inside the
retired directory. Those stubs gave the dead directory a file count, so it
stayed "alive" and appeared in every nightly report as its own codex. Observed
2026-12-04: ``Codex-God-Marvin`` / ``Codex-God-Kairos`` /
``Codex-God-Hephaestus`` had all been merged into their lowercase canonical
counterparts months earlier, yet each was still reported separately and each
night's run re-created the stubs that kept them there (``Auto-Created (19)``,
most of them inside retired codexes).

What is pinned
--------------
  * a codex whose root ``INDEX.md`` opens with ``SUPERSEDED`` is skipped by
    discovery, so health/distill/archive never touch it
  * the marker is only honoured in the first few lines — a live codex that
    merely mentions the word deeper in its index is NOT retired
  * a directory with no ``INDEX.md`` at all is not retired (fail-open, so a
    fresh codex is never silently excluded)
  * case-variant twins of the same codex resolve to exactly one discovered
    entry — the canonical one
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

PANTHEON_ROOT = Path(__file__).resolve().parent.parent
PANTHEON_CORE = PANTHEON_ROOT / "pantheon-core"
for _p in (str(PANTHEON_ROOT), str(PANTHEON_CORE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from gods.hades import paths  # noqa: E402  (path setup must precede this import)


SUPERSEDED_BANNER = """# Codex-God-Twin — SUPERSEDED

> Canonical codex: [`Codex-God-twin/`](../Codex-God-twin/INDEX.md).
> Merged 2026-12-04.
"""

LIVE_INDEX = """# Codex-God-twin — Index

**Domain:** living god memory.

## History

This codex superseded `Codex-God-twin-old` in 2026-06, so the word SUPERSEDED
appears here — but never in the banner block, so the codex stays live.
"""


@pytest.fixture
def athenaeum(tmp_path, monkeypatch):
    """A throwaway athenaeum root wired into ``paths.ATHENAEUM_ROOT``."""
    monkeypatch.setattr(paths, "ATHENAEUM_ROOT", tmp_path)
    return tmp_path


def _codex(root: Path, name: str, index_body: str | None = None) -> Path:
    d = root / name
    (d / "distilled").mkdir(parents=True)
    if index_body is not None:
        (d / "INDEX.md").write_text(index_body, encoding="utf-8")
    return d


def test_superseded_banner_is_detected(athenaeum):
    d = _codex(athenaeum, "Codex-God-Twin", SUPERSEDED_BANNER)
    assert paths.is_superseded(d) is True


def test_superseded_mention_deep_in_index_does_not_retire(athenaeum):
    d = _codex(athenaeum, "Codex-God-twin", LIVE_INDEX)
    assert paths.is_superseded(d) is False


def test_missing_index_is_not_retired(athenaeum):
    """Fail open — a brand-new codex with no INDEX.md must stay discoverable."""
    d = _codex(athenaeum, "Codex-God-new")
    assert paths.is_superseded(d) is False


def test_discovery_skips_retired_codex(athenaeum):
    _codex(athenaeum, "Codex-God-twin", LIVE_INDEX)
    _codex(athenaeum, "Codex-God-Twin", SUPERSEDED_BANNER)
    _codex(athenaeum, "Codex-Other", LIVE_INDEX)

    found = paths._discover_codexes()

    assert "Codex-God-twin" in found
    assert "Codex-Other" in found
    assert "Codex-God-Twin" not in found, "retired twin must not be discovered"
    assert [n.lower() for n in found].count("codex-god-twin") == 1


def test_discovery_ignores_non_codex_dirs(athenaeum):
    (athenaeum / "Codex-Distilled").mkdir()
    (athenaeum / "notacodex").mkdir()
    _codex(athenaeum, "Codex-Kept", LIVE_INDEX)

    found = paths._discover_codexes()

    assert "Codex-Kept" in found
    assert "Codex-Distilled" not in found
    assert "notacodex" not in found
