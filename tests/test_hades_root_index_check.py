"""Regression: the "Missing INDEX" column must be able to report a failure.

The bug this pins
-----------------
``health.run_health_checks()`` checked ``INDEX.md`` only inside *subdirectories*
of a codex, never at the codex root. Every codex whose subdirectories were all
scaffolded therefore rendered ``Missing INDEX: ✅`` even with no root
``INDEX.md`` at all — a pass mark that could not fail.

Observed 2026-12-09 on the live athenaeum: 8 of 42 ``Codex-*`` directories had
no root ``INDEX.md`` (``Codex-God-thoth`` among them, 9,451 files) while the
nightly report showed ``Missing INDEX: ✅`` for all of them.

What is pinned
--------------
  * a codex with no root ``INDEX.md`` is listed in ``missing_indexes``
  * a codex with a root ``INDEX.md`` is not
  * the per-codex render (``HadesReport.to_markdown``) turns ⚠️ for the
    offending codex and leaves ✅ for its neighbours
  * root gaps are reported only — the scaffold still never writes a root index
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

from gods.hades import health as hades_health  # noqa: E402
from gods.hades.models import HadesReport  # noqa: E402

ROOT_INDEX = """# Codex {name} — Index

**Domain:** pinned by tests.
"""


def _codex(root: Path, name: str, root_index: bool = True) -> Path:
    d = root / name
    (d / "distilled").mkdir(parents=True)
    (d / "distilled" / "note.md").write_text("content\n", encoding="utf-8")
    if root_index:
        (d / "INDEX.md").write_text(ROOT_INDEX.format(name=name), encoding="utf-8")
    return d


@pytest.fixture
def athenaeum(tmp_path, monkeypatch):
    """A throwaway athenaeum wired into *both* paths and health.

    ``health.py`` binds ``ATHENAEUM_ROOT`` / ``KNOWN_CODEXES`` by value at
    import time, so patching ``paths`` alone would not reach the sweep.
    """
    monkeypatch.setattr(hades_health, "ATHENAEUM_ROOT", tmp_path)
    return tmp_path


@pytest.fixture
def only(tmp_path, monkeypatch, athenaeum):
    """Limits the sweep to the codexes a test just created."""
    def _install(*names: str) -> None:
        monkeypatch.setattr(hades_health, "KNOWN_CODEXES", list(names))
    return _install


def test_root_index_missing_is_reported(athenaeum, only):
    _codex(athenaeum, "Codex-Rootless", root_index=False)
    only("Codex-Rootless")

    result = hades_health.run_health_checks()

    assert "Codex-Rootless" in result["missing_indexes"]


def test_root_index_present_is_not_reported(athenaeum, only):
    _codex(athenaeum, "Codex-Indexed", root_index=True)
    only("Codex-Indexed")

    result = hades_health.run_health_checks()

    assert result["missing_indexes"] == []


def test_report_renders_warning_for_rootless_codex(athenaeum, only):
    _codex(athenaeum, "Codex-Rootless", root_index=False)
    _codex(athenaeum, "Codex-Indexed", root_index=True)
    only("Codex-Rootless", "Codex-Indexed")

    report = HadesReport()
    report.health = hades_health.run_health_checks()
    md = report.to_markdown()

    row_rootless = next(l for l in md.splitlines() if l.startswith("| Codex-Rootless"))
    row_indexed = next(l for l in md.splitlines() if l.startswith("| Codex-Indexed"))
    assert "⚠️" in row_rootless, row_rootless
    assert "✅" in row_indexed, row_indexed
    assert "### Missing INDEX.md (1)" in md


def test_scaffold_never_writes_a_root_index(athenaeum, only):
    """Root gaps are curated, not generated — the stub stays a subdir concern."""
    d = _codex(athenaeum, "Codex-Rootless", root_index=False)
    only("Codex-Rootless")

    hades_health.run_health_checks()

    assert not (d / "INDEX.md").exists()
    assert (d / "distilled" / "INDEX.md").exists()
