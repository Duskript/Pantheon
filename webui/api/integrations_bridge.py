"""integrations_bridge.py — Control integrations adapter for the Olympus UI.

Read-only health for Composio and the other external integrations surfaced in
Control → Integrations. No tokens, secrets or credentials are ever exposed:
only booleans, counts and human-readable notes leave this module.

Endpoints:
  GET /api/control/integrations → all integration statuses

Composio specifically:

The Composio bridge (composio-bridge, systemd user unit, http://127.0.0.1:8789)
owns the project API key and the reusable Tool Router Session, so this module
asks the bridge for its state rather than guessing from the environment.  A bare
env-var check cannot tell the three cases apart that actually matter to an
operator:

  * no key configured at all            → ``not_configured``
  * a key is present but Composio said  → ``key_invalid`` (with Composio's own
    it is invalid / the wrong kind         message, e.g. the ``ck_`` vs ``ak_``
                                           project-key mix-up)
  * a live session with N connections   → ``active``
  * the bridge is not running           → ``bridge_unreachable``

See ``docs/COMPOSIO_SETUP.md`` for the operator-facing walkthrough.
"""

from __future__ import annotations

import json
import os
import urllib.request

from api.helpers import bad, j


COMPOSIO_BRIDGE_URL = os.environ.get("COMPOSIO_BRIDGE_URL", "http://127.0.0.1:8789")


def _composio_status():
    """Report Composio bridge state without ever exposing the key.

    The bridge is the source of truth, not this process's environment. On a
    client install the project key lives only in ``composio-bridge/.env``, so an
    env-var check here would report ``not_configured`` for a perfectly live
    bridge — the exact false negative that made "connections never worked" look
    like a UI problem.

    Returns a small dict the UI can render directly:

        {"configured": bool, "status": str, "note": str, ...}

    where ``status`` is one of ``not_configured``, ``active``, ``key_invalid``
    or ``bridge_unreachable``.
    """
    status = {"configured": False, "status": "bridge_unreachable", "note": ""}

    try:
        with urllib.request.urlopen(f"{COMPOSIO_BRIDGE_URL}/health", timeout=4) as resp:
            health = json.load(resp)
    except Exception as exc:  # noqa: BLE001 — a status endpoint must never raise
        status["bridge"] = False
        status["note"] = (
            f"Composio bridge not reachable on {COMPOSIO_BRIDGE_URL} "
            f"({exc.__class__.__name__}). Start it with: "
            "systemctl --user start composio-bridge"
        )
        return status

    status["bridge"] = True
    status["configured"] = bool(health.get("configured"))
    status["key_valid"] = bool(health.get("key_valid"))
    status["connections"] = int(health.get("connections") or 0)

    if health.get("composio"):
        status["status"] = "active"
        status["note"] = f"{status['connections']} connection(s)"
    elif not status["configured"]:
        status["status"] = "not_configured"
        status["note"] = (
            health.get("error")
            or "No Composio project key yet. Open the Connect Accounts page "
               "(composio-connect.service) to add one."
        )
    else:
        status["status"] = "key_invalid"
        status["note"] = health.get("error") or "bridge reports no Composio session"
    return status


def _google_status():
    """Google identity state, without naming any account.

    Google accounts are connected through Composio, so this entry only says
    which services are available and where their state lives. It must never
    carry a hard-coded address: an install ships to a client, and an operator's
    mailbox in the UI is both wrong and a credential-hygiene leak.
    """
    return {
        "status": "managed_by_composio",
        "services": ["gmail", "googlecalendar", "googledrive"],
        "note": (
            "Each Google account is connected by its owner through Composio; "
            "see the Composio entry for the live state."
        ),
    }


def _github_status():
    """Check GitHub integration state."""
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    return {
        "configured": bool(token),
        "status": "active" if token else "not_configured",
    }


def handle_integrations(handler, parsed):
    path = parsed.path
    if path == "/api/control/integrations":
        return j(handler, {
            "integrations": {
                "composio": _composio_status(),
                "google": _google_status(),
                "github": _github_status(),
            }
        })
    return False
