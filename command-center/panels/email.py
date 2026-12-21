"""Email approvals — the existing pantheon-drafts queue, reviewed on the phone.

## Ownership
The dashboard does not keep a second draft store. It reads the same SQLite
records as the Discord OpenUI cards and the Photon numbered replies. The
plugin at ~/.hermes/plugins/pantheon-drafts owns schema, sending and Gmail
attachments; this module owns only presentation and the dashboard's action
entry points.

## Decision safety
`pantheon-drafts.claim_decision` performs one `BEGIN IMMEDIATE` transaction.
It checks that the row is still pending and that its content fingerprint
matches the token shown with the review card. Only the winner receives the
draft row and can call `_gmail_send`. A simultaneous card click, phone reply
or second browser tab gets the current state and detail without touching the
mail transport. If the transport fails, the row becomes `send_failed`; the UI
never retries implicitly because Gmail may have accepted the message before an
error was reported.

## Privacy
This panel sets VOLATILE=True and PRIVATE_ERRORS=True. Mail bodies, recipients
and attachment paths are not written to the panel cache or the action log.
The notification endpoint hashes only need identities server-side. Attachments
are displayed by basename and checked again by the plugin immediately before
sending; a missing promised file is a hard refusal.
"""
from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path

from panels import _common as c

ID = "email"
TITLE = "Email approvals"
SUBTITLE = "Review and send queued mail"
ICON = "mail"
ORDER = 4
TTL = 0
VOLATILE = True
PRIVATE_ERRORS = True

DB_PATH = c.HERMES_HOME / "pantheon" / "pantheon-drafts.db"
PLUGIN_PATH = c.HERMES_HOME / "plugins" / "pantheon-drafts" / "__init__.py"
_PLUGIN = None


def _plugin():
    """Load the real installed plugin for its token and decision helpers only."""
    global _PLUGIN
    if _PLUGIN is None:
        spec = importlib.util.spec_from_file_location("cc_pantheon_drafts", PLUGIN_PATH)
        if spec is None or spec.loader is None:
            raise RuntimeError("pantheon-drafts plugin unavailable")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _PLUGIN = module
    # Tests and alternate installs may override the queue location.
    _PLUGIN.DB_PATH = DB_PATH
    return _PLUGIN


def _read(sql: str, params: tuple = ()) -> list[dict]:
    if not DB_PATH.is_file():
        return []
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=5)
    con.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in con.execute(sql, params).fetchall()]
    finally:
        con.close()


def _attachments(raw: str) -> list[str]:
    names = []
    for value in str(raw or "").split(","):
        value = value.strip()
        if not value:
            continue
        path = Path(value)
        names.append(f"{path.name} (missing on disk)" if not path.is_file() else path.name)
    return names


def gather(ctx: dict) -> dict:
    plugin = _plugin()
    try:
        pending = _read("SELECT * FROM drafts WHERE state='pending' ORDER BY created_at")
        history = _read(
            "SELECT id, created_at, to_name, subject, state, decided_at, error, attachment "
            "FROM drafts WHERE state<>'pending' ORDER BY decided_at DESC, created_at DESC LIMIT 12"
        )
    except sqlite3.Error:
        return {"blocks": [{"type": "note", "tone": "bad",
                            "text": "Draft queue unreadable. No mail was sent."}], "needs": []}

    blocks: list[dict] = []
    if pending:
        blocks.append({"type": "note", "tone": "warn",
                       "text": f"{len(pending)} draft{'s' if len(pending) != 1 else ''} waiting for approval. "
                               "Review the full message and attachments before sending."})
        cards = []
        for draft in pending:
            attachments = _attachments(draft.get("attachment") or "")
            body = draft.get("body") or ""
            lines = [f"To: {draft.get('to_name') or ''} <{draft.get('to_email')}>"]
            if draft.get("cc"):
                lines.append(f"CC: {draft['cc']}")
            if attachments:
                lines.append("Attachments: " + ", ".join(attachments))
            lines += ["\n" + body]
            if draft.get("rework_note"):
                lines += ["\nRequested revision: " + str(draft["rework_note"])]
            token = plugin.draft_token(draft)
            cards.append({
                "title": draft.get("subject") or "(no subject)",
                "body": "\n".join(lines), "pre": True,
                "meta": f"queued {c.ago(draft.get('created_at'))}",
                "badges": [{"text": "needs approval", "tone": "warn"}],
                "actions": [
                    {"label": "Approve & send", "kind": "action", "action": "approve",
                     "payload": {"draft_id": draft["id"], "token": token},
                     "tone": "primary", "confirm": True,
                     "confirmText": f"Send “{draft.get('subject') or draft['id']}” to {draft.get('to_email')}?"},
                    {"label": "Request rework", "kind": "prompt", "action": "rework",
                     "placeholder": "What should change?",
                     "payload": {"draft_id": draft["id"], "token": token}},
                    {"label": "Discard", "kind": "action", "action": "discard",
                     "payload": {"draft_id": draft["id"], "token": token}, "tone": "bad", "confirm": True,
                     "confirmText": "Discard this draft? Nothing will be sent."},
                ],
            })
        blocks.append({"type": "cards", "title": "Awaiting approval", "items": cards})
    else:
        blocks.append({"type": "note", "tone": "good", "text": "No email drafts waiting for approval."})

    if history:
        labels = {"sent": "sent", "discarded": "discarded", "rework_requested": "rework requested",
                  "sending": "sending", "send_failed": "send failed", "void": "void"}
        blocks.append({"type": "list", "title": "Recent decisions", "items": [{
            "title": item.get("subject") or item["id"],
            "sub": (item.get("to_name") or "") + (" · " + str(item["error"])[:180] if item.get("error") else ""),
            "meta": f"{labels.get(item.get('state'), item.get('state'))} · "
                    f"{c.ago(item.get('decided_at') or item.get('created_at'))}",
            "tone": "bad" if item.get("state") == "send_failed" else "muted",
        } for item in history]})

    needs = [{"id": d["id"], "title": f"Email approval — {d.get('subject') or d['id']}",
              "detail": f"to {d.get('to_email')} · {c.ago(d.get('created_at'))}",
              "tone": "warn", "panel": ID} for d in pending]
    return {"blocks": blocks, "needs": needs}


def _act(payload: dict, action: str) -> dict:
    draft_id = str(payload.get("draft_id") or "")
    token = str(payload.get("token") or "")
    if not draft_id or not token:
        return {"ok": False, "message": "Draft reference missing — refresh before deciding."}
    plugin = _plugin()
    rows = _read("SELECT * FROM drafts WHERE id=?", (draft_id,))
    if not rows:
        return {"ok": False, "message": "Draft no longer exists — refresh."}
    note = str(payload.get("text") or "").strip()[:1000]
    state, detail, sent_id = plugin._apply_decision(rows[0], action, actor="command-center", token=token)
    # A losing claim returns the winner's state. Never report that unrelated
    # terminal state as success for this action (e.g. discard after rework).
    if detail.startswith(("already ", "draft changed", "another decision", "unrecognised action")):
        return {"ok": False, "message": detail}
    if state == "rework_requested" and note:
        try:
            con = sqlite3.connect(DB_PATH, timeout=10)
            try:
                con.execute("UPDATE drafts SET rework_note=? WHERE id=? AND state='rework_requested'",
                            (note, draft_id))
                con.commit()
            finally:
                con.close()
        except sqlite3.Error:
            pass
    if state == "sent":
        return {"ok": True, "message": "Approved and sent."}
    if state == "send_failed":
        return {"ok": False, "message": f"Send failed: {detail}. No automatic retry was attempted."}
    if state == "discarded":
        return {"ok": True, "message": "Draft discarded. Nothing was sent."}
    if state == "rework_requested":
        return {"ok": True, "message": "Rework requested. Nothing was sent."}
    return {"ok": False, "message": detail or "The draft changed — refresh and review again."}


ACTIONS = {
    "approve": lambda payload: _act(payload, "send"),
    "discard": lambda payload: _act(payload, "discard"),
    "rework": lambda payload: _act(payload, "rework"),
}
