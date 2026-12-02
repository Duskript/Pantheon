"""Contract tests for the interview → install joint (Phase 1 × Phase 2).

PURE UNIT TESTS — no LLM, no network, no writes outside pytest's tmp dirs.

The interview engine and the roster installer each had their own suite while the
seam between them was unbuilt: the engine rendered a staging tree, the installer
re-rendered from ``manifest.yaml`` + an ``answers.json`` that nothing produced.
These tests pin that seam so it cannot come apart again:

  * ``export_answers`` carries the engine's own keys, so replay is loss-less
  * replayed answers reach the artifacts — a client's business name survives
    into MEMORY.md and the Athenaeum Codex index (this is the memory seeding)
  * unanswered questions stay "open" end to end; the export never invents
  * the replayed install writes only under the target root and ships no secrets
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import sys

REPO = pathlib.Path(__file__).resolve().parents[1]
KIT = REPO / "client-kit"
PLANS = REPO / "plans" / "pantheon-client-kit"


def _load(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


ie = _load("interview_engine_apply_test", REPO / "webui" / "api" / "interview_engine.py")
ri = _load("roster_install_apply_test", KIT / "roster_install.py")


def _engine():
    spec = ie.load_spec(PLANS / "interview.yaml")
    roster = ie.load_roster(PLANS / "roster.yaml")
    return ie.InterviewEngine(spec, roster), spec, roster


def _answered():
    engine, spec, roster = _engine()
    engine.answer("T1", "TravelGem books group trips and bespoke itineraries.")
    engine.answer("T4", ["America/Boise", "09:00-17:00"])
    engine.answer("hermes/G8", ["Client is a travel agency", "Group trips are the core product"])
    return engine, spec, roster


def test_export_keeps_engine_keys_and_metadata():
    engine, _spec, roster = _answered()
    payload = ie.export_answers(engine, install_name="travelgem")

    assert payload["install_name"] == "travelgem"
    assert payload["conductor"] == roster.conductor
    assert payload["gods"] == roster.names()
    # Replayable verbatim: same keys the engine uses internally.
    assert payload["answers"]["T1"].startswith("TravelGem")
    assert payload["answers"]["hermes/G8"][0] == "Client is a travel agency"
    assert payload["progress"]["answered"] == engine.progress()["answered"]
    # Serialises cleanly — the endpoint writes it to answers.json.
    assert json.loads(json.dumps(payload))["answers"]["T1"].startswith("TravelGem")


def test_export_never_invents_and_reports_open_questions():
    engine, _spec, _roster = _engine()
    payload = ie.export_answers(engine)

    assert payload["answers"] == {}
    assert payload["unanswered_required"], "an empty interview must report its gaps"
    open_keys = {u["key"] for u in payload["unknowns"]}
    assert "T9" in open_keys  # optional ingest paths — genuinely skippable
    # Nothing was quietly defaulted into the answers dict.
    assert not set(payload["answers"]) & set(payload["unanswered_required"])


def test_replayed_answers_reach_the_roster_artifacts():
    engine, spec, roster = _answered()
    payload = ie.export_answers(engine, install_name="travelgem")
    manifest = ri.load_manifest()

    artifacts = ri.render_roster(manifest, payload["answers"])

    # the business fact must land in the god memory seed (the whole point)
    memory = artifacts["gods/hermes/MEMORY.md"]
    assert "TravelGem" in memory
    # and the Athenaeum Codex index exists per shipped god, ready to ingest
    for god in roster.names():
        entry = next(g for g in roster.gods if g.name == god)
        codex = f"athenaeum/Codex-God-{ie._resolved_display(god, entry, engine)}/INDEX.md"
        assert codex in artifacts, f"missing Codex index for {god}"
    # tenant.json carries the answered business, not a placeholder
    tenant = json.loads(artifacts["tenant.json"])
    assert "TravelGem" in tenant["business_name"]


def test_replay_is_loss_less_against_direct_engine_answers():
    engine, spec, roster = _answered()
    payload = ie.export_answers(engine)

    direct = ie.render_artifacts(engine, spec, roster)
    via_answers = ri.render_roster(ri.load_manifest(), payload["answers"])

    assert direct["gods/hermes/MEMORY.md"] == via_answers["gods/hermes/MEMORY.md"]


def test_replayed_install_stays_inside_the_root_and_ships_no_secrets(tmp_path):
    engine, _spec, _roster = _answered()
    payload = ie.export_answers(engine, install_name="travelgem")
    manifest = ri.load_manifest()
    artifacts = ri.render_roster(manifest, payload["answers"])

    assert ri.check_no_secrets(artifacts) == []
    assert ri.check_pack(manifest) == []

    root = tmp_path / "client"
    # preserve_memory=True is what the /apply endpoint passes: the tree was
    # rendered from this client's answers, so the seed must survive the scrub.
    result = ri.install_roster(root, manifest, artifacts, dry_run=False, scrub=True,
                               preserve_memory=True)

    assert result["written"], "nothing was placed"
    for rel in result["written"]:
        resolved = (root / rel).resolve()
        assert resolved.is_relative_to(root.resolve()), f"escaped root: {rel}"
        assert resolved.exists()
    # the deployed memory seed is the answered one
    assert "TravelGem" in (root / ".hermes/profiles/hermes/MEMORY.md").read_text(encoding="utf-8")


def test_default_scrub_still_blanks_memory_for_a_fielded_roster(tmp_path):
    """The operator path is unchanged: a roster shipped without answers blanks
    MEMORY.md, so nothing of the operator's leaks into a client box."""
    engine, _spec, _roster = _engine()  # empty interview → no client facts
    payload = ie.export_answers(engine)
    manifest = ri.load_manifest()
    artifacts = ri.render_roster(manifest, payload["answers"])

    root = tmp_path / "fielded"
    result = ri.install_roster(root, manifest, artifacts, dry_run=False, scrub=True)

    assert any("MEMORY.md (blanked)" in entry for entry in result["removed"])
    assert (root / ".hermes/profiles/hermes/MEMORY.md").read_text(encoding="utf-8") == ""
