#!/usr/bin/env python3
"""Phase D health guardian for Pantheon observability.

Checks the Ichor MCP surface, the context engine the live config selects, the
lifecycle hooks the *deployed* plugins actually register, and the comparison
report directory. It is silent when the system is healthy and prints a compact
report only when a component is broken or divergence is detected.

Two probes used to report permanent false deaths because they were pinned to
components that only exist in Pantheon's vendored 0.17.0 checkout:

* ``probe_accordion_engine`` hardcoded ``load_context_engine("accordion")``.
  The accordion engine is absent from the fleet runtime, and
  ``~/.hermes/config.yaml`` selects ``context.engine: compressor`` (the built-in
  ContextCompressor), so the probe could never pass. It is now
  ``probe_context_engine``: it resolves whatever engine the live config selects,
  mirroring ``agent_init``'s resolution order -- which is also how a real
  misconfiguration (``context.engine: <name>`` with the plugin missing) gets
  caught.
* ``probe_pantheon_core`` hardcoded the ``pantheon-core`` plugin name and the
  ``~/.hermes/hooks/pantheon-core`` directory. That plugin is a Phase-B
  prototype that is not installed in the fleet -- the hooks directory holds only
  comparison-report data -- so the probe could never pass either. It is now
  ``probe_pantheon_hooks``: it asks the live plugin manager which plugins
  declare lifecycle hooks in their manifest and verifies that each declared hook
  was really registered.

A component genuinely absent from this deployment reports ``n/a`` (NOT
DEPLOYED) instead of ``dead``. ``n/a`` never makes the guardian unhealthy and
never fires a notification, but it stays visible in ``--json`` and in the text
report whenever anything else is wrong: an unmeasured lane is reported as
unmeasured rather than silently green.
"""
from __future__ import annotations

# stdlib only, plus yaml imported lazily inside _live_config(): the guardian
# probes other trees' imports, so its own import list stays minimal and cannot
# be the thing that breaks it.
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
PANTHEON_ROOT = SCRIPT_DIR.parent


def _launcher_tree() -> "tuple[Path, str] | None":
    """Resolve the Hermes tree the installed ``hermes`` command executes.

    The installer writes a shim (``~/.local/bin/hermes``) that ``exec``s
    ``<tree>/.hermes/bin/hermes``; symlinked installs point straight at that
    path. Reading the shim is the only host-local signal that names the tree
    the gateway service actually runs, so the guardian stops auditing whichever
    copy of Hermes happened to sit at a hardcoded path. Returns ``(tree,
    source)`` or ``None`` when the launcher cannot be resolved.

    Why this exists: the previous order preferred
    ``$HERMES_HOME/runtimes/fleet/hermes-agent``, a runtime tree last written
    2026-08-19 (Hermes 0.20.0). The live gateway moved to
    ``$HERMES_HOME/hermes-agent`` (1.0.7), whose plugin system advertises hooks
    (``on_tool_start``, ``on_session_prompt``) that 0.20.0 does not. Probing the
    stale tree made the mobile-connector plugin's deliberate fallback look like
    a missing hook registration forever.
    """
    launcher = shutil.which("hermes")
    if not launcher:
        return None
    try:
        target = Path(launcher).resolve()
    except OSError:
        return None
    head = ""
    if target.is_file():
        try:
            head = target.read_text(encoding="utf-8", errors="ignore")[:8192]
        except OSError:
            head = ""
    for match in re.finditer(r"(/[^\s\"']+?)/(?:\.hermes/)?bin/hermes\b", head):
        root = Path(match.group(1))
        if (root / "hermes_cli" / "__init__.py").is_file():
            return root, f"hermes launcher shim ({launcher})"
    for parent in target.parents:
        if (parent / "hermes_cli" / "__init__.py").is_file():
            return parent, f"hermes launcher target ({launcher})"
    return None


def _resolve_hermes_agent_root() -> tuple[Path, str]:
    """Locate the Hermes tree this host actually RUNS, not the nearest copy.

    The guardian imports ``hermes_cli.plugins`` from this tree to audit the
    plugin/hook contract, so a probe against a dead tree cannot detect a live
    failure -- nor can it avoid reporting failures the live core does not have.

    Resolution order, first hit wins:
        1. ``HERMES_AGENT_ROOT`` env override (explicit wins, always).
        2. the tree the ``hermes`` launcher on PATH executes (the live install).
        3. ``$HERMES_HOME/hermes-agent`` -- the installer's default tree.
        4. ``$HERMES_HOME/runtimes/fleet/hermes-agent`` -- fleet runtime tree.
        5. the vendored Pantheon checkout (last resort; reported, never silent).

    A candidate only counts if it really contains ``hermes_cli/__init__.py``.
    """
    hermes_home = Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))
    candidates: list[tuple[str | None, str]] = [
        (os.environ.get("HERMES_AGENT_ROOT"), "HERMES_AGENT_ROOT env override"),
    ]
    launcher = _launcher_tree()
    if launcher is not None:
        candidates.append((str(launcher[0]), launcher[1]))
    candidates.extend(
        [
            (str(hermes_home / "hermes-agent"), "hermes install tree"),
            (
                str(hermes_home / "runtimes" / "fleet" / "hermes-agent"),
                "fleet runtime tree",
            ),
            (str(PANTHEON_ROOT / "hermes-agent"), "vendored pantheon checkout"),
        ]
    )
    for raw, label in candidates:
        if not raw:
            continue
        path = Path(raw)
        if (path / "hermes_cli" / "__init__.py").is_file():
            return path, label
    return PANTHEON_ROOT / "hermes-agent", "UNRESOLVED (no candidate had hermes_cli/)"


HERMES_AGENT_ROOT, HERMES_AGENT_ROOT_SOURCE = _resolve_hermes_agent_root()

# Order matters: each insert(0) pushes earlier entries right, so insert lowest
# priority first. Remove-then-insert unconditionally -- a plain "if not in
# sys.path" guard leaves ~/pantheon at index 0 whenever PYTHONPATH already
# contains it, and pantheon's stub `hermes_cli` (4 modules against the real
# 189) then shadows the real package: `hermes_cli.config` / `.auth` /
# `._subprocess_compat` all raise ModuleNotFoundError.
for _path in (str(PANTHEON_ROOT), str(HERMES_AGENT_ROOT)):
    while _path in sys.path:
        sys.path.remove(_path)
    sys.path.insert(0, _path)

sys.path.insert(0, str(SCRIPT_DIR))


def _runtime_site_packages() -> list[str]:
    """Dependency dirs of the installed Hermes runtime, newest first.

    The gateway launches through the runtime launcher, which puts the Hermes
    runtime's own site-packages (ruamel, yaml, ...) on sys.path. A bare
    ``python3`` from cron does not: importing ``hermes_cli.plugins`` from the
    live tree then raised ``ModuleNotFoundError: No module named 'ruamel'`` and
    the guardian reported Context Engine and Pantheon Hooks as dead -- an
    interpreter artefact, not a system fault. These dirs are appended LAST so
    they only fill in missing dependencies and can never shadow the live tree
    that was just placed first on sys.path.
    """
    hermes_home = Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))
    patterns = (
        "installs/*/pm-runtime/generations/*/lib/python3*/site-packages",
        "installs/*/environments/*/venv/lib/python3*/site-packages",
    )
    found: list[tuple[float, str]] = []
    for pattern in patterns:
        for site in hermes_home.glob(pattern):
            try:
                found.append((site.stat().st_mtime, str(site)))
            except OSError:
                continue
    return [path for _, path in sorted(found, reverse=True)]


for _site in _runtime_site_packages():
    if _site not in sys.path:
        sys.path.append(_site)
from comparison_report import DEFAULT_COMPARISON_DIR, summarize_comparison_logs

DEFAULT_HERMES_HOME = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes"))
DEFAULT_HOOKS_DIR = DEFAULT_HERMES_HOME / "hooks" / "pantheon-core"
CONFIG_PATH = DEFAULT_HERMES_HOME / "config.yaml"

# The built-in engine is selected by name and resolved from the core agent
# package; every other name is looked up in plugins/context_engine/<name>/.
# Mirrors agent/agent_init.py's context-engine selection.
DEFAULT_CONTEXT_ENGINE = "compressor"
BUILTIN_CONTEXT_ENGINES = frozenset({DEFAULT_CONTEXT_ENGINE})

_STATUS_ICONS = {"ok": "✅", "warning": "⚠️", "dead": "✗", "n/a": "·"}
_STATUS_WORDS = {"ok": "HEALTHY", "n/a": "NOT DEPLOYED"}
# Statuses that mean "something is actually wrong right now".
_UNHEALTHY_STATUSES = ("warning", "dead")


def _status(component: str, healthy: "bool | str", detail: str, **extra: Any) -> dict[str, Any]:
    """Build one component record.

    ``healthy`` accepts either a bool (True -> ``ok``, False -> ``dead``) or an
    explicit status string, so a probe can report ``warning`` or ``n/a`` without
    a second code path.
    """
    status = healthy if isinstance(healthy, str) else ("ok" if healthy else "dead")
    payload = {
        "component": component,
        "status": status,
        "detail": detail,
    }
    payload.update(extra)
    return payload


def probe_ichor_mcp() -> dict[str, Any]:
    """Probe the Ichor memory surface: health aggregate, stats and audit trail.

    The health verdict comes from ``ichor_health()``. Since 2026-09-20 that
    aggregate counts only the lanes the default ``retrieve()`` call runs
    (``fts5``, ``graph``, ``reference``, ``warm``, ``claims``); the opt-in
    lanes (``vector``, ``events``) are reported per-lane with
    ``"opt_in": true``. Any opt-in lane that is down is still named in the
    detail string so it stays visible in the report without turning the whole
    memory surface red.
    """
    try:
        from lib import ichor_mcp

        health = json.loads(ichor_mcp.ichor_health())
        stats = json.loads(ichor_mcp.ichor_stats())
        audit = json.loads(ichor_mcp.ichor_audit(20))
        healthy = not health.get("error") and health.get("healthy", False)
        server = getattr(ichor_mcp, "MCP_SERVER_SOURCE", "unknown")
        detail = (
            f"healthy={healthy} server={server} "
            f"folds={stats.get('fold_count', 0)} expands={stats.get('expand_count', 0)} "
            f"audit={audit.get('count', 0)}"
        )
        # Opt-in lanes are excluded from ichor_health's aggregate, so name any
        # that are down here: visible in the report, never counted as a fault.
        lanes = (health.get("trait_health") or {}).get("backends") or {}
        opt_in_down = sorted(
            name
            for name, lane in lanes.items()
            if isinstance(lane, dict) and lane.get("opt_in") and not lane.get("healthy")
        )
        if opt_in_down:
            detail += f" (opt-in lanes down: {', '.join(opt_in_down)} — not counted)"
        return _status(
            "Ichor MCP",
            bool(healthy),
            detail,
            health=health,
            stats=stats,
            audit=audit,
            server_class=server,
        )
    except Exception as exc:
        return _status("Ichor MCP", False, f"{type(exc).__name__}: {exc}")


def _live_config() -> dict[str, Any]:
    """Read the config.yaml this deployment actually runs."""
    try:
        import yaml  # local import: the guardian must not hard-depend on yaml
    except ImportError:
        return {}
    try:
        with open(CONFIG_PATH, encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def _configured_context_engine() -> str:
    """Return the engine name ``context.engine`` selects (default: compressor)."""
    context_config = _live_config().get("context") or {}
    if not isinstance(context_config, dict):
        return DEFAULT_CONTEXT_ENGINE
    return str(context_config.get("engine") or DEFAULT_CONTEXT_ENGINE)


def _available_plugin_engines() -> str:
    """Describe the context engines shipped in the live runtime's plugin dir."""
    try:
        from plugins.context_engine import discover_context_engines

        found = discover_context_engines()
    except Exception as exc:
        return f"unavailable ({type(exc).__name__}: {exc})"
    if not found:
        return "none"
    return ", ".join(
        f"{name}{'' if available else ' (unavailable)'}" for name, _desc, available in found
    )


def probe_context_engine() -> dict[str, Any]:
    """Probe the context engine the live config selects.

    Replaces a probe hardcoded to ``load_context_engine("accordion")``. The
    accordion engine lives only in a vendored 0.17.0 tree and
    ``~/.hermes/config.yaml`` selects ``compressor``, so the old probe reported
    a permanent death for a component this deployment does not use. What
    actually matters is that the engine the config selects resolves -- and if
    the config names an engine that is not installed, that is a real fault
    worth a red light.
    """
    engine_name = _configured_context_engine()
    try:
        if engine_name in BUILTIN_CONTEXT_ENGINES:
            from agent.context_compressor import ContextCompressor

            detail = (
                f"engine={engine_name} (built-in ContextCompressor, "
                f"configured in {CONFIG_PATH.name})"
            )
            return _status(
                "Context Engine",
                True,
                detail,
                engine=engine_name,
                engine_class=ContextCompressor.__name__,
                source="builtin",
            )

        from plugins.context_engine import load_context_engine

        engine = load_context_engine(engine_name)
        if engine is None:
            return _status(
                "Context Engine",
                False,
                f"configured engine '{engine_name}' did not load; "
                f"plugin engines available: {_available_plugin_engines()}",
                engine=engine_name,
                source="plugin",
            )
        detail = (
            f"engine={engine_name} (plugin {type(engine).__name__}, "
            f"name={getattr(engine, 'name', engine_name)})"
        )
        return _status(
            "Context Engine",
            True,
            detail,
            engine=engine_name,
            engine_class=type(engine).__name__,
            source="plugin",
        )
    except Exception as exc:
        return _status(
            "Context Engine",
            False,
            f"engine='{engine_name}' {type(exc).__name__}: {exc}",
            engine=engine_name,
        )


# PluginManager records why a plugin did not activate in ``LoadedPlugin.error``.
# Three of those strings describe a deliberate configuration choice; anything
# else is a real load failure and belongs in the report.
_INTENTIONAL_PLUGIN_STATES = (
    "not enabled in config",
    "disabled via config",
    "exclusive plugin",
)


def _plugin_manager() -> "tuple[Any, dict[str, str]]":
    """Discover the live plugin set.

    Returns the manager plus a ``name -> error`` map for plugins that failed to
    load for a reason that is NOT a deliberate configuration choice, so a
    half-broken deployed plugin shows up in the report instead of only in the
    log stream. This reads ``LoadedPlugin.error`` rather than scraping the log:
    PluginManager writes its INFO/WARNING lines through Rich to stderr, wrapped
    across multiple lines, which is not a parseable signal.
    """
    from hermes_cli.plugins import PluginManager

    os.environ.setdefault("HERMES_BUNDLED_PLUGINS", str(HERMES_AGENT_ROOT / "plugins"))
    manager = PluginManager()
    manager.discover_and_load()

    failures: dict[str, str] = {}
    for key, plugin in (getattr(manager, "_plugins", {}) or {}).items():
        error = getattr(plugin, "error", None)
        if not error:
            continue
        if any(marker in str(error) for marker in _INTENTIONAL_PLUGIN_STATES):
            continue
        failures[key] = str(error)
    return manager, failures


def _host_valid_hooks() -> "set[str] | None":
    """Lifecycle hook names the live Hermes core actually fires (VALID_HOOKS).

    ``None`` means the live tree could not tell us -- the probe then skips the
    "core will never fire this" check instead of guessing.
    """
    try:
        from hermes_cli import plugins as _plugins
    except Exception:
        return None
    hooks = getattr(_plugins, "VALID_HOOKS", None)
    if not hooks or isinstance(hooks, (str, bytes)):
        return None
    try:
        return {str(name) for name in hooks}
    except TypeError:
        return None


def probe_pantheon_hooks() -> dict[str, Any]:
    """Probe the lifecycle hooks the *deployed* plugins actually register.

    Contract: every hook an ACTIVE plugin registered must be a hook the live
    core will fire (``VALID_HOOKS``). A name the core never invokes is a real
    fault -- the callback is dead code that silently never runs.

    Manifest ``provides_hooks`` is deliberately NOT treated as a registration
    contract. Hermes's own ``plugin doctor`` downgrades "declared but not
    registered" to a warning because plugins legitimately register a subset of
    what they declare, and the legacy ``hooks:`` manifest spelling is used for
    non-hook capabilities:

      * ``hermes-mobile-app-connector`` registers ``on_tool_start`` instead of
        ``pre_tool_call`` when the core offers it, and registers the
        session-prompt hooks only where the gateway fires them.
      * ``ichor`` is a memory-provider plugin (exclusive, not hook-loaded) that
        lists its provider callbacks in the legacy field.
      * ``vaultwarden`` lists ``register_secret_source`` -- a registration
        call, not a lifecycle hook.

    Comparing that metadata field against ``hooks_registered`` reported three
    healthy plugins as dead and buried the signal this probe exists for.
    """
    try:
        manager, load_failures = _plugin_manager()
        plugins = getattr(manager, "_plugins", {}) or {}
        valid = _host_valid_hooks()

        hook_bearing: dict[str, list[str]] = {}
        unknown: dict[str, list[str]] = {}
        for key, plugin in plugins.items():
            if getattr(plugin, "error", None):
                continue  # not active here: disabled, not enabled, exclusive
            registered = [str(name) for name in (getattr(plugin, "hooks_registered", []) or [])]
            if not registered:
                continue
            hook_bearing[key] = sorted(set(registered))
            if valid is not None:
                bad = sorted(set(registered) - valid)
                if bad:
                    unknown[key] = bad

        if not hook_bearing:
            return _status(
                "Pantheon Hooks",
                "n/a",
                f"no active deployed plugin registers lifecycle hooks "
                f"({len(plugins)} plugins discovered) — hook contract not applicable to this deployment",
                discovered=len(plugins),
                load_failures=load_failures,
            )

        if unknown:
            detail = "; ".join(
                f"{key} registered hook(s) the live core never fires: {', '.join(bad)}"
                for key, bad in sorted(unknown.items())
            )
            return _status(
                "Pantheon Hooks",
                False,
                detail,
                registered=hook_bearing,
                unknown=unknown,
                load_failures=load_failures,
            )

        detail = (
            f"{len(hook_bearing)} active plugin(s) register lifecycle hooks the live core fires: "
            + ", ".join(f"{key} ({len(hook_bearing[key])})" for key in sorted(hook_bearing))
        )
        if load_failures:
            # A plugin that cannot load at all is invisible otherwise: the fleet
            # just runs without it. Report it instead of staying quiet.
            failed = "; ".join(f"{key} ({error})" for key, error in sorted(load_failures.items()))
            return _status(
                "Pantheon Hooks",
                "warning",
                f"{detail}; {len(load_failures)} plugin(s) failed to load: {failed}",
                registered=hook_bearing,
                load_failures=load_failures,
            )
        return _status(
            "Pantheon Hooks", True, detail, registered=hook_bearing, load_failures=load_failures
        )
    except Exception as exc:
        return _status("Pantheon Hooks", False, f"{type(exc).__name__}: {exc}")


def probe_comparison_report() -> dict[str, Any]:
    """Probe the comparison lane -- and refuse to call an empty lane healthy.

    ``0 divergences`` reads as green, but with zero comparison entries there is
    nothing being compared: the number is not evidence of health. That is the
    "reports success while doing nothing" failure mode this audit exists to
    find, so an unmeasured lane now reports ``n/a`` instead of ``ok``.
    """
    try:
        summary = summarize_comparison_logs(DEFAULT_COMPARISON_DIR)
        entries = summary.get("total_entries", 0)
        divergences = summary.get("divergence_count", 0)
        if not entries:
            return _status(
                "Comparison Report",
                "n/a",
                f"unmeasured — 0 comparison entries in {summary.get('comparison_dir', DEFAULT_COMPARISON_DIR)}, "
                f"so '0 divergences' is not evidence of health",
                summary=summary,
            )
        healthy = divergences == 0
        detail = f"{divergences} divergences, {entries} comparison entries"
        return _status("Comparison Report", healthy, detail, summary=summary)
    except Exception as exc:
        return _status("Comparison Report", False, f"{type(exc).__name__}: {exc}")


def collect_observability_state() -> dict[str, Any]:
    components = [
        probe_ichor_mcp(),
        probe_context_engine(),
        probe_pantheon_hooks(),
        probe_comparison_report(),
    ]
    warning_count = sum(1 for item in components if item["status"] == "warning")
    dead_count = sum(1 for item in components if item["status"] == "dead")
    absent = [item for item in components if item["status"] == "n/a"]
    equivalence = next(
        (item.get("summary", {}) for item in components if item["component"] == "Comparison Report"),
        {},
    )
    entries = equivalence.get("total_entries", 0)
    divergences = equivalence.get("divergence_count", 0)
    if not entries:
        equivalence_status = "n/a"
        equivalence_detail = "unmeasured — 0 comparison entries"
    elif divergences:
        equivalence_status = "warning"
        equivalence_detail = f"{divergences} divergences across {entries} entries"
    else:
        equivalence_status = "ok"
        equivalence_detail = f"0 divergences across {entries} entries"

    return {
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        # --- runtime provenance -------------------------------------------------
        # Which interpreter and Hermes tree produced this verdict.
        #
        # Two of the probes below resolve against the live runtime, and the
        # fleet's canonical interpreter is the gateway's venv
        # (``/usr/local/lib/hermes-agent/venv/bin/python``, per
        # ``hermes-gateway.service``). Cron invokes a bare ``python3``, which on
        # this host is ``/usr/bin/python3`` (3.14) plus whatever ``PYTHONPATH``
        # it inherits. That difference is not cosmetic: under the 3.14
        # interpreter the vector backend reports unhealthy and ``rtk-rewrite``
        # registers none of its declared hooks, so the same fleet looks broken.
        # Recording the interpreter turns a phantom component fault into an
        # obvious wrong-interpreter fault.
        "runtime": {
            "interpreter": sys.executable,
            "python_version": sys.version.split()[0],
            "hermes_agent_root": str(HERMES_AGENT_ROOT),
            "hermes_agent_root_source": HERMES_AGENT_ROOT_SOURCE,
        },
        "components": components,
        "warning_count": warning_count,
        "dead_count": dead_count,
        "not_deployed_count": len(absent),
        "not_deployed": [
            {"component": item["component"], "detail": item["detail"]} for item in absent
        ],
        "equivalence": {
            "status": equivalence_status,
            "detail": equivalence_detail,
        },
    }


def render_guardian_text(state: dict[str, Any]) -> str:
    unhealthy = [
        item for item in state.get("components", []) if item.get("status") in _UNHEALTHY_STATUSES
    ]
    if not unhealthy and state.get("equivalence", {}).get("status") != "warning":
        return ""

    lines = [
        f"Health Guardian — {state.get('timestamp', '')}",
        "─────────────────────────────────────",
    ]
    for item in state.get("components", []):
        status = item.get("status", "dead")
        icon = _STATUS_ICONS.get(status, "?")
        label = f"{item.get('component', 'Unknown'):14s}"
        state_word = _STATUS_WORDS.get(status, "UNHEALTHY")
        lines.append(f"{icon} {label} {state_word:12s} {item.get('detail', '')}")
    lines.append(f"Equivalence:    {state.get('equivalence', {}).get('detail', 'unknown')}")
    if state.get("not_deployed_count"):
        lines.append(
            f"Not deployed:   {state['not_deployed_count']} component(s) absent from this "
            f"deployment (informational, not counted as failures)"
        )
    return "\n".join(lines).strip() + "\n"




def notify_guardian(state: dict[str, Any]) -> None:
    """Best-effort push to the WebUI bell. A failed notification must not kill the run.

    This used to call ``subprocess.Popen`` bare, and on 2026-08-25 that raised
    straight out of ``main()``: the guardian ended in a traceback and a non-zero
    exit *instead of* the report it had already rendered -- a watchdog that
    crashes exactly when it finally has something to say. Failures are now
    reported on stderr while the report and exit code stand.
    """
    body = render_guardian_text(state).strip() or "Pantheon observability is unhealthy."
    title = f"{state.get('dead_count', 0)} dead / {state.get('warning_count', 0)} warning in observability"
    god_notify = Path.home() / ".local" / "bin" / "god-notify"
    if not god_notify.is_file():
        return
    try:
        subprocess.Popen(
            [str(god_notify), "Hephaestus", "error", title, body],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        print(
            f"guardian: notification failed ({type(exc).__name__}: {exc}); "
            f"the report above still stands",
            file=sys.stderr,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pantheon health guardian")
    parser.add_argument("--json", action="store_true", help="Emit JSON summary")
    args = parser.parse_args(argv)

    state = collect_observability_state()
    text = render_guardian_text(state)
    # An "n/a" component is not a fault: it means the component is absent from
    # this deployment. Only dead/warning components and measured divergence make
    # the guardian unhealthy -- otherwise the guardian would cry wolf forever
    # about lanes this fleet deliberately does not run.
    healthy = (
        state.get("dead_count", 0) == 0
        and state.get("warning_count", 0) == 0
        and state.get("equivalence", {}).get("status") != "warning"
    )

    if args.json:
        print(json.dumps(state, indent=2, ensure_ascii=False))
    elif not healthy:
        print(text, end="")

    if not healthy:
        notify_guardian(state)

    return 0 if healthy else 1


if __name__ == "__main__":
    raise SystemExit(main())
