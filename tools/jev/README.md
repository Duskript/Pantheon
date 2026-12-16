# Jev 1.14 in Pantheon — capability memo + live eval

**Date:** 2026-12-06 · **Model:** `jev-1.14` (OpenCode Go) · **Status:** client + adapters working, evals run against live data

## 1. What Jev actually is

`jev-1.14` is **not a chat model**. It is a *System One decision model* on OpenCode Go: you send a
`state` (text or structured state, 64k ctx, text + PNG/JPEG) and a set of **typed questions**, and it
returns calibrated numbers instead of prose.

| Property | Value |
|---|---|
| Endpoint | `POST https://opencode.ai/inference/go/systemone/v1/systemone` |
| Question types | `noul` (P(pass) 0–1), `choice` (softmax over criteria keys), `score` (rubric position) |
| Tools / reasoning | none — no tool calls, no chain-of-thought, no system prompt, no temperature |
| Context | 64,000 tokens (`gemini-decision-1` 262k incl. audio/video/PDF, `gpt-6-luna-decision` 1.05M) |
| Price | $0.042 / 1M input, **output free**; listed cost per call ≈ $0.0000165 |
| Latency (measured here) | **0.25–0.33 s** per call |
| Session header | not required for decision endpoints (unlike chat models) |
| Hermes provider | **not usable as `model:`** — chat protocol returns `400 ModelProtocolUnsupported`; call it as an HTTP tool |

Correct request shape (the docs' `noul` example is the only one that is fully specified):

```json
{"model":"jev-1.14",
 "state":"My order arrived late and the item is damaged. I want a refund.",
 "questions":{
   "is_urgent":{"type":"noul","instructions":"Does this require urgent attention?"},
   "department":{"type":"choice","instructions":"Which team?",
     "criteria":{"returns":"Refunds/damaged items","shipping":"Late or lost packages",
                 "billing":"Charges or invoices"}},
   "frustration":{"type":"score","instructions":"How frustrated?",
     "criteria":["Calm","Frustrated","Very angry"]}}}
```

`criteria` sits **next to** `instructions`, not inside the type object — nesting it under
`choice`/`score` returns a misleading `422 ... criteria: Field required`. `choice` answers come
back as `{"choice": "<key>", "confidence": p, "probabilities": {...}}`; `score` as a normalised
0–1 position plus a `legend`.

## 2. Files

| File | Purpose |
|---|---|
| `jev_client.py` | minimal HTTP client (`decide`, `noul`, `choice`, `score`, `answer_text`) |
| `pantheon_adapter.py` | Pantheon-shaped gates: `admit_turn`, `classify_error`, `route_task`, `rerank`, `evict_memory` |
| `evals.py` | live eval harness over real Pantheon data (routing / memory gate / error triage / mechanics) |
| `eval_results.json` | latest run, raw rows included |

Run: `cd ~/pantheon/tools/jev && set -a && . ~/.hermes/.env && set +a && python3 evals.py`

## 3. Measured results (real data, 2026-12-06)

| Gate | Dataset | Result | Latency |
|---|---|---|---|
| God routing | 16 real-shaped tasks, ground truth from `gods.yaml` | **15/16 = 93.8 %** top-1 over 13 gods | 0.28 s |
| Memory admission | 14 real tool/system turns + 14 real narrative turns from `raw_turns.sqlite` | **14/14 payloads rejected** (mean p 0.08); 8/14 narrative kept (rejected ones are session chatter) | 0.31 s |
| Error triage (golden) | 12 hand-labelled real log strings | **12/12 buckets correct** | 0.29 s |
| Error triage (live sample) | 14 real distinct log lines, 7 buckets used | no low-confidence answers under 0.6 | 0.32 s |
| Mechanics | 5 questions bundled in 1 call vs 5 calls | **0.28 s vs 1.36 s (4.9×)**; same allowance | — |
| Determinism | identical request twice | **labels identical**, probabilities jitter ±0.04 | — |

Calibration is the interesting part: routing was right at mean confidence 0.97 and wrong at 0.85;
a genuinely ambiguous task ("restart the gateway…") came back at 0.39. That makes the confidence
number usable as an escalation trigger, not decoration.

Extraction volume actually flowing today (`raw_turns.sqlite`, 6,397 turns):

- tool + system turns = **51.8 % of turns but 89.7 % of tokens** (2.72 M of 3.03 M)
- a Jev admission gate rejecting 93–100 % of that payload is the single biggest quality win available:
  it is exactly the input that produced the 43,192 junk `commitment` rows and the recurring
  "Vercel 404 page stored as a commitment" pattern the Forge keeps flagging.

## 4. Where it fits Pantheon (ranked)

1. **Extraction admission — `lib/ichor_tier_a.py`**
   Replace/augment `_is_junk_blocker()` + `_alpha_ratio()` with `admit_turn()`. Cheap regex stays as
   the first pass; Jev decides the ambiguous middle. Kills the junk-memory class at the source and
   cuts 90 % of extractor tokens.
2. **Gate pipeline — `lib/ichor_gates.py`**
   The `BaseGate` → `GateResult` contract takes a `DecisionGate` cleanly: one typed question per
   RALPH phase instead of threshold heuristics. Bundled questions mean one 0.3 s call per phase.
3. **Cron / health triage — `pantheon-core/gods/athenaeum_triage.py` + cron scheduler**
   12/12 on the golden set: bucket + `transient_p` + `needs_human_p` lets the scheduler retry band
   auto-retry and escalate only what needs a human, instead of `last_status=error` with no signal.
4. **Rerank — `lib/ichor_rerank.py`**
   Module is heuristic-only today ("no model download in the default path"). `rerank()` gives a
   learned ordering over 16 candidates in one `choice` call, no cross-encoder, no GPU, 0.3 s.
5. **Eviction — `lib/ichor_eviction.py` / `ichor_decay.py`**
   `evict_memory()` scores keep-probability + value so decay stops deleting high-value rows on age alone.
6. **Routing prefilter — Hermes handoff/route path**
   93.8 % top-1 at 0.3 s means a task can be attributed to a god *before* an agent session is
   spawned; low confidence (<0.5) falls back to the current LLM router.
7. **Notification severity — digest/bell path**
   `noul("should this interrupt Konan?")` + `score(severity)` as a cheap pre-filter in front of the
   digest, so the bell only fires for real signal. (Not yet evaluated — needs a labelled set.)
8. **Visual QA — `hephaestus-qa` gates**
   Jev 1.14 takes PNG/JPEG (64k ctx); `gemini-decision-1` adds audio/video/PDF at 262k for
   "does this screenshot actually show the shipped feature?" checks.

## 5. Constraints to design around

- **No tools, no reasoning.** It judges; it cannot look anything up. Feed it the evidence.
- **64k ctx, ~60k chars of state.** Long reports (`Dawn Patrol`, Hades markdown) must be chunked or
  the decision moved to `gpt-6-luna-decision` (1.05M ctx).
- **Not a fleet model.** Chat protocol rejects it, so it lives in code paths (gates, cron, plugins),
  not in `gods.yaml` model fields.
- **Probability jitter ±0.04.** Use hysteresis bands (`keep_at=0.5`, `drop_at=0.35`) rather than a
  single cut point; `admit_turn` already does this.
- **`limited_regions: true`, `zdr: true`.** Requests from US/EU; no training on data. Gemini/GPT
  decision variants are **not** ZDR.
- **Monthly Go allowance $10** on this plan at list price; at $0.000016/call that is ~600 k calls.

## 6. Recommended next step

Wire **#1 and #3 only** (extraction admission + cron error triage), behind an env flag
`JEV_GATE=1`, with `admit_turn` shadow-logging its decision next to the current regex verdict for
48 h. Compare junk rate and extractor token spend, then flip the enforcement flag. Everything else
in §4 stays a proposal until that shadow run says the gate is safe.

Files are uncommitted on `feat/recursive-loop-phase0-1-and-l2-drainer` (`?? tools/jev/`).

## 7. Phase 1 wired (2026-12-06) — shadow mode, nothing enforced

Option A shipped: both gates now run **next to** the existing heuristics and log their verdicts.
Zero behaviour change; verified by extracting the same text with `JEV_GATE=0` and `JEV_GATE=1` into
two scratch DBs — stored rows were byte-identical (`blocker, blocker, decision`).

| Piece | Path | What it does |
|---|---|---|
| Shadow gate library | `lib/jev_shadow.py` | `shadow_admission()`, `shadow_triage()`, JSONL log, per-process call budget, fail-soft |
| Tier A hook | `lib/ichor_tier_a.py::_shadow_jev_admission` | Judges every extracted event before `_drop_junk_blockers` runs; logs regex verdict next to Jev's |
| Triage script | `scripts/jev-triage-shadow.py` | Cron failures from `~/.hermes/cron/jobs.json` + recent distinct log error signatures |
| Report | `scripts/jev-shadow-report.py` | Agreement rate, "junk the regex misses", bucket distribution, escalation count |
| Cron wrappers | `~/.hermes/scripts/jev-triage-shadow.py`, `jev-shadow-report.py` | Bridge to the repo scripts (cron resolves `script` under `~/.hermes/scripts/`) |

Switches (in `~/.hermes/.env`, read live with a file fallback so no gateway restart is needed):

```
JEV_GATE=1            # master switch; 0 = complete no-op, zero calls
JEV_SHADOW_MAX=25     # max Jev calls per process run (cron latency guard)
JEV_SHADOW_SAMPLE=1.0 # fraction of candidates to judge
JEV_MODEL=jev-1.14
```

Log: `~/.hermes/logs/jev-gate-shadow.jsonl` — one row per judgment, `admission` and `triage` types.

Cron jobs created:

- `6d09a24f3a1f` **Jev Shadow Triage** — every 6h, `no_agent`, deliver `local` (silent)
- `d258fb55495e` **Jev Shadow 48h Review** — one-shot in 48h, delivers the report to Discord

First run (17 rows): admission agreement 62.5 % with the regex on 8 events — every disagreement was
"regex kept / Jev dropped", i.e. the regex is the lenient side:
a Tavily `{"error": "Client error 432"}` payload (p=0.11), a truncated fragment (p=0.19), and a
"fresh repo, no history" blocker (p=0.29). Triage: 9 failures, buckets `lifecycle: 6, code_bug: 3`,
mean transient 0.34, 0 escalations.

**Promotion criteria for enforcement (phase 2):** ≥150 admission rows with regex-kept/Jev-dropped
disagreements hand-checked as genuinely junk, and no regex-dropped/Jev-kept rows that were worth
keeping. Then flip `admit_turn()` in from logging to filtering behind the same flag.

## 8. 2-hourly accuracy watch (48h)

Konan asked for an accuracy update every two hours for 48h. Implemented as one script-only cron
job rather than a chat-driven agent loop, so it costs nothing but the Jev calls:

| Piece | Path | Role |
|---|---|---|
| Cycle | `scripts/jev-shadow-cycle.py` | refresh triage → sample turns → print delta report |
| Turn sampler | `scripts/jev-turn-sample.py` | 6 tool/system + 6 narrative turns per run from `raw_turns.sqlite`, deduped by content hash |
| Report | `scripts/jev-shadow-report.py --delta` | new-vs-last-run block plus cumulative metrics |
| Cron wrapper | `~/.hermes/scripts/jev-shadow-cycle.py` | bridge to the repo script |

Job `78c6b9a9ec96` **Jev Accuracy 2h (48h watch)** — `every 120m`, `repeat: 24`, `no_agent`,
`deliver: origin`, `catch_up: false`, `wrap_response: off`. The 6h silent triage job
(`6d09a24f3a1f`) is paused for the window, since the cycle now refreshes triage on every run.

Metrics in every update, with the caveats stated in the output itself:

- **junk precision** — on rows carrying an objective junk marker (tool-output JSON, HTML,
  traceback, tool-result envelope), the share Jev dropped. This is the honest one: 1.0 so far.
- **role-label agreement** — turn-level accuracy using role as ground truth. Coarse: narrative
  turns include mid-task narration ("fresh workspace", "file doesn't exist"), which Jev correctly
  drops, so this number runs *below* Jev's real accuracy. It is a floor, not a grade.
- **over-filter risk** — regex dropped / Jev kept. Zero so far; this is the metric that gates
  enforcement.
- **delta block** — rows since the previous delivery, so a quiet window says "0 rows" instead of
  re-reporting old numbers.

Dedupe matters for signal: triage signatures and sampled turns are remembered in
`~/.hermes/state/jev-triage-seen.json` and `~/.hermes/state/jev-turns-seen.json`. Without it the
same three log lines re-entered as "new" every cycle and the 2h update reported fake churn.

Cost per cycle: ~12–15 Jev calls (0.3s each, ~$0.0002 total). 24 cycles ≈ 300 calls.
