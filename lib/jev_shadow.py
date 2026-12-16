"""Jev 1.14 shadow gates for Pantheon (measurement-only, phase 1).

Purpose: run the Jev decision model *next to* the existing regex heuristics and
record both verdicts, without changing behaviour. After ~48h of shadow data we
can answer "does Jev disagree with the regex, and is it right when it does?"

Two shadow gates:
  shadow_admission(events)  - called from Tier A extraction (lib/ichor_tier_a.py).
                              Records, per candidate event, the regex junk verdict
                              next to Jev's keep/drop call + category + probability.
  shadow_triage(job/line)   - called from scripts/jev-triage-shadow.py for cron
                              failures and log error signatures. Records bucket,
                              transient probability and needs-human probability.

Enabling:
  JEV_GATE=1              master switch (absent/0 = complete no-op, zero cost)
  JEV_SHADOW_MAX=25       max Jev calls per process run (protects cron latency)
  JEV_SHADOW_SAMPLE=1.0   fraction of candidates to sample
  JEV_SHADOW_LOG=...      default ~/.hermes/logs/jev-gate-shadow.jsonl

Every failure is swallowed and logged as {"status":"error"}; a shadow gate must
never break extraction or a cron run.
"""
from __future__ import annotations

import json
import os
import random
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional

_HERE = Path(__file__).resolve().parent
_JEV_DIR = _HERE.parent / "tools" / "jev"
if str(_JEV_DIR) not in sys.path:
    sys.path.insert(0, str(_JEV_DIR))

TRUE_VALUES = {"1", "true", "yes", "on"}
ENV_FILE = Path.home() / ".hermes" / ".env"
DEFAULT_LOG = Path.home() / ".hermes" / "logs" / "jev-gate-shadow.jsonl"

_state: Dict[str, Any] = {"calls": 0, "max": -1, "logged_budget": False, "env": None}


def _env_file_values() -> Dict[str, str]:
    """JEV_* settings from ~/.hermes/.env, cached per process.

    The gateway process is long-lived: it reads EnvironmentFile at start, so a flag
    added afterwards is absent from os.environ until a restart. Falling back to the
    file means the shadow gate can be turned on without bouncing every god gateway.
    """
    if _state["env"] is None:
        values: Dict[str, str] = {}
        try:
            for raw in ENV_FILE.read_text(errors="replace").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                key = key.strip()
                if key.startswith("JEV_"):
                    values[key] = val.strip().strip('"').strip("'")
        except OSError:
            values = {}
        _state["env"] = values
    return _state["env"]


def _setting(name: str, default: str = "") -> str:
    """os.environ wins, then ~/.hermes/.env, then the default."""
    value = os.environ.get(name)
    if value is None or value == "":
        value = _env_file_values().get(name, default)
    return value


def enabled() -> bool:
    """Master switch. Deliberately cheap so hot paths can call it freely."""
    return _setting("JEV_GATE", "").strip().lower() in TRUE_VALUES


def _budget() -> int:
    if _state["max"] < 0:
        try:
            _state["max"] = int(_setting("JEV_SHADOW_MAX", "25"))
        except ValueError:
            _state["max"] = 25
    return int(_state["max"])


def _log_path() -> Path:
    raw = _setting("JEV_SHADOW_LOG", "").strip()
    return Path(raw).expanduser() if raw else DEFAULT_LOG


def _sample_rate() -> float:
    try:
        return max(0.0, min(1.0, float(_setting("JEV_SHADOW_SAMPLE", "1.0"))))
    except ValueError:
        return 1.0


def _write(record: Mapping[str, Any]) -> None:
    record = dict(record)
    record.setdefault("ts", time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    record["model"] = _setting("JEV_MODEL", "jev-1.14")
    path = _log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except Exception:  # noqa: BLE001 - logging must never raise
        pass


def _over_budget() -> bool:
    if _state["calls"] >= _budget():
        if not _state["logged_budget"]:
            _write({"type": "budget", "status": "exhausted", "calls": _state["calls"]})
            _state["logged_budget"] = True
        return True
    return False


def shadow_admission(
    events: Iterable[Mapping[str, Any]],
    session_id: str = "",
    god_name: str = "",
    source: str = "tier_a",
) -> int:
    """Shadow-judge candidate events for memory admission. Returns calls made.

    `events` are Tier A event dicts (must carry `raw_text` and `event_type`).
    Records one JSONL row per judged event with both verdicts so the report can
    compute disagreement and, later, which side was right.
    """
    if not enabled():
        return 0
    rate = _sample_rate()
    made = 0
    for ev in events:
        if _over_budget():
            break
        if rate < 1.0 and random.random() > rate:
            continue
        raw = str(ev.get("raw_text") or "")
        if not raw.strip():
            continue
        regex_drop = bool(ev.get("_jev_regex_drop", False))
        try:
            from pantheon_adapter import admit_turn  # noqa: PLC0415 - optional dep path

            verdict = admit_turn(raw)
            _state["calls"] += 1
            made += 1
            jev_drop = verdict["decision"] == "drop"
            _write({
                "type": "admission",
                "source": source,
                "session_id": session_id,
                "god": god_name,
                "event_type": ev.get("event_type"),
                "regex_drop": regex_drop,
                "jev_decision": verdict["decision"],
                "keep_p": verdict["keep_p"],
                "category": verdict["category"],
                "category_confidence": verdict.get("category_confidence"),
                "disagrees": jev_drop != regex_drop,
                "preview": raw[:160].replace("\n", " "),
                "latency_s": verdict.get("latency_s"),
                "allowance": verdict.get("allowance"),
            })
        except Exception as exc:  # noqa: BLE001 - shadow must fail soft
            _write({"type": "admission", "status": "error",
                    "error": f"{type(exc).__name__}: {exc}"[:300],
                    "session_id": session_id, "god": god_name})
    return made


def shadow_triage(text: str, kind: str = "cron", ref: str = "") -> Optional[Dict[str, Any]]:
    """Shadow-triage one failure string. Returns the verdict, or None when disabled."""
    if not enabled() or not (text or "").strip():
        return None
    if _over_budget():
        return None
    try:
        from pantheon_adapter import classify_error  # noqa: PLC0415 - optional dep path

        verdict = classify_error(text)
        _state["calls"] += 1
        _write({
            "type": "triage",
            "kind": kind,
            "ref": ref,
            "bucket": verdict["bucket"],
            "bucket_confidence": verdict.get("bucket_confidence"),
            "transient_p": verdict.get("transient_p"),
            "needs_human_p": verdict.get("needs_human_p"),
            "severity": verdict.get("severity"),
            "latency_s": verdict.get("latency_s"),
            "text": text[:240].replace("\n", " "),
        })
        return verdict
    except Exception as exc:  # noqa: BLE001 - shadow must fail soft
        _write({"type": "triage", "kind": kind, "ref": ref, "status": "error",
                "error": f"{type(exc).__name__}: {exc}"[:300],
                "text": text[:240].replace("\n", " ")})
        return None


def shadow_turn(role: str, content: str, source: str = "raw_turn") -> Optional[Dict[str, Any]]:
    """Shadow-judge one raw conversation turn for admission (turn-level sampling).

    Tier A only produces events when extraction runs, which can be idle for hours. Sampling
    raw turns keeps a steady accuracy stream: `role` is free ground truth — tool/system
    output must not become a memory, assistant/user narrative mostly should.
    """
    if not enabled() or not (content or "").strip():
        return None
    if _over_budget():
        return None
    try:
        from pantheon_adapter import admit_turn  # noqa: PLC0415 - optional dep path

        verdict = admit_turn(content)
        _state["calls"] += 1
        _write({
            "type": "turn",
            "source": source,
            "role": role,
            "chars": len(content),
            "jev_decision": verdict["decision"],
            "keep_p": verdict["keep_p"],
            "category": verdict["category"],
            "category_confidence": verdict.get("category_confidence"),
            "preview": content[:160].replace("\n", " "),
            "latency_s": verdict.get("latency_s"),
            "allowance": verdict.get("allowance"),
        })
        return verdict
    except Exception as exc:  # noqa: BLE001 - shadow must fail soft
        _write({"type": "turn", "status": "error",
                "error": f"{type(exc).__name__}: {exc}"[:300], "role": role})
        return None


def pending_calls() -> int:
    """Calls spent in this process, for logging from the caller."""
    return int(_state["calls"])
