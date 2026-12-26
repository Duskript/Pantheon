#!/usr/bin/env python3
"""Supplemental probe: does the `athenaeum` lane surface notes for note-shaped queries?

The 70-query golden set (scripts/ichor_recall_eval.py) was built from Ichor
entities and life facts — Pantheon names, people, projects. It contains no
queries whose answer lives in an Athenaeum note, which is why the lane's
addition measured as a flat delta (hit@1 0.8429 both ways).

This probe covers that blind spot with 10 hand-written queries where the
expected artifact is a specific note path. For each query it reports whether
the expected note landed in top-5 with the default lanes only, and with
`athenaeum` appended.

Usage:
    PYTHONPATH=/home/konan/.hermes/vendor/zvec:/home/konan/pantheon \
      /usr/local/lib/hermes-agent/venv/bin/python3 scripts/ichor_athenaeum_lane_probe.py
"""
from __future__ import annotations

import sys
from pathlib import Path

PANTHEON = Path("/home/konan/pantheon")
if str(PANTHEON) not in sys.path:
    sys.path.insert(0, str(PANTHEON))

from lib.ichor_hybrid import HybridScorer  # noqa: E402

BASE_LANES = ["fts5", "graph", "reference", "warm", "claims"]
WITH_ATH = BASE_LANES + ["athenaeum"]

# (query, expected note path)
PROBES = [
    ("conductor v2 runbook nine mcp endpoints eight services",
     "Codex-Pantheon/distilled/concepts/conductor-v2-operational.md"),
    ("cron job silent response pattern exit code",
     "Codex-Forge/distilled/concepts/cron-job-silent-response-pattern.md"),
    ("pantheon inbox check script location",
     "Codex-Pantheon/distilled/concepts/pantheon-inbox-check-script.md"),
    ("what does AGENTS.md say about broken wikilinks and orphan pages",
     "AGENTS.md"),
    ("athenaeum master index navigation rules",
     "INDEX.md"),
    ("ichor memory system levels hot warm cold",
     "Codex-Pantheon/INDEX.md"),
    ("sparse article health check below 200 words",
     "AGENTS.md"),
    ("link-index.py doc_links table schema",
     "AGENTS.md"),
    ("pantheon constitution knowledge document",
     "Codex-Pantheon/constitution/KNOWLEDGE.md"),
    ("agent knowledge layer patterns research",
     "Codex-Pantheon/distilled/research/agent-knowledge-layer-patterns.md"),
]


def _run(scorer: HybridScorer, query: str, lanes: list[str]) -> list[dict]:
    res = scorer.retrieve(query, limit=10, backends=lanes)
    return res.get("results", []) or []


def main() -> int:
    scorer = HybridScorer()
    hits_base = hits_ath = 0
    print(f"{'query':52} {'base':>8} {'+ath':>8}  lane-of-hit")
    print("-" * 92)
    for query, expect in PROBES:
        base = _run(scorer, query, BASE_LANES)
        with_ath = _run(scorer, query, WITH_ATH)
        b_rank = next((i for i, r in enumerate(base[:5], 1)
                       if r.get("source") == expect or r.get("id") == f"athenaeum:{expect}"), None)
        a_rank = next((i for i, r in enumerate(with_ath[:5], 1)
                       if r.get("source") == expect or r.get("id") == f"athenaeum:{expect}"), None)
        hits_base += bool(b_rank)
        hits_ath += bool(a_rank)
        lane = ""
        if a_rank:
            lane = with_ath[a_rank - 1].get("backend", "")
        print(f"{query[:52]:52} {str(b_rank or '-'):>8} {str(a_rank or '-'):>8}  {lane}")
    print("-" * 92)
    print(f"top-5 hits: default={hits_base}/{len(PROBES)}  with athenaeum={hits_ath}/{len(PROBES)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
