"""Pantheon-side adapters that turn Jev 1.14 into callable gates.

Jev is a System One decision model: it does not chat, it answers typed questions about
a `state` string with calibrated probabilities. That makes it a drop-in replacement for
the *judgment* half of Pantheon's heuristics, at ~0.3s and $0.04 per million input
tokens (output is free).

Nothing here talks to a model registry or a provider block in config.yaml: the
OpenCode Go chat protocol rejects `jev-1.14` with `ModelProtocolUnsupported`, so this
must be called as an HTTP tool from plugins, cron scripts and gate classes.

Adapters:
    admit_turn(raw_text)      -> should this turn reach the memory extractor?
    classify_error(line)      -> (bucket, transient_p, needs_human_p)
    route_task(text, gods)    -> (god, confidence)
    rerank(query, candidates) -> ordered candidate keys + probabilities
    evict_memory(item)        -> keep probability for an eviction pass
"""
from __future__ import annotations

from typing import Iterable, Mapping, Sequence

from jev_client import decide, noul, choice, score

ADMIT_INSTRUCTIONS = (
    "Is this a durable memory worth storing for future sessions: a fact about Konan's "
    "systems or projects, a decision he made, a preference, a commitment, or a reusable "
    "lesson? Answer no for tool output, log lines, JSON or HTML payloads, grep/read "
    "results, retry boilerplate, error strings, and instructions addressed to the agent."
)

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
    "code_bug": "Exception from our own code: TypeError, AttributeError, signature mismatch",
    "delivery": "Notification, chat message or webhook send failed",
    "lifecycle": "Session admission, settlement, teardown, runtime_draining, shutdown race",
    "other": "None of the above",
}

MAX_STATE_CHARS = 60_000  # Jev's window is 64k tokens; stay well inside it per call.


def admit_turn(raw_text: str, keep_at: float = 0.5, drop_at: float = 0.35) -> dict:
    """Extraction admission with a hysteresis band.

    Probabilities jitter a couple of points between identical calls, so a single
    threshold at 0.5 flip-flops. Values inside [drop_at, keep_at) are reported as
    `uncertain` and the caller should keep whatever its cheaper heuristic said.
    """
    text = (raw_text or "")[:MAX_STATE_CHARS]
    if not text.strip():
        return {"decision": "drop", "keep_p": 0.0, "category": "not_a_memory",
                "reason": "empty"}
    resp = decide(text, {
        "keep": noul(ADMIT_INSTRUCTIONS),
        "category": choice("Which memory category fits best?", MEMORY_CATEGORIES),
    })
    p = resp["answers"]["keep"]["noul"]
    cat_ans = resp["answers"]["category"]
    decision = "keep" if p >= keep_at else ("drop" if p < drop_at else "uncertain")
    return {
        "decision": decision,
        "keep_p": p,
        "category": cat_ans.get("choice"),
        "category_confidence": cat_ans.get("confidence"),
        "latency_s": resp["latency_s"],
        "allowance": resp["usage"]["opencode"]["allowance"],
    }


def classify_error(line: str) -> dict:
    """Failure triage for cron/health reports: bucket + escalation signals."""
    resp = decide((line or "")[:MAX_STATE_CHARS], {
        "bucket": choice("What is the failure class?", ERROR_BUCKETS),
        "transient": noul("Is this likely transient and self-healing on retry?"),
        "needs_human": noul("Does fixing this need a human decision or new credentials?"),
        "severity": score("How severe is this?", ["cosmetic", "annoying", "degraded",
                                                  "broken", "outage"]),
    })
    a = resp["answers"]
    return {
        "bucket": a["bucket"].get("choice"),
        "bucket_confidence": a["bucket"].get("confidence"),
        "probabilities": a["bucket"].get("probabilities"),
        "transient_p": a["transient"]["noul"],
        "needs_human_p": a["needs_human"]["noul"],
        "severity": a["severity"].get("score"),
        "latency_s": resp["latency_s"],
    }


def route_task(task: str, gods: Mapping[str, str], rules: str = "") -> dict:
    """Pick the owning god. `gods` maps god name -> one-line role description."""
    instructions = ("Which god owns this task?" + (f" Rules: {rules}" if rules else ""))
    resp = decide(task[:MAX_STATE_CHARS], {"owner": choice(instructions, dict(gods))})
    a = resp["answers"]["owner"]
    return {
        "god": a.get("choice"),
        "confidence": a.get("confidence"),
        "probabilities": a.get("probabilities"),
        "latency_s": resp["latency_s"],
    }


def rerank(query: str, candidates: Sequence[tuple[str, str]],
           max_candidates: int = 16) -> dict:
    """Learned rerank without a cross-encoder: one `choice` over candidate keys.

    candidates: [(key, text)] where key is a short stable id (e.g. memory rowid).
    Jev scores are a softmax over keys, so this ranks the whole set in one request,
    which is the gap `lib/ichor_rerank.py` currently leaves at heuristic-only.
    """
    pool = [(str(k), str(t)[:600]) for k, t in candidates][:max_candidates]
    if not pool:
        return {"order": [], "probabilities": {}}
    crit = {k: t for k, t in pool}
    resp = decide(
        f"Query: {query}\n\nCandidates:\n" + "\n".join(f"- {k}: {t}" for k, t in pool),
        {"best": choice("Which candidate actually answers the query best?", crit)},
    )
    a = resp["answers"]["best"]
    probs = a.get("probabilities") or {}
    order = [k for k, _ in sorted(probs.items(), key=lambda kv: kv[1], reverse=True)]
    return {
        "best": a.get("choice"),
        "confidence": a.get("confidence"),
        "order": order,
        "probabilities": probs,
        "latency_s": resp["latency_s"],
    }


def evict_memory(content: str, proof_count: int = 1, days_unused: float = 0.0) -> dict:
    """Eviction pass judgment: is this still worth keeping in hot storage?"""
    state = (f"Memory: {content[:2000]}\n\n"
             f"Proof count: {proof_count}. Days since last access: {days_unused:.1f}.")
    resp = decide(state, {
        "keep": noul("Should this memory stay in hot storage rather than be evicted?"),
        "score": score("How valuable is it?", ["worthless", "low", "medium", "high",
                                               "essential"]),
    })
    a = resp["answers"]
    return {"keep_p": a["keep"]["noul"], "value": a["score"].get("score"),
            "latency_s": resp["latency_s"]}


__all__: Iterable[str] = ("admit_turn", "classify_error", "route_task", "rerank",
                          "evict_memory")
