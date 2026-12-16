"""Live evaluation of Jev 1.14 (OpenCode Go System One) against real Pantheon data.

Four measurements, all against production data on this box:

  1. routing      task text -> owning god (ground truth: gods.yaml roles/descriptions)
  2. memory_gate  raw Ichor turn -> "store as durable memory?" + category + importance.
                  Ground truth comes from the turn role: role='tool'/'system' rows are
                  extraction input that must NOT become memories; role='assistant'/
                  'user' narrative turns are the ones that should be kept.
  3. error_triage real ERROR/Traceback lines from ~/.hermes/logs -> failure bucket,
                  transient probability, needs-human probability
  4. mechanics    determinism (same request twice) and question bundling (5 questions
                  in one request vs 5 requests) since each request is priced as one call

Run:
    cd ~/pantheon/tools/jev && set -a && . ~/.hermes/.env && set +a && python3 evals.py
Writes eval_results.json next to this file.
"""
from __future__ import annotations

import json
import os
import random
import re
import sqlite3
import statistics
import sys
import time
from pathlib import Path

import yaml

from jev_client import decide, noul, choice, score

HERE = Path(__file__).resolve().parent
RAW_DB = Path.home() / ".hermes" / "ichor" / "raw_turns.sqlite"
GODS_YAML = Path.home() / "pantheon" / "gods" / "gods.yaml"

MEMORY_CATEGORIES = {
    "fact": "Durable factual state about the system, a project, or an entity",
    "preference": "How Konan wants things done",
    "decision": "A choice that was made and should not be relitigated",
    "commitment": "Work promised but not yet finished",
    "insight": "A reusable lesson, pattern, or causal explanation",
    "blocker": "Something currently preventing progress",
    "follow_up": "A next action that still needs doing",
    "correction": "A fix to something previously recorded wrong",
    "not_a_memory": "Tool output, log line, JSON/HTML payload, or instruction to the agent",
}

ERROR_BUCKETS = {
    "auth": "Invalid, missing or expired credentials, HTTP 401/403, key out of funds",
    "network": "Connection refused, DNS, timeouts reaching a remote host, TLS, websocket drop",
    "dependency": "Missing module, binary, package or import error",
    "schema": "Database constraint, foreign key, bad parameter, migration mismatch",
    "code_bug": "Exception from our own code: TypeError, AttributeError, signature mismatch, index error",
    "delivery": "Notification, chat message or webhook send failed",
    "lifecycle": "Session admission, settlement, teardown, runtime_draining, shutdown race",
    "other": "None of the above",
}

# Hand-labeled golden set: real strings pulled from ~/.hermes/logs, bucket assigned by a
# human reading the message. Used to score the triage gate against something objective.
GOLDEN_ERRORS = [
    ("TypeError: FooteredReply.__new__() missing 1 required positional argument: 'footer'",
     "code_bug"),
    ("RuntimeError: HTTP 401: Your API key is invalid, blocked or out of funds. "
     "Please go visit the portal to sort that out", "auth"),
    ("ModuleNotFoundError: No module named 'hermes_yaml'", "dependency"),
    ("Failed to store event: FOREIGN KEY constraint failed", "schema"),
    ("Failed to store event: bad parameter or other API misuse", "schema"),
    ("httpx.ConnectError: All connection attempts failed", "network"),
    ("hermes_state_runtime.RuntimeStoreError: runtime_draining", "lifecycle"),
    ("[Discord] Discord Gateway WebSocket transport closed (socket_closed, 1/2); forcing reconnect",
     "network"),
    ("ERROR cron.scheduler: Job 'ee73fa3c079b': agent resource teardown exceeded 10.0s; "
     "abandoning cleanup so future runs remain dispatchable", "lifecycle"),
    ("TypeError: can't compare offset-naive and offset-aware datetimes", "code_bug"),
    ("Error: No module named 'mcp'", "dependency"),
    ("Error: [Errno 2] No such file or directory: 'code-review-graph'", "dependency"),
]

# (task, expected god). Expected owner follows gods.yaml roles plus the disambiguation the
# Pantheon actually uses: ops/plumbing -> hermes, new tool design -> hephaestus,
# implementation of an agreed spec -> marvin, independent verification -> hephaestus-qa.
ROUTING_CASES = [
    ("Write a landing page headline set plus a 5-email nurture sequence for the HVAC niche.", "rheta"),
    ("Research what competitors shipped in agent memory this month and synthesize a brief.", "thoth"),
    ("Implement retry logic in ichor_decay.py and write pytest coverage for it.", "marvin"),
    ("Cold-verify this finished build against the spec and run browser acceptance.", "hephaestus-qa"),
    ("Design the design-token system and component spec for the new dashboard.", "iris"),
    ("Score this inbound lead and run the full GPCTBA discovery flow with it.", "mercer"),
    ("Build a new CLI tool that wraps the Resend API for receipt emails.", "hephaestus"),
    ("Write lyrics and a Suno prompt for a synthwave track about Olympus.", "apollo"),
    ("Draft a LinkedIn post about our new agent-memory release and pick the posting time.", "kairos"),
    ("Summarize the latest clinical evidence on GLP-1 tapering.", "caduceus"),
    ("The gateway systemd unit died again; restart it, read the logs, fix the cron schedule.", "hermes"),
    ("Move these files on my desktop and check the local llama-server health.", "mercury"),
    ("Distill the Athenaeum knowledge pages into this week's digest.", "thoth"),
    ("Fix the broken import in the conductor MCP server and open a PR.", "marvin"),
    ("Audit the brand voice across the last 20 social posts and flag off-brand copy.", "kairos"),
    ("Design an agentic workflow template with a human approval gate.", "theoforge-ve"),
]

ROUTER_INSTRUCTIONS = (
    "Which god owns this task? Pantheon rules: system operations, cron, gateway, scheduling, "
    "memory hygiene -> hermes; designing a NEW tool or architecture -> hephaestus; implementing "
    "an agreed spec or fixing existing code -> marvin; independent post-build verification -> "
    "hephaestus-qa; research and synthesis -> thoth; copy and rhetoric -> rheta; visual design "
    "and tokens -> iris; publishing timing and social strategy -> kairos; sales pipeline -> "
    "mercer; songwriting -> apollo; medical content -> caduceus; workflow templates -> "
    "theoforge-ve; desktop-attached node work -> mercury."
)

MEMORY_INSTRUCTIONS = (
    "Is this a durable memory worth storing for future sessions: a fact about Konan's systems "
    "or projects, a decision he made, a preference, a commitment, or a reusable lesson? Answer "
    "no for tool output, log lines, JSON or HTML payloads, grep/read results, retry boilerplate, "
    "error strings, and instructions addressed to the agent."
)


def load_god_criteria() -> dict:
    gods = yaml.safe_load(GODS_YAML.read_text())["gods"]
    crit = {}
    for name, meta in gods.items():
        if meta.get("status") != "active":
            continue
        first = str(meta.get("description", "")).split(".")[0]
        crit[name] = f"{meta.get('role', '')}. {first}"[:200]
    return crit


def eval_routing() -> dict:
    crit = load_god_criteria()
    rows, lat = [], []
    for text, truth in ROUTING_CASES:
        resp = decide(text, {"owner": choice(ROUTER_INSTRUCTIONS, crit)})
        ans = resp["answers"]["owner"]
        rows.append({
            "task": text,
            "truth": truth,
            "pick": ans.get("choice"),
            "confidence": ans.get("confidence"),
            "ok": ans.get("choice") == truth,
            "latency_s": resp["latency_s"],
            "allowance": resp["usage"]["opencode"]["allowance"],
        })
        lat.append(resp["latency_s"])
    right = [r["confidence"] for r in rows if r["ok"]]
    wrong = [r["confidence"] for r in rows if not r["ok"]]
    return {
        "n": len(rows),
        "correct": sum(r["ok"] for r in rows),
        "accuracy": round(sum(r["ok"] for r in rows) / len(rows), 3),
        "mean_latency_s": round(statistics.mean(lat), 3),
        "mean_conf_right": round(statistics.mean(right), 3) if right else None,
        "mean_conf_wrong": round(statistics.mean(wrong), 3) if wrong else None,
        "rows": rows,
    }


def _turn_sample(limit: int = 14) -> list[tuple[str, str, str]]:
    con = sqlite3.connect(f"file:{RAW_DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    q_tool = ("select role, tool_name, content from ichor_raw_turns "
              "where role in ('tool','system') and length(content) between 200 and 4000 "
              "order by random() limit ?")
    q_narr = ("select role, tool_name, content from ichor_raw_turns "
              "where role in ('assistant','user') and length(content) between 400 and 4000 "
              "and content not like '[IMPORTANT: You are running as a scheduled cron job%' "
              "order by random() limit ?")
    picked = [("junk", r["content"], str(r["tool_name"])) for r in con.execute(q_tool, (limit,))]
    picked += [("keep", r["content"], str(r["role"])) for r in con.execute(q_narr, (limit,))]
    con.close()
    return picked


def eval_memory_gate() -> dict:
    sample = _turn_sample()
    rows = []
    for label, text, source in sample:
        resp = decide(text[:8000], {
            "keep": noul(MEMORY_INSTRUCTIONS),
            "category": choice("Which memory category fits best?", MEMORY_CATEGORIES),
            "importance": score("How important is this to remember?",
                                ["trivial", "minor", "useful", "important", "critical"]),
        })
        a = resp["answers"]
        rows.append({
            "label": label,
            "source": source,
            "keep_p": a["keep"]["noul"],
            "category": a["category"].get("choice"),
            "category_conf": a["category"].get("confidence"),
            "importance": a["importance"].get("score"),
            "latency_s": resp["latency_s"],
            "allowance": resp["usage"]["opencode"]["allowance"],
            "preview": text[:100].replace("\n", " "),
        })
    thr = 0.5
    junk_p = [r["keep_p"] for r in rows if r["label"] == "junk"]
    keep_p = [r["keep_p"] for r in rows if r["label"] == "keep"]
    tn = sum(p < thr for p in junk_p)
    tp = sum(p >= thr for p in keep_p)
    return {
        "n": len(rows),
        "threshold": thr,
        "junk_mean_p": round(statistics.mean(junk_p), 3),
        "keep_mean_p": round(statistics.mean(keep_p), 3),
        "junk_rejected": f"{tn}/{len(junk_p)}",
        "keep_accepted": f"{tp}/{len(keep_p)}",
        "accuracy": round((tp + tn) / len(rows), 3),
        "mean_latency_s": round(statistics.mean(r["latency_s"] for r in rows), 3),
        "total_allowance": round(sum(r["allowance"] for r in rows), 6),
        "rows": rows,
    }


ERR_PAT = re.compile(r"(ERROR|Traceback|Exception|FAILED|Error:)")


def _error_sample(limit: int = 20) -> list[str]:
    """Sample real error lines, capped at 2 per module so one noisy failure family
    (session admission/settlement) cannot crowd out the rest of the corpus."""
    sigs: dict[str, str] = {}
    for name in ("errors.log", "agent.log", "gateway.log", "ichor-health.log"):
        path = Path.home() / ".hermes" / "logs" / name
        if not path.exists():
            continue
        with path.open("rb") as fh:
            fh.seek(max(0, path.stat().st_size - 1_500_000))
            blob = fh.read().decode("utf-8", "replace")
        for line in blob.splitlines():
            line = line.strip()
            if len(line) < 45 or not ERR_PAT.search(line):
                continue
            if "Tool terminal returned error" in line:
                continue
            sig = re.sub(r"\d", "#", line)[:100]
            sigs.setdefault(sig, line[:300])
    families: dict[str, int] = {}
    picked: list[str] = []
    for line in sorted(sigs.values(), key=len, reverse=True):
        mod = re.search(r"(?:ERROR|WARNING)\s+([\w.]+):", line)
        key = mod.group(1) if mod else re.split(r"[:\[ (]", line)[0][:30]
        if families.get(key, 0) >= 2:
            continue
        families[key] = families.get(key, 0) + 1
        picked.append(line)
        if len(picked) >= limit:
            break
    random.Random(5).shuffle(picked)
    return picked


def eval_error_triage() -> dict:
    errors = _error_sample()
    rows = []
    for err in errors:
        resp = decide(err, {
            "bucket": choice("What is the failure class?", ERROR_BUCKETS),
            "transient": noul("Is this likely transient and self-healing on retry?"),
            "needs_human": noul("Does fixing this require a human decision or new credentials?"),
        })
        a = resp["answers"]
        rows.append({
            "error": err[:170],
            "bucket": a["bucket"].get("choice"),
            "bucket_conf": a["bucket"].get("confidence"),
            "transient_p": a["transient"]["noul"],
            "human_p": a["needs_human"]["noul"],
            "latency_s": resp["latency_s"],
            "allowance": resp["usage"]["opencode"]["allowance"],
        })
    dist: dict[str, int] = {}
    for r in rows:
        key = str(r["bucket"])
        dist[key] = dist.get(key, 0) + 1
    return {
        "n": len(rows),
        "bucket_distribution": dist,
        "mean_latency_s": round(statistics.mean(r["latency_s"] for r in rows), 3),
        "total_allowance": round(sum(r["allowance"] for r in rows), 6),
        "low_confidence": sum(1 for r in rows if (r["bucket_conf"] or 0) < 0.6),
        "rows": rows,
    }


def eval_mechanics() -> dict:
    state = ("Cron job 'Ichor Decay — Ebbinghaus' failed with TypeError: can't compare "
             "offset-naive and offset-aware datetimes at ichor_decay.py:124. "
             "135 prior runs completed.")
    qs = {
        "is_failure": noul("Is this a failure that needs action?"),
        "bucket": choice("What failure class is it?", ERROR_BUCKETS),
        "severity": score("How severe?", ["cosmetic", "annoying", "degraded", "broken", "outage"]),
    }
    first = decide(state, qs)
    second = decide(state, qs)
    five = {**qs,
            "needs_human": noul("Does this need a human?"),
            "is_regression": noul("Is this a regression from a previous run?")}
    t0 = time.monotonic()
    bundled = decide(state, five)
    bundled_s = round(time.monotonic() - t0, 3)
    t0 = time.monotonic()
    for q in five.values():
        decide(state, {"single": q})
    split_s = round(time.monotonic() - t0, 3)
    return {
        "deterministic_answers": first["answers"] == second["answers"],
        "first_answers": first["answers"],
        "second_answers": second["answers"],
        "bundled_5q_latency_s": bundled_s,
        "split_5x1q_latency_s": split_s,
        "bundled_allowance": bundled["usage"]["opencode"]["allowance"],
        "single_q_allowance": first["usage"]["opencode"]["allowance"],
    }


def eval_error_golden() -> dict:
    """Score the triage gate against the hand-labeled golden set."""
    rows = []
    for err, truth in GOLDEN_ERRORS:
        resp = decide(err, {"bucket": choice("What is the failure class?", ERROR_BUCKETS)})
        ans = resp["answers"]["bucket"]
        rows.append({
            "error": err[:120],
            "truth": truth,
            "pick": ans.get("choice"),
            "confidence": ans.get("confidence"),
            "ok": ans.get("choice") == truth,
        })
    return {
        "n": len(rows),
        "correct": sum(r["ok"] for r in rows),
        "accuracy": round(sum(r["ok"] for r in rows) / len(rows), 3),
        "rows": rows,
    }


def eval_volume() -> dict:
    """Real extraction volume: how much of the Ichor turn stream is tool/system payload
    that a Jev admission gate would filter before it reaches the extractor."""
    con = sqlite3.connect(f"file:{RAW_DB}?mode=ro", uri=True)
    stats = {}
    for role in ("tool", "system", "assistant", "user"):
        n, chars = con.execute(
            "select count(*), coalesce(sum(length(content)),0) from ichor_raw_turns where role=?",
            (role,)).fetchone()
        stats[role] = {"turns": n, "chars": chars, "approx_tokens": chars // 4}
    con.close()
    total = sum(v["turns"] for v in stats.values())
    payload = stats["tool"]["turns"] + stats["system"]["turns"]
    payload_tokens = stats["tool"]["approx_tokens"] + stats["system"]["approx_tokens"]
    all_tokens = sum(v["approx_tokens"] for v in stats.values())
    return {
        "roles": stats,
        "total_turns": total,
        "payload_turns": payload,
        "payload_share_of_turns": round(payload / total, 3),
        "payload_share_of_tokens": round(payload_tokens / all_tokens, 3),
        "filterable_tokens": payload_tokens,
    }


def main() -> int:
    out: dict = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                 "model": os.environ.get("JEV_MODEL", "jev-1.14")}
    for name, fn in (("routing", eval_routing),
                     ("memory_gate", eval_memory_gate),
                     ("error_triage", eval_error_triage),
                     ("error_golden", eval_error_golden),
                     ("volume", eval_volume),
                     ("mechanics", eval_mechanics)):
        print(f"== {name} ...", flush=True)
        try:
            out[name] = fn()
        except Exception as exc:  # noqa: BLE001 - an eval must record its own failure
            out[name] = {"error": f"{type(exc).__name__}: {exc}"}
        summary = {k: v for k, v in out[name].items() if k not in ("rows", "first_answers",
                                                                  "second_answers")}
        print(json.dumps(summary, indent=1), flush=True)
    (HERE / "eval_results.json").write_text(json.dumps(out, indent=1))
    print(f"\nwrote {HERE / 'eval_results.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
