"""
B5: Tier A+ — opt-in LLM extraction for richer post-session learning.

Moved from `lib/ichor_tier_a_plus.py` into the ichor package on
2026-06-12 as part of the package refactor (Thoth answered Q1
with "inside the package, clean break"). Public surface unchanged:
`extract_llm_rich()`, `_call_llm()`, `_write_to_pantheon()`,
`_resolve_llm_provider()`, `_delete_warm_pref()`, `extract_llm_rich_with_disabled_fallback()`.

Spec: ~/athenaeum/Codex-God-thoth/research/openviking-vs-ichor-comparison/build-brief.md §P5
      ~/athenaeum/handoffs/marvin-memory-upgrade-handoff-2026-06-10.md §B5

`extract_llm_rich(session_summary, god_name)` fires a single LLM call
on session end, parses the response into 4 fields, and writes each to
the right pantheon:// location. Default behavior (tier_a_plus=false)
is a complete no-op — same as the regex-only Tier A.

Why opt-in: an LLM call per session is a real cost (~$0.001-0.01 per
session depending on provider, plus latency). The spec explicitly says
"Default = off. Only gods with `tier_a_plus=true` pay the cost." This
matches the same philosophy as the rest of the system: bias toward
not adding cost unless explicitly enabled.

The LLM call is to whatever provider is configured for the god. If no
provider is configured, the call is skipped gracefully (returns empty
result, no exception).
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import urllib.request
import uuid
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
# Resolve through the account home, not `$HOME`: a god's gateway session runs
# with HOME set to its profile sandbox, so `Path.home()` silently points at a
# DIFFERENT DB — a shadow `ichor.db` was written in production this way.
from lib.pantheon_path import account_home as _account_home  # noqa: E402

logger = logging.getLogger("lib.ichor.llm")  # was "ichor_tier_a_plus" pre-2026-06-12


_HOME = _account_home()
_ICHOR_DB = _HOME / ".hermes" / "ichor.db"
_GODS_YAML = Path("/home/konan/pantheon/gods/gods.yaml")
# Routing id for opencode-go; see the x-opencode-session note in _call_llm().
_OPENCODE_SESSION_ID = f"ichor-llm-{uuid.uuid4().hex[:12]}"
_ATHENAEUM_ROOT = _HOME / "athenaeum"

RICH_FIELDS = (
    "learned_preferences",
    "used_resources",
    "skills_applied",
    "task_memories",
)

# Where each rich field gets written:
#   learned_preferences → pantheon://warm/preference/<name>
#   used_resources      → tracked by ichor_score (no separate write; just
#                          recorded in the response for downstream consumption)
#   skills_applied      → pantheon://gods/{god}/skills/<name>.md
#   task_memories       → pantheon://warm/insight/<name> (insight is the
#                          best-fit existing category for "things learned
#                          in this session that aren't preferences")
_WRITE_TARGETS = {
    "learned_preferences": ("warm", "preference"),
    "used_resources": None,  # no write — just returned
    "skills_applied": ("god_skills", None),  # god-specific path
    "task_memories": ("warm", "insight"),
}


# ---------------------------------------------------------------------------
# Config: tier_a_plus + provider resolution
# ---------------------------------------------------------------------------

def _read_gods_yaml() -> Dict[str, Any]:
    """Tiny YAML reader — we only need a flat `gods: { name: {...} }` map.

    Avoids pulling in PyYAML as a dependency. If the file is missing
    or malformed, returns an empty dict (all gods default to off).
    """
    if not _GODS_YAML.exists():
        return {}
    try:
        import yaml  # type: ignore
    except ImportError:
        # Fallback: parse the simple structure manually
        return _parse_gods_yaml_simple(_GODS_YAML.read_text())
    try:
        data = yaml.safe_load(_GODS_YAML.read_text())
        if not isinstance(data, dict):
            return {}
        return data.get("gods", {}) or {}
    except Exception as e:
        logger.warning("could not parse gods.yaml: %s", e)
        return {}


def _parse_gods_yaml_simple(text: str) -> Dict[str, Any]:
    """Minimal YAML parser for gods.yaml — handles the flat structure we use."""
    gods: Dict[str, Dict[str, Any]] = {}
    current_god: Optional[str] = None
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        # Top-level 'gods:' is at column 0
        if line == "gods:":
            continue
        # God names are at column 2, ending with ':'
        m = re.match(r"^  ([a-z_-]+):$", line)
        if m:
            name = m.group(1)
            if name:
                gods[name] = {}
                current_god = name
            continue
        # God-level settings are at column 4
        if current_god and line.startswith("    "):
            stripped = line.strip()
            if ":" in stripped:
                k, _, v = stripped.partition(":")
                v = v.strip()
                # Strip surrounding quotes if present
                if v.startswith('"') and v.endswith('"'):
                    v = v[1:-1]
                gods[current_god][k.strip()] = v
    return gods


def _is_tier_a_plus_enabled(god_name: str) -> bool:
    """Read tier_a_plus for `god_name` from gods.yaml. Hot-reload: re-reads each call."""
    gods = _read_gods_yaml()
    god_cfg = gods.get(god_name, {})
    raw = str(god_cfg.get("tier_a_plus", "")).lower().strip()
    return raw in ("true", "1", "yes", "on")


def _pool_credentials(auth: Dict[str, Any], provider: str) -> List[Dict[str, Any]]:
    """Return the credential list for `provider` from an auth.json payload.

    Provider names arrive in several spellings across the codebase
    ("opencode-go", "opencode_go", "MiniMax") while the pool is keyed by the
    canonical provider id, so try the plausible spellings and then fall back to
    a case-insensitive match.
    """
    pool = auth.get("credential_pool")
    if not isinstance(pool, dict):
        return []
    for cand in (provider, provider.lower(), provider.lower().replace("_", "-")):
        entry = pool.get(cand)
        if isinstance(entry, list):
            return [c for c in entry if isinstance(c, dict)]
    low = provider.lower()
    for key, entry in pool.items():
        if key.lower() == low and isinstance(entry, list):
            return [c for c in entry if isinstance(c, dict)]
    return []


def _canonical_provider_id(provider: str, auth: Dict[str, Any]) -> str:
    """Map a provider's display name or alias to its credential-pool key.

    Provider blocks in ``config.yaml`` carry a human-readable ``name`` that is
    distinct from the key the credential pool is indexed by — e.g. the block
    ``providers.nous`` has ``name: "Nous Portal"`` while ``auth.json`` stores
    the tokens under ``credential_pool.nous``. Callers pass whichever string
    they hold (``_call_llm`` and the Ichor tick both pass the display name), so
    translate a display name back to its key before any pool lookup. Without
    this, ``resolve_provider_credentials("Nous Portal")`` never matches the
    pool and every L2 extraction tick exits DEGRADED with
    ``no_credential_for_Nous Portal`` while the unit still reports "running".
    """
    if not provider:
        return provider
    pool = auth.get("credential_pool") if isinstance(auth, dict) else None
    low = str(provider).lower()
    if isinstance(pool, dict) and any(str(k).lower() == low for k in pool):
        return provider  # already a pool key — nothing to translate
    try:
        import yaml  # type: ignore
        cfg = yaml.safe_load((_HOME / ".hermes" / "config.yaml").read_text()) or {}
        providers = cfg.get("providers") if isinstance(cfg, dict) else None
        if isinstance(providers, dict):
            for key, block in providers.items():
                if str(key).lower() == low:
                    return str(key)
                if isinstance(block, dict) and str(block.get("name") or "").lower() == low:
                    return str(key)
    except Exception as e:
        logger.debug("could not canonicalize provider %r: %s", provider, e)
    return provider


def _load_auth() -> Dict[str, Any]:
    """Read ~/.hermes/auth.json (the Hermes credential pool). {} if unreadable."""
    try:
        return json.loads((_HOME / ".hermes" / "auth.json").read_text())
    except (OSError, json.JSONDecodeError) as e:
        logger.debug("credential pool unreadable: %s", e)
        return {}


# ---------------------------------------------------------------------------
# L2 entity-extraction model selection
# ---------------------------------------------------------------------------
# The two writers of the L2 graph — the Ichor tick and the l2-drainer — must
# call the SAME model, and it must be a NON-reasoning model. Model ids are
# provider-scoped ("deepseek-v4-flash" on opencode-go vs
# "deepseek/deepseek-v4-flash" on nous), so the id is keyed by the canonical
# provider id, not by the display name.
#
# Regression fixed 2026-09-29: Marvin's provider moved to `nous`, whose
# configured `default_model` (`stepfun/step-3.7-flash:free`) is a reasoning
# model that returns `content: null` and puts everything in a `reasoning`
# field. `_call_llm` sends `thinking: disabled`, but that free endpoint ignores
# it — so every extraction call returned an empty string and the pipeline
# silently produced zero entities while the units reported "running".
_L2_MODEL_BY_PROVIDER = {
    "nous": "deepseek/deepseek-v4-flash",
    # opencode-go retired `deepseek-v4-flash` from its serving catalog on
    # 2026-11-28: the id is still listed in the provider block's `models` array
    # but every call returns HTTP 400, which silently DEGRADED the tick's
    # `extract` step and stopped l2-drainer on its first batch. The fleet
    # default `deepseek-v4.1-flash` answers on the same endpoint (verified by a
    # live call, not by the model list). Keep the tick and the drainer on the
    # same id -- both go through this map.
    "opencode-go": "deepseek-v4.1-flash",
    "opencode-zen": "deepseek-v4-flash",
}
_L2_MODEL_DEFAULT = "deepseek/deepseek-v4-flash"


def resolve_l2_model(provider_cfg: Optional[Dict[str, Any]] = None) -> str:
    """Return the model id the L2 extraction pipeline should call.

    Resolution order:
      1. ``$ICHOR_L2_MODEL`` — explicit operator override (wins everywhere).
      2. ``_L2_MODEL_BY_PROVIDER`` keyed by the provider's canonical id.
      3. the provider block's own ``default_model``.
      4. ``_L2_MODEL_DEFAULT``.
    """
    override = os.environ.get("ICHOR_L2_MODEL", "").strip()
    if override:
        return override
    cfg = provider_cfg if isinstance(provider_cfg, dict) else {}
    auth = _load_auth()
    canonical = _canonical_provider_id(str(cfg.get("name") or ""), auth)
    for key, model in _L2_MODEL_BY_PROVIDER.items():
        if key.lower() == str(canonical).lower():
            return model
    return str(cfg.get("default_model") or "") or _L2_MODEL_DEFAULT


def resolve_provider_credentials(provider: str) -> tuple:
    """Resolve (api_key, base_url) for `provider`, preferring the Hermes
    credential pool over a single derived environment variable.

    Why the pool first: `config.yaml` provider blocks intentionally carry an
    empty `api_key` — the real tokens live in `~/.hermes/auth.json` and are
    rotated by Hermes. A standalone process that reads only
    `<PROVIDER>_API_KEY` disables itself the moment that variable is absent, or
    the moment the provider name resolves to a spelling whose variable does not
    exist. That is how the Ichor tick's L2 extraction went dark for 456 ticks,
    including 26 unbroken days, while systemd reported the unit healthy.

    Selection: lowest `priority` first, skipping credentials with an unreadable
    token and those marked `exhausted`. A credential with **no recorded status
    is accepted** — `last_status` is a cached guess, and requiring
    `status == "ok"` skips healthy credentials.

    The `provider` argument may be either the credential-pool key (`nous`) or
    the provider block's display `name` (`Nous Portal`); it is canonicalized to
    the pool key first, because the pool is indexed by the key and a display
    name never matches it. (Regression fixed 2026-09-29: the Ichor tick's L2
    extraction resolved `provider_cfg["name"]` = "Nous Portal", never matched
    the pool, and exited DEGRADED with `no_credential_for_Nous Portal` on every
    run while the unit still reported "running".)

    Returns ``("", "")`` when nothing usable is found.
    """
    auth: Dict[str, Any] = {}
    try:
        auth = json.loads((_HOME / ".hermes" / "auth.json").read_text())
    except (OSError, json.JSONDecodeError) as e:
        logger.debug("credential pool unreadable: %s", e)

    def _priority(cred: Dict[str, Any]) -> int:
        p = cred.get("priority")
        return p if isinstance(p, int) else 999

    # Translate a display name ("Nous Portal") to the pool key ("nous") before
    # any lookup; the pool is keyed by the canonical id, not the human label.
    canonical = _canonical_provider_id(provider, auth)

    for cred in sorted(_pool_credentials(auth, canonical), key=_priority):
        token = cred.get("access_token") or cred.get("api_key") or ""
        if len(str(token)) <= 10:
            continue
        if str(cred.get("last_status") or "").lower() == "exhausted":
            continue
        return str(token), str(cred.get("base_url") or "")

    # Fallback: the derived environment variable, built from the CANONICAL id so
    # "Nous Portal" looks up NOUS_API_KEY rather than a variable that cannot
    # exist (NOUS_PORTAL_API_KEY).
    env_name = str(canonical).upper().replace("-", "_").replace(" ", "_") + "_API_KEY"
    return os.environ.get(env_name, ""), ""


def _resolve_llm_provider(god_name: str) -> Optional[Dict[str, Any]]:
    """Find the LLM provider for this god. Returns None if unavailable.

    Resolution order:
      1. god's own `llm_provider` field in gods.yaml
      2. god's own `provider` field
      3. Hermes profile's `model.default` in ~/.hermes/profiles/<god>/config.yaml
      4. The main profile's `model.provider` in ~/.hermes/config.yaml — the
         gateway's own config, and the only sane answer for pseudo-gods like
         "subconscious" that have no entry in gods.yaml and no profile dir.
    """
    gods = _read_gods_yaml()
    god_cfg = gods.get(god_name, {})

    # Try god's explicit provider
    provider_name = god_cfg.get("llm_provider") or god_cfg.get("provider")
    if provider_name:
        return _load_provider_config(str(provider_name))

    # Fall back to the god's own profile config
    active = _HOME / ".hermes" / "profiles" / god_name / "config.yaml"
    if active.exists():
        try:
            import yaml
            data = yaml.safe_load(active.read_text())
            if isinstance(data, dict):
                model = data.get("model", {})
                if isinstance(model, dict):
                    p = model.get("provider") or model.get("default")
                    if p:
                        return _load_provider_config(str(p))
        except Exception as e:
            logger.debug("could not read %s: %s", active, e)

    # Final fallback: the MAIN profile's configured provider (~/.hermes/config.yaml).
    # Steps 1-3 only cover entities that exist in gods.yaml or have a profile
    # directory. Pseudo-gods ("subconscious") and gods without a profile used to
    # resolve to None here, and every caller silently treated that as "no LLM
    # available" — which is how the subconscious cluster summarizer became a
    # no-op that returned "" on every tick. The gateway itself runs on this
    # config, so it is the correct last resort.
    main_cfg = _HOME / ".hermes" / "config.yaml"
    if main_cfg.exists():
        try:
            import yaml
            data = yaml.safe_load(main_cfg.read_text())
            if isinstance(data, dict):
                model = data.get("model", {})
                if isinstance(model, dict):
                    p = model.get("provider") or model.get("default")
                    if p:
                        resolved = _load_provider_config(str(p))
                        if resolved:
                            return resolved
                        logger.debug("main config names provider %r but it is not configured", p)
        except Exception as e:
            logger.debug("could not read %s: %s", main_cfg, e)
    return None


def _load_provider_config(provider_name: str) -> Optional[Dict[str, Any]]:
    """Load a provider's config from Hermes."""
    config_path = _HOME / ".hermes" / "config.yaml"
    if not config_path.exists():
        return None
    try:
        import yaml
        data = yaml.safe_load(config_path.read_text())
        if not isinstance(data, dict):
            return None
        providers = data.get("providers", {}) or {}
        return providers.get(provider_name)
    except Exception as e:
        logger.debug("could not read Hermes config: %s", e)
        return None


# ---------------------------------------------------------------------------
# LLM call
# ---------------------------------------------------------------------------

def _call_llm(prompt: str, provider_cfg: Dict[str, Any],
              model: Optional[str] = None,
              timeout: float = 180.0) -> str:
    """Single LLM call. Returns the raw text response.

    Uses the OpenAI-compatible chat completions endpoint that most
    providers expose. Times out after 180s.

    180s (3 min) is the floor for deepseek-v4-flash on dense batches at
    max_tokens=8000. The model can legitimately take 60-130s to respond
    on a 25-event prompt; 30s was a leftover from when max_tokens=800
    and the model finished in <10s. Bumped 2026-06-12 after the L2
    full-corpus loop timed out on 3/3 retries at the 30s default.
    """
    provider_name = str(provider_cfg.get("name", "PROVIDER"))

    # Credential resolution order: explicit config -> the Hermes credential pool
    # -> (inside resolve_provider_credentials) the derived env var.
    #
    # The pool MUST be consulted here. config.yaml provider blocks carry an
    # empty `api_key` by design — the real tokens live in ~/.hermes/auth.json and
    # are rotated by Hermes — so resolving from <PROVIDER>_API_KEY alone leaves
    # this call with no credential the moment that variable is absent. That is
    # the mechanism behind 456 silently-skipped L2 extraction ticks (26 unbroken
    # days) and the HTTP 401 seen when the variable was stripped.
    api_key = str(provider_cfg.get("api_key") or "")
    pool_base_url = ""
    if not api_key:
        api_key, pool_base_url = resolve_provider_credentials(provider_name)

    api_base = (provider_cfg.get("api") or pool_base_url or "").rstrip("/")
    if not api_base:
        raise ValueError("provider has no api base URL")
    model_name = model or provider_cfg.get("default_model", "")
    if not model_name:
        raise ValueError("no model specified for provider")

    url = f"{api_base}/chat/completions"
    body = json.dumps({
        "model": model_name,
        "messages": [
            {"role": "system",
             "content": "You are a careful analyst. Output ONLY valid JSON."},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": 8000,
        # Disable reasoning mode for thinking models (deepseek-v4-flash, kimi-k2
        # thinking, etc.). Without this, the model uses its entire token budget
        # for hidden chain-of-thought reasoning and emits 0 chars of visible
        # content, leaving the L2 extractor with empty responses. Per deepseek
        # API docs: api-docs.deepseek.com/guides/thinking_mode. Discovered
        # 2026-06-12 during the L2 full-corpus run.
        "thinking": {"type": "disabled"},
        "temperature": 0.2,
    }).encode("utf-8")

    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    # Cloudflare (which fronts opencode.ai and many other LLM gateways)
    # rejects requests with no User-Agent as bot traffic (error 1010).
    # Set a recognizable UA so the package works against CF-fronted
    # endpoints out of the box. Discovered 2026-06-12 while running
    # the L2 full-corpus loop — the opencode-go endpoint returned 403
    # until we added this header.
    req.add_header("User-Agent", "pantheon-ichor/1.0 (lib.ichor.llm)")
    # opencode-go (Console Go) routes on a session id and returns
    # HTTP 400 {"type": "MissingSessionID"} without this header — which made
    # every caller of this helper fail against that provider, not just
    # individual pipelines. Discovered 2026-09-18 while running the Fix D
    # priority summary backfill; any non-empty value is accepted, so a stable
    # per-process id is enough and keeps a run's calls on one routing shard.
    if "opencode.ai" in api_base:
        req.add_header("x-opencode-session", _OPENCODE_SESSION_ID)
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")

    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    choices = data.get("choices", [])
    if not choices:
        return ""
    return choices[0].get("message", {}).get("content", "") or ""


# ---------------------------------------------------------------------------
# Prompt + parsing
# ---------------------------------------------------------------------------

def _build_prompt(session_summary: str, god_name: str) -> str:
    """Build the prompt asking for a structured JSON response."""
    return f"""Analyze this session summary from the god '{god_name}' and extract four categories of insights. Output ONLY valid JSON, no prose, no markdown fences.

Session summary:
\"\"\"
{session_summary}
\"\"\"

Return JSON with exactly these four fields (each a list of short strings):
  - learned_preferences: new user/god preferences observed (e.g. "prefers concise replies")
  - used_resources: tools, files, APIs touched in this session
  - skills_applied: skills or techniques the god used (e.g. "tiered retrieval", "patch-based editing")
  - task_memories: short factual notes worth remembering (NOT preferences)

Example output:
{{"learned_preferences": ["..."], "used_resources": ["..."], "skills_applied": ["..."], "task_memories": ["..."]}}
"""


def _empty_rich_result() -> Dict[str, List[str]]:
    return {field: [] for field in RICH_FIELDS}


def _parse_rich_response(raw: str) -> Dict[str, List[str]]:
    """Parse the LLM's response into a structured dict.

    Tolerant: handles missing fields, extra whitespace, and JSON inside
    prose. Returns the empty result on any parse error.
    """
    if not raw or not raw.strip():
        return _empty_rich_result()

    # Strip markdown code fences if present
    text = raw.strip()
    if text.startswith("```"):
        # Drop first line (```json) and last ```
        lines = text.split("\n")
        text = "\n".join(lines[1:-1]) if len(lines) > 2 else text

    # Find the first { and last } (in case the LLM wrapped JSON in prose)
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start:end + 1]

    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        logger.warning("rich extraction: could not parse JSON: %s", e)
        return _empty_rich_result()

    if not isinstance(data, dict):
        return _empty_rich_result()

    result: Dict[str, List[str]] = _empty_rich_result()
    for field in RICH_FIELDS:
        v = data.get(field, [])
        if isinstance(v, list):
            # Coerce to strings, drop empty
            result[field] = [str(x) for x in v if str(x).strip()]
    return result


# ---------------------------------------------------------------------------
# Writing to pantheon://
# ---------------------------------------------------------------------------

def _write_to_pantheon(result: Dict[str, List[str]], god_name: str) -> None:
    """Write extracted items to their pantheon:// destinations."""
    for field, items in result.items():
        target = _WRITE_TARGETS.get(field)
        if target is None:
            continue  # used_resources is return-only
        if target[0] == "warm":
            _write_warm_entities(field, items, target[1])
        elif target[0] == "god_skills":
            _write_god_skills(god_name, items)


def _write_warm_entities(field: str, items: List[str], category: str) -> None:
    """Write a list of items to warm_entities with the given category.

    Items are guarded by the shared fragment predicate
    (:mod:`lib.ichor.fragment_guard`) before insert: the extraction prompt
    asks for "short strings", but a chatty model response can still deliver
    a markdown line, a code slice or a bare one-character token. Those pass
    every NOT NULL check and outrank real memories in recall, so they are
    dropped here at the write boundary rather than cleaned up later.
    """
    if not items or not _ICHOR_DB.exists():
        return
    from lib.ichor.fragment_guard import is_low_value_name  # noqa: PLC0415 - optional guard
    con = sqlite3.connect(_ICHOR_DB)
    try:
        for item in items:
            # Fragment guard: reject transcript debris before it becomes a
            # warm memory row (see module docstring above).
            if is_low_value_name(item, category):
                continue
            try:
                con.execute(
                    "INSERT INTO warm_entities "
                    "(category, name, value, importance, trust, maturity, "
                    " created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))",
                    (
                        category,
                        item,
                        item,  # value = name (no separate detail field)
                        60.0,  # moderate importance
                        0.7,
                        "fresh",
                    ),
                )
            except sqlite3.IntegrityError:
                # Already exists — that's fine, no need to overwrite
                pass
        con.commit()
    finally:
        con.close()


def _delete_warm_pref(name: str) -> None:
    """Remove a warm_entity by name (test cleanup helper)."""
    if not _ICHOR_DB.exists():
        return
    con = sqlite3.connect(_ICHOR_DB)
    try:
        con.execute(
            "DELETE FROM warm_entities WHERE name = ? AND category = 'preference'",
            (name,),
        )
        con.commit()
    finally:
        con.close()


def _write_god_skills(god_name: str, items: List[str]) -> None:
    """Write each skill to the god's codex as a markdown file.

    The codex directory is resolved case-insensitively: `Codex-God-marvin`
    and `Codex-God-Marvin` can both exist on a case-sensitive filesystem,
    and picking the capitalised variant by default split skills and indexes
    across two directories (merged 2026-12-14). Reuse whichever existing
    directory matches, preferring the exact lowercase fleet convention.
    """
    if not items:
        return
    target = f"codex-god-{god_name}".lower()
    try:
        candidates = [
            p
            for p in _ATHENAEUM_ROOT.iterdir()
            if p.is_dir() and p.name.lower() == target
        ]
    except OSError:
        candidates = []
    codex_dir = next(
        (p for p in candidates if p.name == f"Codex-God-{god_name}"), None
    ) or (candidates[0] if candidates else None)
    if codex_dir is None:
        logger.debug("no codex dir for god %s, skipping skill write", god_name)
        return
    skills_dir = codex_dir / "skills"
    skills_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).isoformat()
    for item in items:
        # Sanitize filename
        safe = re.sub(r"[^a-z0-9_-]+", "-", item.lower()).strip("-")
        if not safe:
            continue
        f = skills_dir / f"{safe}.md"
        f.write_text(
            f"# {item}\n\n"
            f"_Captured by Tier A+ extraction: {ts}_\n\n"
            f"## What\n\n"
            f"This skill was used in a session for god `{god_name}`.\n\n"
            f"## How\n\n"
            f"Auto-captured by `extract_llm_rich()` (B5). Edit this file "
            f"to add context, examples, and links.\n"
        )


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def extract_llm_rich(
    session_summary: str,
    god_name: str,
    *,
    dry_run: bool = False,
) -> Dict[str, List[str]]:
    """Opt-in LLM extraction for richer post-session learning.

    Behavior:
      - tier_a_plus=false (default) → returns empty result, no LLM call
      - tier_a_plus=true → one LLM call, parse, write to pantheon://, return

    Args:
        session_summary: Concise summary of the session (the post-session
            digest or compaction summary).
        god_name: Name of the god (e.g. "marvin", "thoth", "hephaestus").

    Returns:
        Dict with keys from RICH_FIELDS. Empty lists for any field the
        LLM didn't return.
    """
    if not _is_tier_a_plus_enabled(god_name):
        logger.debug("extract_llm_rich: tier_a_plus=false for %s, skipping",
                     god_name)
        return _empty_rich_result()

    provider = _resolve_llm_provider(god_name)
    if provider is None:
        logger.warning(
            "extract_llm_rich: tier_a_plus=true for %s but no LLM provider "
            "configured, skipping", god_name,
        )
        return _empty_rich_result()

    if not session_summary or not session_summary.strip():
        logger.debug("extract_llm_rich: empty session summary, skipping")
        return _empty_rich_result()

    prompt = _build_prompt(session_summary, god_name)
    if dry_run:
        return _empty_rich_result()

    try:
        raw = _call_llm(prompt, provider)
    except (urllib.error.URLError, urllib.error.HTTPError,
            TimeoutError, ValueError, json.JSONDecodeError) as e:
        logger.warning("extract_llm_rich: LLM call failed: %s", e)
        return _empty_rich_result()

    result = _parse_rich_response(raw)
    try:
        _write_to_pantheon(result, god_name)
    except sqlite3.Error as e:
        logger.warning("extract_llm_rich: pantheon write failed: %s", e)
    return result


# ---------------------------------------------------------------------------
# CLI for debugging
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys
    god = sys.argv[1] if len(sys.argv) > 1 else "marvin"
    summary = sys.argv[2] if len(sys.argv) > 2 else "Worked on a thing."
    result = extract_llm_rich(summary, god)
    print(json.dumps(result, indent=2))
