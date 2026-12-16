#!/usr/bin/env python3
"""Report on the Jev shadow gate log (~/.hermes/logs/jev-gate-shadow.jsonl).

Answers the question that decides whether we enforce anything: when Jev disagrees with
the incumbent regex, which side is right — and is agreement high enough that flipping the
gate would be boring rather than risky?

Modes:
    python3 scripts/jev-shadow-report.py                  # cumulative summary
    python3 scripts/jev-shadow-report.py --delta          # + "since last delivery" block
    python3 scripts/jev-shadow-report.py --samples 8      # more disagreement samples
    python3 scripts/jev-shadow-report.py --json           # machine-readable

--delta uses ~/.hermes/state/jev-shadow-report-state.json as a watermark, so each
2-hourly update covers only what is new since the previous one, and the watermark only
advances after the report prints.

Metrics, stated precisely:
  agreement        Jev's keep/drop label vs the Tier A regex verdict. A proxy for
                   correctness, not correctness itself — both sides can be wrong.
  junk precision   On rows carrying an OBJECTIVE junk marker (tool-output JSON, HTML,
                   traceback, wrapped tool result), the share Jev correctly dropped.
  over-filter      Rows the regex dropped but Jev would keep: the failure direction that
                   quietly loses real memories if the gate is enforced too early.

Exit codes: 0 = report written, 2 = no shadow data yet.
"""
from __future__ import annotations

import json
import statistics
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

LOG = Path.home() / ".hermes" / "logs" / "jev-gate-shadow.jsonl"
STATE = Path.home() / ".hermes" / "state" / "jev-shadow-report-state.json"

# Markers that make "this is not a durable memory" objectively true regardless of taste.
JUNK_MARKERS = (
    '{"output"', '{"total_count"', '{"error"', '{"results"', '{"content"', '{"question"',
    '"error":', "<html", "```json", "traceback (most recent call last)",
    "untrusted_tool_result", "<!doctype", "exit_code",
)


def load(path: Path = LOG) -> list[dict]:
    if not path.exists():
        return []
    rows: list[dict] = []
    for line in path.read_text(errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            rows.append(parsed)
    return rows


def pct(part: int, whole: int) -> str:
    return f"{(100.0 * part / whole):.1f}%" if whole else "n/a"


def parse_ts(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def read_state() -> dict:
    try:
        data = json.loads(STATE.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def write_state(rows: list[dict]) -> None:
    last = rows[-1].get("ts") if rows else None
    try:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps({"last_ts": last, "rows": len(rows),
                                     "updated": datetime.now().astimezone().isoformat()}))
    except OSError:
        pass  # a failed watermark only means the next report repeats a window


def is_objective_junk(preview: str) -> bool:
    low = (preview or "").lower()
    return any(marker in low for marker in JUNK_MARKERS)


def admission_section(rows: list[dict], samples: int) -> dict:
    adm = [r for r in rows if r.get("type") == "admission" and "status" not in r]
    errors = [r for r in rows if r.get("type") == "admission" and r.get("status") == "error"]
    if not adm:
        return {"n": 0, "errors": len(errors)}
    agree = sum(1 for r in adm if not r.get("disagrees"))
    jev_only_drop = [r for r in adm if r.get("disagrees") and r.get("jev_decision") == "drop"]
    jev_only_keep = [r for r in adm if r.get("disagrees") and r.get("jev_decision") == "keep"]
    uncertain = [r for r in adm if r.get("jev_decision") == "uncertain"]
    obj = [r for r in adm if is_objective_junk(str(r.get("preview", "")))]
    obj_dropped = sum(1 for r in obj if r.get("jev_decision") == "drop")
    by_type: dict[str, list[float]] = {}
    for r in adm:
        by_type.setdefault(str(r.get("event_type")), []).append(float(r.get("keep_p") or 0))
    lat = [float(r["latency_s"]) for r in adm if r.get("latency_s")]
    return {
        "n": len(adm),
        "errors": len(errors),
        "agree": agree,
        "agreement_rate": round(agree / len(adm), 3),
        "jev_would_drop_pct": pct(sum(1 for r in adm if r.get("jev_decision") == "drop"), len(adm)),
        "regex_drop_pct": pct(sum(1 for r in adm if r.get("regex_drop")), len(adm)),
        "regex_kept_jev_dropped": len(jev_only_drop),
        "regex_dropped_jev_kept": len(jev_only_keep),
        "uncertain": len(uncertain),
        "objective_junk_rows": len(obj),
        "objective_junk_dropped": obj_dropped,
        "junk_precision": round(obj_dropped / len(obj), 3) if obj else None,
        "mean_keep_p_by_event_type": {k: round(statistics.mean(v), 3) for k, v in
                                      sorted(by_type.items(), key=lambda kv: statistics.mean(kv[1]))},
        "latency_p50_s": round(statistics.median(lat), 3) if lat else None,
        "allowance_total": round(sum(float(r.get("allowance") or 0) for r in adm), 6),
        "samples": {"jev_dropped_regex_kept": [
            {"event_type": r.get("event_type"), "keep_p": r.get("keep_p"),
             "category": r.get("category"), "preview": r.get("preview")}
            for r in jev_only_drop[:samples]]},
    }


def turn_section(rows: list[dict]) -> dict:
    """Role-labelled turn sampling: free ground truth for turn-level admission accuracy."""
    turns = [r for r in rows if r.get("type") == "turn" and "status" not in r]
    errors = [r for r in rows if r.get("type") == "turn" and r.get("status") == "error"]
    if not turns:
        return {"n": 0, "errors": len(errors)}
    payload_roles = {"tool", "system"}
    tool_rows = [r for r in turns if str(r.get("role")) in payload_roles]
    narr_rows = [r for r in turns if str(r.get("role")) not in payload_roles]
    tool_ok = sum(1 for r in tool_rows if r.get("jev_decision") == "drop")
    narr_ok = sum(1 for r in narr_rows if r.get("jev_decision") == "keep")
    uncertain = sum(1 for r in turns if r.get("jev_decision") == "uncertain")
    obj_tool = [r for r in tool_rows if is_objective_junk(str(r.get("preview", "")))]
    obj_dropped = sum(1 for r in obj_tool if r.get("jev_decision") == "drop")
    return {
        "n": len(turns),
        "errors": len(errors),
        "tool_turns": len(tool_rows),
        "narrative_turns": len(narr_rows),
        "tool_rejected_rate": round(tool_ok / len(tool_rows), 3) if tool_rows else None,
        "narrative_kept_rate": round(narr_ok / len(narr_rows), 3) if narr_rows else None,
        "accuracy": round((tool_ok + narr_ok) / len(turns), 3),
        "label": "role-based (coarse: narrative turns include mid-task narration)",
        "uncertain": uncertain,
        "junk_precision": round(obj_dropped / len(obj_tool), 3) if obj_tool else None,
        "by_role": dict(Counter(str(r.get("role")) for r in turns)),
    }


def triage_section(rows: list[dict]) -> dict:
    tri = [r for r in rows if r.get("type") == "triage" and "status" not in r]
    errors = [r for r in rows if r.get("type") == "triage" and r.get("status") == "error"]
    if not tri:
        return {"n": 0, "errors": len(errors)}
    # The same log signature is re-triaged every cycle; dedupe by text for the stats so a
    # single recurring failure cannot dominate the bucket distribution.
    seen: dict[str, dict] = {}
    for r in tri:
        seen.setdefault(str(r.get("text"))[:200], r)
    distinct = list(seen.values())
    return {
        "n": len(tri),
        "distinct": len(distinct),
        "errors": len(errors),
        "buckets": dict(Counter(str(r.get("bucket")) for r in distinct)),
        "mean_transient_p": round(statistics.mean(float(r.get("transient_p") or 0)
                                                  for r in distinct), 3),
        "would_escalate": sum(1 for r in distinct if float(r.get("needs_human_p") or 0) >= 0.5),
        "by_kind": dict(Counter(str(r.get("kind")) for r in distinct)),
    }


def main() -> int:
    args = sys.argv[1:]
    samples = 5
    if "--samples" in args:
        samples = int(args[args.index("--samples") + 1])
    want_delta = "--delta" in args
    rows = load()
    if not rows:
        print(f"no shadow data at {LOG} — the gate has not run yet "
              f"(check JEV_GATE=1 in ~/.hermes/.env)")
        return 2

    delta_rows: list[dict] = []
    if want_delta:
        cutoff = parse_ts(str(read_state().get("last_ts") or ""))
        for row in rows:
            ts = parse_ts(str(row.get("ts") or ""))
            if cutoff is None or (ts is not None and ts > cutoff):
                delta_rows.append(row)

    report: dict = {
        "log": str(LOG),
        "rows": len(rows),
        "first_ts": rows[0].get("ts"),
        "last_ts": rows[-1].get("ts"),
        "admission": admission_section(rows, samples),
        "turn": turn_section(rows),
        "triage": triage_section(rows),
    }
    if want_delta:
        report["delta"] = {
            "rows": len(delta_rows),
            "admission": admission_section(delta_rows, samples),
            "turn": turn_section(delta_rows),
            "triage": triage_section(delta_rows),
        }

    if "--json" in args:
        print(json.dumps(report, indent=1))
        if want_delta:
            write_state(rows)
        return 0

    a, t, u = report["admission"], report["triage"], report["turn"]
    d = report.get("delta")
    print("Jev shadow gate — 2h update")
    print(f"window {report['first_ts']} -> {report['last_ts']}  |  {report['rows']} rows total")
    if d is not None:
        if d["rows"]:
            da, dt, du = d["admission"], d["triage"], d["turn"]
            print(f"NEW since last report: {d['rows']} rows "
                  f"({da.get('n', 0)} admission, {du.get('n', 0)} turn, {dt.get('n', 0)} triage)")
            if da.get("n"):
                prec = da["junk_precision"]
                print(f"  new admission judged {da['n']} | agreement {da['agreement_rate']:.0%} | "
                      f"junk precision {prec if prec is not None else 'n/a'}")
        else:
            print("NEW since last report: 0 rows (gate idle — no extraction or no new errors)")
    print()
    print("ADMISSION")
    if not a.get("n"):
        print("  no admission rows yet")
    else:
        prec = a["junk_precision"]
        print(f"  judged {a['n']} ({a['errors']} errors) | agreement "
              f"{a['agreement_rate']:.1%} ({a['agree']}/{a['n']})")
        print(f"  junk precision {prec if prec is not None else 'n/a'} "
              f"({a['objective_junk_dropped']}/{a['objective_junk_rows']} obvious-junk rows dropped)")
        print(f"  jev would drop {a['jev_would_drop_pct']} | regex drops {a['regex_drop_pct']}")
        print(f"  regex kept / jev dropped {a['regex_kept_jev_dropped']} (junk the regex misses)")
        print(f"  regex dropped / jev kept {a['regex_dropped_jev_kept']} (over-filter risk)")
        print(f"  uncertain band {a['uncertain']} | p50 {a['latency_p50_s']}s | "
              f"allowance {a['allowance_total']}")
        print("  keep_p by type: " + ", ".join(f"{k}={v}" for k, v in
                                               a["mean_keep_p_by_event_type"].items()))
        for s in a["samples"]["jev_dropped_regex_kept"]:
            print(f"    - [{s['event_type']}/{s['category']} p={s['keep_p']}] {s['preview'][:85]}")
    print()
    print("TURN SAMPLE (role-labelled ground truth)")
    if not u.get("n"):
        print("  no turn samples yet")
    else:
        print(f"  judged {u['n']} ({u['errors']} errors) | role-label agreement "
              f"{u['accuracy']:.1%} | uncertain {u['uncertain']}")
        print(f"  tool/system turns rejected {u['tool_rejected_rate']} "
              f"({u['tool_turns']} rows) | narrative kept {u['narrative_kept_rate']} "
              f"({u['narrative_turns']} rows)")
        prec = u["junk_precision"]
        print(f"  junk precision {prec if prec is not None else 'n/a'} | roles {u['by_role']}")
        if u["narrative_kept_rate"] is not None and u["narrative_kept_rate"] < 0.5:
            print("  note: narrative rejects are mid-task narration ('fresh workspace', 'file "
                  "missing'), not memories — the role label is the coarse side here")
    print()
    print("TRIAGE")
    if not t.get("n"):
        print("  no triage rows yet")
    else:
        print(f"  {t['n']} judgments, {t['distinct']} distinct failures ({t['errors']} errors)")
        print(f"  buckets {t['buckets']} by source {t['by_kind']}")
        print(f"  mean transient {t['mean_transient_p']} | would escalate "
              f"{t['would_escalate']}/{t['distinct']}")

    if want_delta:
        write_state(rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
