#!/usr/bin/env python3
"""Google Calendar (Composio) -> Cal.com availability block sync.

Konan asked for Cal.com availability to reflect his personal Gmail calendar
without creating a Google Cloud OAuth client. The Composio workspace already
holds an ACTIVE Google Calendar connection for konan.rudolph@gmail.com.

## Why this writes date overrides, not Out-of-office entries

The original version of this script wrote Cal.com Out-of-office (OOO) rows via
the v2 API (`POST /v2/me/ooo`). Both halves of that plan turned out to be dead
ends on this deployment (verified 2026-12-21):

1. No v2 API service. `next.config.ts` rewrites `/api/v2/*` to
   `http://localhost:5555`, and the `calcom/cal.com` image ships no API v2 app
   (`@calcom/api-v2` is an empty stub). Every `/api/v2/*` call returns 500
   `ECONNREFUSED 127.0.0.1:5555` — so an API key cannot help.
2. OOO rows do not remove slots for personal event types in this Cal.com
   version: `getAggregatedAvailability` only applies `oooExcludedDateRanges`
   when `isTeamEvent`. Verified empirically — a full-day OutOfOfficeEntry left
   all 32 slots offered on the booking page. OOO only trips at booking-confirm
   time (`ensureAvailableUsers`) and is whole-day regardless.

What does work — also verified against the live booking page — is a date
override: an `Availability` row with `date` set and start/end times replaces
that day's working hours. Blocking 10:00-11:00 local removed exactly the four
15-minute slots inside that hour.

## What this script does

For every day in the next HORIZON_DAYS that has a Google busy block inside
working hours, it writes date-override rows holding the *complement* of the
busy intervals within that day's working hours:

    09:00-17:00 working, busy 10:00-11:00  ->  override 09:00-10:00 + 11:00-17:00
    busy covers the whole working day      ->  override 00:00-00:00 (day off)
    busy outside working hours             ->  no override (nothing to block)

Rows it creates are tracked in ~/.hermes/calcom_busy_state.json. Only rows in
that state file are ever deleted or modified; a date that already carries a
manual override (e.g. Konan's Dec 24 / Dec 25 days off) is skipped and reported,
never touched. When a Google event disappears, the next run removes its
override and the normal weekly hours come back.

## Usage

    python3 calcom_ooo_sync.py --google-only   # print busy blocks from Google
    python3 calcom_ooo_sync.py --dry-run       # show the plan, change nothing
    python3 calcom_ooo_sync.py --apply         # write/remove date overrides

Env: GOOGLE_COMPOSIO_ACCOUNT, GOOGLE_CALENDARS (default primary), GOOGLE_TZ
(fallback only — the schedule's own timezone wins), CALCOM_SSH_HOST,
CALCOM_DB_CONTAINER, CALCOM_SCHEDULE_ID (default: user 1 default schedule).

## The ghost-event loop (Kairos)

If bookings are also written into Google Calendar, the next sync would read
them back as busy and block the slot they occupy. So every event this pipeline
*creates* in Google carries `CALCOM_MARKER` in its description and
`google_busy()` skips any event carrying the marker.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import date as _date
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

SSH_HOST = os.environ.get("CALCOM_SSH_HOST", "konan@100.100.46.52")
DB_CONTAINER = os.environ.get("CALCOM_DB_CONTAINER", "calcom-db")
REMOTE_ENV_FILE = os.environ.get("CALCOM_ENV_FILE", "~/calcom/.env")
GOOGLE_ACCOUNT = os.environ.get("GOOGLE_COMPOSIO_ACCOUNT", "ca_ZIDcNLFos8on")
GOOGLE_CALENDARS = [c.strip() for c in os.environ.get("GOOGLE_CALENDARS", "primary").split(",") if c.strip()]
FALLBACK_TZ = os.environ.get("GOOGLE_TZ", "America/Boise")
CALCOM_MARKER = "cal.com-booking"   # description marker on events this pipeline creates
HORIZON_DAYS = 30
STATE = os.path.expanduser("~/.hermes/calcom_busy_state.json")


def _load_env_file() -> None:
    """Pick up GOOGLE_* from ~/.hermes/.env if not in the environment."""
    path = os.path.expanduser("~/.hermes/.env")
    if not os.path.exists(path):
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


# --------------------------------------------------------------------------- #
# Google Calendar (Composio)
# --------------------------------------------------------------------------- #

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


def _parse(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def google_busy(tmin: datetime, tmax: datetime, tz: ZoneInfo) -> list[dict]:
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
                s = datetime.fromisoformat(start["date"]).replace(tzinfo=tz)
                e = datetime.fromisoformat(end["date"]).replace(tzinfo=tz)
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


# --------------------------------------------------------------------------- #
# Cal.com DB access (relay-7 -> calcom-db container)
# --------------------------------------------------------------------------- #

def _psql(sql: str) -> list[list[str]]:
    """Run SQL against the Cal.com Postgres and return rows as list[list[str]]."""
    remote = (
        f'PW=$(grep -oP "^DATABASE_URL=postgresql://calcom:\\K[^@]+" {REMOTE_ENV_FILE}); '
        f'sudo -n docker exec -i {DB_CONTAINER} psql "postgresql://calcom:$PW@localhost:5432/calcom" '
        '-v ON_ERROR_STOP=1 -q -t -A -F"|"'
    )
    proc = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", SSH_HOST, remote],
        input=sql, capture_output=True, text=True, timeout=120,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"psql failed: {proc.stderr.strip()[:400] or proc.stdout.strip()[:400]}")
    return [ln.split("|") for ln in proc.stdout.splitlines() if ln.strip()]


def _hm(value: str) -> int:
    """'09:00:00' -> minutes since midnight."""
    parts = value.split(":")
    return int(parts[0]) * 60 + int(parts[1])


def _fmt(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}:00"


def _merge(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for s, e in sorted(intervals):
        if e <= s:
            continue
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def _subtract(windows: list[tuple[int, int]], busy: list[tuple[int, int]]) -> list[tuple[int, int]]:
    result = list(windows)
    for bs, be in _merge(busy):
        nxt: list[tuple[int, int]] = []
        for ws, we in result:
            if be <= ws or bs >= we:      # no overlap
                nxt.append((ws, we))
                continue
            if ws < bs:                   # keep the part before the busy block
                nxt.append((ws, min(bs, we)))
            if be < we:                   # keep the part after the busy block
                nxt.append((max(be, ws), we))
        result = nxt
    return _merge(result)


def _schedule_id() -> int:
    env = os.environ.get("CALCOM_SCHEDULE_ID")
    if env:
        return int(env)
    rows = _psql('select "defaultScheduleId" from users where "defaultScheduleId" is not null order by id limit 1;')
    if not rows:
        raise RuntimeError("no default schedule found in Cal.com users table")
    return int(rows[0][0])


def load_schedule(schedule_id: int) -> tuple[ZoneInfo, dict[int, list[tuple[int, int]]]]:
    """-> (schedule timezone, {js weekday 0=Sun..6=Sat: [(start_min, end_min)]})"""
    tz_row = _psql(f'select "timeZone" from "Schedule" where id={schedule_id};')
    tz = ZoneInfo(tz_row[0][0]) if tz_row and tz_row[0][0] else ZoneInfo(FALLBACK_TZ)
    rows = _psql(
        f'select days, "startTime", "endTime" from "Availability" '
        f'where "scheduleId"={schedule_id} and date is null and days is not null;'
    )
    weekly: dict[int, list[tuple[int, int]]] = {}
    for days, st, et in rows:
        wds = [int(x) for x in days.strip("{}").split(",") if x.strip()]
        interval = (_hm(st), _hm(et))
        for wd in wds:
            weekly.setdefault(wd, []).append(interval)
    return tz, {wd: _merge(v) for wd, v in weekly.items()}


def load_overrides(schedule_id: int) -> dict[str, list[dict]]:
    rows = _psql(
        f'select id, date, "startTime", "endTime" from "Availability" '
        f'where "scheduleId"={schedule_id} and date is not null order by date, id;'
    )
    out: dict[str, list[dict]] = {}
    for rid, day, st, et in rows:
        out.setdefault(day, []).append({"id": int(rid), "start": _hm(st), "end": _hm(et)})
    return out


def load_state() -> dict:
    if not os.path.exists(STATE):
        return {"dates": {}}
    try:
        data = json.load(open(STATE, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"dates": {}}
    data.setdefault("dates", {})
    return data


def save_state(state: dict) -> None:
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, sort_keys=True)
    os.replace(tmp, STATE)


# --------------------------------------------------------------------------- #
# Planning
# --------------------------------------------------------------------------- #

def busy_by_local_date(blocks: list[dict], tz: ZoneInfo) -> dict[str, list[tuple[int, int]]]:
    """Clip each UTC busy block to the local calendar dates it touches."""
    per_day: dict[str, list[tuple[int, int]]] = {}
    for b in blocks:
        s_local = b["start"].astimezone(tz)
        e_local = b["end"].astimezone(tz)
        day = s_local.date()
        last = e_local.date() if e_local > s_local else day
        while day <= last:
            day_start = datetime.combine(day, datetime.min.time(), tz)
            day_end = day_start + timedelta(days=1)
            s = max(s_local, day_start)
            e = min(e_local, day_end)
            if e > s:
                per_day.setdefault(day.isoformat(), []).append(
                    (int((s - day_start).total_seconds() // 60), int((e - day_start).total_seconds() // 60))
                )
            day += timedelta(days=1)
    return per_day


def build_plan(blocks: list[dict], tz: ZoneInfo, weekly: dict, overrides: dict, state: dict,
               today: _date) -> tuple[list[dict], list[str]]:
    """Return (actions, warnings). An action is one date's desired override state."""
    actions: list[dict] = []
    warnings: list[str] = []
    ours_ids = {r["id"] for d in state["dates"].values() for r in d.get("rows", [])}
    per_day = busy_by_local_date(blocks, tz)

    candidate_days = set(per_day) | set(state["dates"])
    for day_str in sorted(candidate_days):
        day = _date.fromisoformat(day_str)
        if day < today:
            continue
        js_weekday = (day.weekday() + 1) % 7          # Python Mon=0 -> JS Sun=0
        windows = weekly.get(js_weekday, [])
        existing = overrides.get(day_str, [])
        manual = [o for o in existing if o["id"] not in ours_ids]
        our_rows = [o for o in existing if o["id"] in ours_ids]

        if manual:
            busy_here = _merge(per_day.get(day_str, []))
            if windows and busy_here and _subtract(windows, busy_here) != windows:
                warnings.append(
                    f"{day_str}: manual date override present — busy block inside working hours NOT applied "
                    f"({', '.join(f'{_fmt(s)}-{_fmt(e)}' for s, e in busy_here)})"
                )
            continue
        if not windows:
            if our_rows:
                actions.append({"date": day_str, "rows": [], "reason": "not a working day"})
            continue

        busy = per_day.get(day_str, [])
        remaining = _subtract(windows, busy)
        if remaining == windows:
            desired: list[tuple[int, int]] = []
            reason = "busy outside working hours"
        elif not remaining:
            desired = [(0, 0)]                       # Cal.com day-off convention
            reason = "busy covers the working day"
        else:
            desired = remaining
            reason = "blocked: " + ", ".join(
                f"{_fmt(s)}-{_fmt(e)}" for s, e in _merge(busy)
            )

        current = sorted((o["start"], o["end"]) for o in our_rows)
        if sorted(desired) == current:
            continue
        actions.append({
            "date": day_str,
            "rows": [{"start": _fmt(s), "end": _fmt(e)} for s, e in desired],
            "delete_ids": [o["id"] for o in our_rows],
            "reason": reason,
            "working_hours": [[_fmt(s), _fmt(e)] for s, e in windows],
            "busy": [[_fmt(s), _fmt(e)] for s, e in _merge(busy)],
        })
    return actions, warnings


def apply_actions(schedule_id: int, actions: list[dict], state: dict) -> dict:
    sql_parts: list[str] = ["BEGIN;"]
    for a in actions:
        for rid in a.get("delete_ids", []):
            sql_parts.append(f'DELETE FROM "Availability" WHERE id={int(rid)};')
        if a["rows"]:
            values = ", ".join(
                f"({schedule_id}, '{{}}', '{r['start']}', '{r['end']}', '{a['date']}')" for r in a["rows"]
            )
            sql_parts.append(
                'INSERT INTO "Availability" ("scheduleId", days, "startTime", "endTime", date) '
                f'VALUES {values};'
            )
    sql_parts.append("COMMIT;")
    _psql("\n".join(sql_parts))

    # re-read the rows we now own so the state file holds real ids
    overrides = load_overrides(schedule_id)
    for a in actions:
        if a["rows"]:
            state["dates"][a["date"]] = {
                "rows": [{"id": o["id"], "start": o["start"], "end": o["end"]} for o in overrides.get(a["date"], [])],
                "reason": a["reason"],
            }
        else:
            state["dates"].pop(a["date"], None)
    save_state(state)
    return state


def main() -> int:
    ap = argparse.ArgumentParser(description="Google Calendar -> Cal.com availability block sync")
    ap.add_argument("--google-only", action="store_true", help="print Google busy blocks only")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true", help="write date overrides to Cal.com")
    ap.add_argument("--quiet", action="store_true", help="print nothing when there is nothing to report (cron mode)")
    ap.add_argument("--days", type=int, default=HORIZON_DAYS)
    args = ap.parse_args()

    _load_env_file()
    schedule_id = _schedule_id()
    tz, weekly = load_schedule(schedule_id)
    now = datetime.now(timezone.utc)
    blocks = google_busy(now, now + timedelta(days=args.days), tz)
    if args.google_only:
        print(json.dumps({"ok": True, "blocks": len(blocks), "timezone": str(tz), "events": [
            {"id": b["id"], "start": b["start"].strftime("%Y-%m-%dT%H:%M:%S.000Z"),
             "end": b["end"].strftime("%Y-%m-%dT%H:%M:%S.000Z"),
             "summary": b["summary"], "calendar": b["calendar"]} for b in blocks]}, indent=2))
        return 0

    overrides = load_overrides(schedule_id)
    state = load_state()
    actions, warnings = build_plan(blocks, tz, weekly, overrides, state, now.astimezone(tz).date())

    out = {"ok": True, "blocks": len(blocks), "schedule_id": schedule_id, "timezone": str(tz),
           "dates_managed": len(state["dates"]), "actions": actions, "warnings": warnings}
    if args.apply:
        apply_actions(schedule_id, actions, state)
        out["applied"] = len(actions)
    if args.quiet and not actions and not warnings:
        return 0
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
