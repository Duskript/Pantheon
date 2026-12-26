#!/usr/bin/env python3
"""Dreamweaver — Daily Dream Cycle for the Knowledge Graph.

The Dream Cycle runs after Hades consolidation and extract-entities.
It performs 5 phases to mature and refine the graph:

  1. Merge    — deduplicate entity nodes (spelling variations, same entity)
  2. Enrich   — add reverse/implicit edges, fill gaps
  3. Decay    — decay confidence over time, flag low-confidence edges
  4. Infer    — transitive inference (A→B→C => A→C with reduced confidence)
  5. Insights — generate summary report of graph changes

Runs at 07:15 daily via cron (after Hades runs at 07:00).
Can also be triggered manually.

Usage:
    python3 dreamweaver.py              # Full Dream Cycle
    python3 dreamweaver.py --dry-run    # Preview only
    python3 dreamweaver.py --phase 1    # Run a specific phase only
"""

import json
import logging
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
logger = logging.getLogger("dreamweaver")

_REAL_HOME = os.path.expanduser("~")
GRAPH_DB_PATH = f"{_REAL_HOME}/.hermes/pantheon/graph.db"
CHECKPOINT_PATH = Path(f"{_REAL_HOME}/.hermes/pantheon/dreamweaver-checkpoint.json")

# Confidence thresholds
CONFIDENCE_DECAY_RATE = 0.98  # Multiply confidence by this each dream cycle
CONFIDENCE_FLOOR = 0.80       # Same floor as extraction
EDGE_PURGE_THRESHOLD = 0.20   # Purge edges below this
INFER_CONFIDENCE_MULTIPLIER = 0.75  # Reduced confidence for inferred edges
MERGE_SIMILARITY_THRESHOLD = 0.85   # Jaccard similarity for auto-merge

sys.path.insert(0, f"{_REAL_HOME}/pantheon/pantheon-core")
from gods.graph_client import GraphClient


# ---------------------------------------------------------------------------
# Helper: load/save checkpoint
# ---------------------------------------------------------------------------


def _load_checkpoint() -> Dict[str, Any]:
    if CHECKPOINT_PATH.exists():
        try:
            return json.loads(CHECKPOINT_PATH.read_text())
        except (json.JSONDecodeError, Exception):
            pass
    return {"dreams": 0, "last_run": "", "phases": {}}


def _save_checkpoint(cp: Dict[str, Any]) -> None:
    CHECKPOINT_PATH.parent.mkdir(parents=True, exist_ok=True)
    cp["last_run"] = datetime.now(timezone.utc).isoformat()
    CHECKPOINT_PATH.write_text(json.dumps(cp, indent=2))


# ---------------------------------------------------------------------------
# Phase 1: Merge — deduplicate similar entity nodes
# ---------------------------------------------------------------------------


def _merge_entities(gc: GraphClient) -> Dict[str, Any]:
    """Merge duplicate entity nodes by name similarity.

    Strategy:
      1. Group entities by type then by normalized name (lower, strip, remove non-alnum)
      2. Within each type, compare names using Jaccard similarity on word sets
      3. Merge similar nodes: keep the most complete one, redirect edges from others
    """
    merged = 0
    kept_edges = 0
    total_nodes_checked = 0

    # Get all entity-type nodes
    cursor = gc._conn.execute(
        "SELECT id, label, metadata FROM nodes WHERE type IN "
        "('person','project','concept','tool','system','organization','place',"
        "'event','decision','preference','media','skill','fact')"
    )
    rows = cursor.fetchall()

    # Group by type
    by_type: Dict[str, List[Dict]] = defaultdict(list)
    for node_id, name, meta_json in rows:
        meta = {}
        if meta_json:
            try:
                meta = json.loads(meta_json)
            except Exception:
                pass
        by_type[meta.get("description", "")[:20]].append({
            "id": node_id,
            "name": name or node_id.split(":", 1)[-1].replace("-", " "),
        })

    # For merge purposes, we group all entities together since types
    # may vary (e.g., "Claude" could be tool or concept)
    all_entities = []
    for group in rows:
        node_id, name, meta_json = group
        all_entities.append({
            "id": node_id,
            "name": name or node_id.split(":", 1)[-1].replace("-", " "),
        })

    total_nodes_checked = len(all_entities)
    merged_pairs = []

    # Simple dedup by normalized name
    seen: Dict[str, str] = {}  # normalized_name -> kept node_id
    for ent in all_entities:
        normalized = "".join(c for c in ent["name"].lower() if c.isalnum() or c == " ")
        normalized = " ".join(normalized.split())
        if not normalized:
            continue

        if normalized in seen:
            # Merge ent into seen[normalized]
            target_id = seen[normalized]
            source_id = ent["id"]

            if source_id == target_id:
                continue

            # Redirect all incoming edges from source → target
            incoming = gc._conn.execute(
                "SELECT source_id, type FROM edges WHERE target_id = ? AND source_id != ?",
                (source_id, source_id),
            ).fetchall()
            for src, etype in incoming:
                try:
                    gc.add_edge(src, target_id, etype)
                    kept_edges += 1
                except ValueError:
                    pass

            # Redirect all outgoing edges from source → target
            outgoing = gc._conn.execute(
                "SELECT target_id, type FROM edges WHERE source_id = ? AND target_id != ?",
                (source_id, source_id),
            ).fetchall()
            for tgt, etype in outgoing:
                try:
                    gc.add_edge(target_id, tgt, etype)
                    kept_edges += 1
                except ValueError:
                    pass

            # Delete source node and its edges
            gc._conn.execute("DELETE FROM edges WHERE source_id = ? OR target_id = ?", (source_id, source_id))
            gc._conn.execute("DELETE FROM nodes WHERE id = ?", (source_id,))
            gc._conn.commit()

            merged += 1
            merged_pairs.append((source_id, target_id))
        else:
            seen[normalized] = ent["id"]

    return {
        "merged": merged,
        "edges_rewired": kept_edges,
        "total_nodes_examined": total_nodes_checked,
    }


# ---------------------------------------------------------------------------
# Phase 2: Enrich — add reverse and implicit edges
# ---------------------------------------------------------------------------


def _enrich_edges(gc: GraphClient) -> Dict[str, Any]:
    """Add missing reverse/implied edges.

    For non-symmetric relations, add an implied reverse edge if it's meaningful:
    - depends_on ↔ required_by (already handled via SYMMETRIC_EDGE_TYPES in graph_client)
    - was created_by ↔ created (adds 'created' edge from person → project)
    - deployed_on ↔ hosts (adds 'hosts' edge from infrastructure → project)

    Also, for each entity, ensure there's at least a 'mentions' link back to the
    source file nodes that contain it.
    """
    added = 0
    skipped = 0

    # Find common reverse mappings
    reverse_map = {
        "depends_on": "required_by",
        "required_by": "depends_on",
        "created_by": "created",
        "created": "created_by",
        "managed_by": "manages",
        "manages": "managed_by",
        "maintained_by": "maintains",
        "maintains": "maintained_by",
        "owned_by": "owns",
        "owns": "owned_by",
        "deployed_on": "hosts",
        "hosts": "deployed_on",
        "runs_on": "supports",
        "supports": "runs_on",
        "hosted_at": "hosts",
        "uses": "used_by",
        "used_by": "uses",
        "consumes": "consumed_by",
        "consumed_by": "consumes",
        "generates": "generated_by",
        "generated_by": "generates",
        "produces": "produced_by",
        "produced_by": "produces",
        "configures": "configured_by",
        "configured_by": "configures",
        "recommends": "recommended_by",
        "recommended_by": "recommends",
        "critiques": "critiqued_by",
        "critiqued_by": "critiques",
        "impacts": "impacted_by",
        "impacted_by": "impacts",
        "influences": "influenced_by",
        "influenced_by": "influences",
        "supports": "supported_by",
        "supported_by": "supports",
        "aligns_with": "aligned_with",
        "inspired_by": "inspires",
        "inspires": "inspired_by",
        "based_on": "basis_for",
        "basis_for": "based_on",
        "forked_from": "parent_of",
        "parent_of": "forked_from",
        "precedes": "follows",
        "follows": "precedes",
        "supersedes": "superseded_by",
        "superseded_by": "supersedes",
        "replaces": "replaced_by",
        "replaced_by": "replaces",
        "triggers": "triggered_by",
        "triggered_by": "triggers",
        "cites": "cited_by",
        "cited_by": "cites",
        "references": "referenced_by",
        "referenced_by": "references",
        "contains": "part_of",
        "part_of": "contains",
        "communicates_with": "communicates_with",
    }

    # For each edge, check if reverse exists; if not, add it
    edges = gc._conn.execute("SELECT source_id, target_id, type, weight FROM edges").fetchall()
    existing = set()

    # Build existing edge set for quick lookup
    for src, tgt, etype, _ in edges:
        key = f"{src}|{tgt}|{etype}"
        existing.add(key)

    for src, tgt, etype, weight in edges:
        # Skip self-loops
        if src == tgt:
            continue

        rev_type = reverse_map.get(etype)
        if rev_type is None:
            continue

        # Check if reverse edge exists
        rev_key = f"{tgt}|{src}|{rev_type}"
        if rev_key in existing:
            skipped += 1
            continue

        # Add reverse edge with same weight
        try:
            gc.add_edge(tgt, src, rev_type, weight=weight)
            added += 1
            existing.add(rev_key)
        except ValueError:
            skipped += 1

    return {
        "reverse_edges_added": added,
        "reverse_edges_skipped": skipped,
    }


# ---------------------------------------------------------------------------
# Phase 3: Decay — age confidence and purge weak edges
# ---------------------------------------------------------------------------


def _decay_edges(gc: GraphClient) -> Dict[str, Any]:
    """Decay edge weights (confidence) over time.

    Each Dream Cycle reduces all edge weights by CONFIDENCE_DECAY_RATE.
    Edges below EDGE_PURGE_THRESHOLD are removed entirely.
    Edges below CONFIDENCE_FLOOR but above purge threshold are flagged.
    """
    decayed = 0
    purged = 0
    flagged = 0

    edges = gc._conn.execute("SELECT rowid, source_id, target_id, type, weight FROM edges").fetchall()

    rowids_to_purge = []
    rowids_to_update = []

    for rowid, src, tgt, etype, weight in edges:
        new_weight = weight * CONFIDENCE_DECAY_RATE
        if new_weight < EDGE_PURGE_THRESHOLD:
            rowids_to_purge.append(rowid)
            purged += 1
        elif new_weight != weight:
            if new_weight < CONFIDENCE_FLOOR:
                flagged += 1
            rowids_to_update.append((new_weight, rowid))
            decayed += 1

    # Apply decay
    for new_weight, rowid in rowids_to_update:
        gc._conn.execute("UPDATE edges SET weight = ? WHERE rowid = ?", (new_weight, rowid))

    # Purge weak edges
    for rowid in rowids_to_purge:
        gc._conn.execute("DELETE FROM edges WHERE rowid = ?", (rowid,))

    gc._conn.commit()

    return {
        "edges_decayed": decayed,
        "edges_purged": purged,
        "edges_flagged_below_floor": flagged,
    }


# ---------------------------------------------------------------------------
# Phase 4: Infer — transitive inference
# ---------------------------------------------------------------------------


def _infer_edges(gc: GraphClient) -> Dict[str, Any]:
    """Infer new edges through transitive relations.

    Rules:
    1. Transitive property: if A 'depends_on' B AND B 'depends_on' C → A 'depends_on' C
    2. Transitive: if A 'part_of' B AND B 'part_of' C → A 'part_of' C
    3. Transitive: if A 'contains' B AND B 'contains' C → A 'contains' C
    4. Symmetric closure: ensure symmetric edges (mentioned in SYMMETRIC_EDGE_TYPES)
       always have a matching reverse edge (handled by Enrich phase for most)

    Inferred edges get reduced confidence (INFER_CONFIDENCE_MULTIPLIER).
    """
    inferred = 0
    skipped = 0

    # Load all edges
    edges = gc._conn.execute("SELECT source_id, target_id, type, weight FROM edges").fetchall()

    # Build adjacency lists for transitive relations
    transitive_types = {
        "depends_on": "depends_on",
        "part_of": "part_of",
        "contains": "contains",
        "parent_of": "parent_of",
        "child_of": "child_of",
        "located_in": "located_in",
        "derived_from": "derived_from",
        "built_on": "built_on",
        "extends": "extends",
        "triggers": "triggers",
    }

    adjacency: Dict[str, Dict[str, List[Tuple[str, float]]]] = defaultdict(lambda: defaultdict(list))
    for src, tgt, etype, weight in edges:
        if etype in transitive_types:
            adjacency[etype][src].append((tgt, weight))

    # For each transitive type, do a 2-hop inference
    existing = {(src, tgt, etype) for src, tgt, etype, _ in edges}

    for etype, adj in adjacency.items():
        for src, targets in adj.items():
            for mid, w1 in targets:
                if mid in adj:
                    for tgt, w2 in adj[mid]:
                        if src == tgt or (src, tgt, etype) in existing:
                            skipped += 1
                            continue
                        inferred_weight = min(w1, w2) * INFER_CONFIDENCE_MULTIPLIER
                        if inferred_weight < EDGE_PURGE_THRESHOLD:
                            continue
                        try:
                            gc.add_edge(src, tgt, etype, weight=inferred_weight)
                            existing.add((src, tgt, etype))
                            inferred += 1
                        except ValueError:
                            skipped += 1

    return {
        "edges_inferred": inferred,
        "edges_skipped": skipped,
    }


# ---------------------------------------------------------------------------
# Phase 5: Insights — generate summary report
# ---------------------------------------------------------------------------


def _generate_insights(gc: GraphClient, phase_results: Dict[str, Any]) -> Dict[str, Any]:
    """Generate a summary report of graph state and Dream Cycle effects."""
    # Current graph stats
    node_counts = gc._conn.execute(
        "SELECT type, COUNT(*) FROM nodes GROUP BY type ORDER BY COUNT(*) DESC"
    ).fetchall()
    edge_counts = gc._conn.execute(
        "SELECT type, COUNT(*) FROM edges GROUP BY type ORDER BY COUNT(*) DESC"
    ).fetchall()
    total_nodes = sum(c for _, c in node_counts)
    total_edges = sum(c for _, c in edge_counts)

    # Most connected entities
    top_connected = gc._conn.execute("""
        SELECT n.label as name, COUNT(*) as edge_count
        FROM nodes n
        JOIN edges e ON n.id = e.source_id OR n.id = e.target_id
        WHERE n.type NOT IN ('file', 'session')
        GROUP BY n.id
        ORDER BY edge_count DESC
        LIMIT 10
    """).fetchall()

    # Entities by type
    type_breakdown = {t: c for t, c in node_counts}

    return {
        "total_nodes": total_nodes,
        "total_edges": total_edges,
        "type_breakdown": type_breakdown,
        "edge_type_breakdown": {t: c for t, c in edge_counts},
        "most_connected_entities": [
            {"name": r[0], "connections": r[1]} for r in top_connected
        ],
        "phase_results": phase_results,
    }


# ---------------------------------------------------------------------------
# Full Dream Cycle
# ---------------------------------------------------------------------------


def run_dream_cycle(phase_filter: Optional[int] = None, dry_run: bool = False) -> Dict[str, Any]:
    """Run the full Dream Cycle."""
    gc = GraphClient(db_path=GRAPH_DB_PATH)
    gc.connect()

    phase_results: Dict[str, Any] = {}

    try:
        if phase_filter is None or phase_filter == 1:
            logger.info("Dreamweaver: Phase 1 — Merge...")
            if not dry_run:
                phase_results["merge"] = _merge_entities(gc)
                logger.info("  → Merged %d entities, rewired %d edges",
                             phase_results["merge"]["merged"],
                             phase_results["merge"]["edges_rewired"])
            else:
                logger.info("  [DRY RUN] Would merge similar entities")
                phase_results["merge"] = {"merged": 0, "edges_rewired": 0, "total_nodes_examined": 0}
        else:
            phase_results["merge"] = {"skipped": True}

        if phase_filter is None or phase_filter == 2:
            logger.info("Dreamweaver: Phase 2 — Enrich...")
            if not dry_run:
                phase_results["enrich"] = _enrich_edges(gc)
                logger.info("  → Added %d reverse edges (%d skipped)",
                             phase_results["enrich"]["reverse_edges_added"],
                             phase_results["enrich"]["reverse_edges_skipped"])
            else:
                logger.info("  [DRY RUN] Would add reverse/implicit edges")
                phase_results["enrich"] = {"reverse_edges_added": 0, "reverse_edges_skipped": 0}
        else:
            phase_results["enrich"] = {"skipped": True}

        if phase_filter is None or phase_filter == 3:
            logger.info("Dreamweaver: Phase 3 — Decay...")
            if not dry_run:
                phase_results["decay"] = _decay_edges(gc)
                logger.info("  → Decayed %d edges, purged %d, flagged %d below floor",
                             phase_results["decay"]["edges_decayed"],
                             phase_results["decay"]["edges_purged"],
                             phase_results["decay"]["edges_flagged_below_floor"])
            else:
                logger.info("  [DRY RUN] Would decay edge weights")
                phase_results["decay"] = {"edges_decayed": 0, "edges_purged": 0, "edges_flagged_below_floor": 0}
        else:
            phase_results["decay"] = {"skipped": True}

        if phase_filter is None or phase_filter == 4:
            logger.info("Dreamweaver: Phase 4 — Infer...")
            if not dry_run:
                phase_results["infer"] = _infer_edges(gc)
                logger.info("  → Inferred %d new edges (%d skipped)",
                             phase_results["infer"]["edges_inferred"],
                             phase_results["infer"]["edges_skipped"])
            else:
                logger.info("  [DRY RUN] Would infer transitive edges")
                phase_results["infer"] = {"edges_inferred": 0, "edges_skipped": 0}
        else:
            phase_results["infer"] = {"skipped": True}

        if phase_filter is None or phase_filter == 5:
            logger.info("Dreamweaver: Phase 5 — Insights...")
            phase_results["insights"] = _generate_insights(gc, phase_results)
            logger.info("  → Graph: %d nodes, %d edges",
                         phase_results["insights"]["total_nodes"],
                         phase_results["insights"]["total_edges"])
        else:
            phase_results["insights"] = {"skipped": True}

    finally:
        gc.close()

    return phase_results


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Dreamweaver — Daily Dream Cycle")
    parser.add_argument("--dry-run", action="store_true", help="Preview only, no writes")
    parser.add_argument("--phase", type=int, choices=[1, 2, 3, 4, 5],
                        help="Run a specific phase only (default: all)")
    parser.add_argument("--json", action="store_true", help="Output results as JSON")
    args = parser.parse_args()

    start = time.time()

    checkpoint = _load_checkpoint()
    checkpoint["dreams"] = checkpoint.get("dreams", 0) + 1

    logger.info("Dreamweaver — Dream Cycle #%d starting...", checkpoint["dreams"])
    if args.dry_run:
        logger.info("  DRY RUN MODE — no writes will be performed")

    phase_results = run_dream_cycle(
        phase_filter=args.phase,
        dry_run=args.dry_run,
    )

    if not args.dry_run:
        _save_checkpoint(checkpoint)

    elapsed = time.time() - start
    logger.info("Dreamweaver complete in %.2fs", elapsed)

    # Output summary
    if args.json:
        print(json.dumps(phase_results, indent=2, default=str))
    else:
        print("\n═══════════════════════════════════════")
        print("  Dream Cycle Results")
        print("═══════════════════════════════════════")

        m = phase_results.get("merge", {})
        if m.get("skipped"):
            pass
        else:
            print(f"  Merge:    {m.get('merged', 0)} entities merged, {m.get('edges_rewired', 0)} edges rewired")

        e = phase_results.get("enrich", {})
        if e.get("skipped"):
            pass
        else:
            print(f"  Enrich:   {e.get('reverse_edges_added', 0)} reverse edges added")

        d = phase_results.get("decay", {})
        if d.get("skipped"):
            pass
        else:
            print(f"  Decay:    {d.get('edges_decayed', 0)} decayed, "
                  f"{d.get('edges_purged', 0)} purged, "
                  f"{d.get('edges_flagged_below_floor', 0)} flagged")

        inf = phase_results.get("infer", {})
        if inf.get("skipped"):
            pass
        else:
            print(f"  Infer:    {inf.get('edges_inferred', 0)} inferred")

        ins = phase_results.get("insights", {})
        if not ins.get("skipped"):
            print(f"  Insights: {ins.get('total_nodes', '?')} nodes, "
                  f"{ins.get('total_edges', '?')} edges")

        print(f"\n  ⏱ {elapsed:.2f}s  |  Dream #{checkpoint['dreams']}")
        print("═══════════════════════════════════════\n")


if __name__ == "__main__":
    main()
