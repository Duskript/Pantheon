#!/usr/bin/env python3
"""Google Calendar (Composio) -> Cal.com "out of office" busy sync.

Konan asked for Cal.com availability to reflect his *personal Gmail calendar*
without creating a Google Cloud OAuth client. The Composio workspace already
holds an ACTIVE Google Calendar connection for konan.rudolph@gmail.com, so this
script reads busy blocks from it and writes them into Cal.com as Out-of-office
entries (v2 API `/v2/me/ooo`), tagged `google-sync <eventId>` so only our own
blocks are ever touched.

## The ghost-event loop (Kairos)

If bookings are also written into Google Calendar, the next sync would read them
back as busy and block the slot they occupy. So:

- every event this pipeline *creates* in Google carries `CALCOM_MARKER` in its
  description; `google_busy()` skips any event carrying the marker
- outgoing Google copies are keyed by booking uid in `STATE` and reconciled by a
  separate reconciler (see `bookings_sync.py`); a cancelled/rescheduled booking
  removes/moves its Google copy, so no ghost survives to become a busy block

## Usage

    python3 calcom_ooo_sync.py --google-only     # print busy blocks from Google, no Cal.com calls
    python3 calcom_ooo_sync.py --dry-run         # diff vs Cal.com OOO, print actions, write nothing
    python3 calcom_ooo_sync.py --apply           # create/delete OOO entries in Cal.com

Env: CALCOM_API_KEY (Settings -> Developer -> API keys), CALCOM_BASE
(default https://book.theoforgesolutions.com), GOOGLE_COMPOSIO_ACCOUNT,
GOOGLE_CALENDARS (comma list, default primary), GOOGLE_TZ (default America/Boise).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

CALCOM_BASE = os.environ.get("CALCOM_BASE", "https://book.theoforgesolutions.com").rstrip("/")
CALCOM_API_KEY = os.environ.get("CALCOM_API_KEY", "")
GOOGLE_ACCOUNT = os.environ.get("GOOGLE_COMPOSIO_ACCOUNT", "ca_ZIDcNLFos8on")
GOOGLE_CALENDARS = [c.strip() for c in os.environ.get("GOOGLE_CALENDARS", "primary").split(",") if c.strip()]
TZ = ZoneInfo(os.environ.get("GOOGLE_TZ", "America/Boise"))
SYNC_TAG = "google-sync"
CALCOM_MARKER = "cal.com-booking"   # description marker on events this pipeline creates
HORIZON_DAYS = 30
STATE = os.path.expanduser("~/.hermes/calcom_ooo_state.json")


def _load_env_file() -> None:
    """Pick up CALCOM_API_KEY / GOOGLE_* from ~/.hermes/.env if not in the environment."""
    path = os.path.expanduser("~/.hermes/.env")
    if not os.path.exists(path):
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _composio(slug: str, data: dict) -> dict:
    cmd = ["composio", "execute", slug, "--account", GOOGLE_ACCOUNT, "-d", json.dumps(data)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    out = proc.stdout.strip()
    i = out.find("{")
    if i > 0:
        out = out[i:]
    try:
        return json.loads(out)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"composio {slug}: non-JSON ({proc.stdout[:160]!r} / {proc.stderr[:160]!r})") from exc


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _parse(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def google_busy(tmin: datetime, tmax: datetime) -> list[dict]:
    """Busy blocks from the connected Google Calendars, skipping our own booking copies."""
    blocks: list[dict] = []
    for cal in GOOGLE_CALENDARS:
        res = _composio("GOOGLECALENDAR_EVENTS_LIST", {
            "calendarId": cal,
            "timeMin": tmin.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "timeMax": tmax.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "singleEvents": True,
            "orderBy": "startTime",
            "maxResults": 250,
        })
        if not res.get("successful"):
            raise RuntimeError(f"google calendar list failed: {str(res.get('error'))[:200]}")
        items = ((res.get("data") or {}).get("items") or [])
        for it in items:
            if it.get("status") == "cancelled":
                continue
            if it.get("transparency") == "transparent":
                continue  # marked "free" in Google
            desc = it.get("description") or ""
            if CALCOM_MARKER in desc:
                continue  # our own booking copy -> not a busy source
            start = it.get("start") or {}
            end = it.get("end") or {}
            if start.get("dateTime") and end.get("dateTime"):
                s = _parse(start["dateTime"])
                e = _parse(end["dateTime"])
            elif start.get("date") and end.get("date"):
                s = datetime.fromisoformat(start["date"]).replace(tzinfo=TZ)
                e = datetime.fromisoformat(end["date"]).replace(tzinfo=TZ)
            else:
                continue
            if not s or not e or e <= s:
                continue
            if e <= tmin or s >= tmax:
                continue
            blocks.append({"id": it.get("id"), "start": s.astimezone(timezone.utc),
                           "end": e.astimezone(timezone.utc),
                           "summary": it.get("summary") or "", "calendar": cal})
    blocks.sort(key=lambda b: b["start"])
    return blocks


def _cal_api(method: str, path: str, body: dict | None = None) -> dict:
    import urllib.error
    import urllib.request
    if not CALCOM_API_KEY:
        raise RuntimeError("CALCOM_API_KEY is not set (Settings -> Developer -> API keys)")
    url = f"{CALCOM_BASE}/api/v2{path}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {CALCOM_API_KEY}")
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"cal.com {method} {path} -> {e.code} {e.read().decode()[:200]}") from e
    return json.loads(raw) if raw else {}


def list_ooo() -> list[dict]:
    res = _cal_api("GET", "/me/ooo")
    data = res.get("data") if isinstance(res, dict) else None
    return data if isinstance(data, list) else (data or {}).get("ooo", []) if isinstance(data, dict) else []


def build_plan(blocks: list[dict], existing_ooo: list[dict], now: datetime) -> tuple[list[dict], list[str]]:
    """Diff busy blocks against our tagged OOO entries -> (to_create, ooo_ids_to_delete)."""
    ours = {}
    for o in existing_ooo:
        notes = str(o.get("notes") or "")
        if notes.startswith(SYNC_TAG):
            ours[notes.split()[1] if len(notes.split()) > 1 else o.get("id")] = o
    desired = {}
    for b in blocks:
        if b["end"] <= now:
            continue
        desired[b["id"]] = {
            "start": _iso(b["start"]), "end": _iso(b["end"]),
            "notes": f"{SYNC_TAG} {b['id']}",
            "reason": "unspecified",
        }
    to_create, to_delete = [], []
    for gid, d in desired.items():
        cur = ours.get(gid)
        if cur and cur.get("start") == d["start"] and cur.get("end") == d["end"]:
            continue
        if cur:
            to_delete.append(cur.get("id"))  # changed -> recreate
        to_create.append(d)
    for gid, cur in ours.items():
        if gid not in desired:  # gone from Google / cancelled
            to_delete.append(cur.get("id"))
    return to_create, [x for x in to_delete if x]


def main() -> int:
    ap = argparse.ArgumentParser(description="Google Calendar -> Cal.com OOO sync")
    ap.add_argument("--google-only", action="store_true", help="print Google busy blocks only")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true", help="write OOO entries to Cal.com")
    ap.add_argument("--days", type=int, default=HORIZON_DAYS)
    args = ap.parse_args()

    _load_env_file()
    now = datetime.now(timezone.utc)
    blocks = google_busy(now, now + timedelta(days=args.days))
    if args.google_only:
        print(json.dumps({"ok": True, "blocks": len(blocks), "events": [
            {"id": b["id"], "start": _iso(b["start"]), "end": _iso(b["end"]),
             "summary": b["summary"], "calendar": b["calendar"]} for b in blocks]}, indent=2))
        return 0

    existing = list_ooo()
    to_create, to_delete = build_plan(blocks, existing, now)
    out = {"ok": True, "blocks": len(blocks), "existing_ooo": len(existing),
           "to_create": len(to_create), "to_delete": len(to_delete),
           "plan": {"create": to_create, "delete": to_delete}}
    if args.apply:
        for oid in to_delete:
            _cal_api("DELETE", f"/me/ooo/{oid}")
        created = []
        for entry in to_create:
            res = _cal_api("POST", "/me/ooo", entry)
            created.append(res.get("data", res))
        out["applied"] = {"deleted": len(to_delete), "created": len(created)}
        out["plan"] = {"create": created, "delete": to_delete}
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
