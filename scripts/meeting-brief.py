#!/usr/bin/env python3
"""meeting-brief.py — 30-minutes-before meeting brief for Konan.

Runs from Hermes cron every 10 minutes (no_agent). For any qualifying calendar
event starting 25-35 minutes from now, emits ONE brief to stdout (cron delivers it);
prints nothing otherwise.

Brief = WHO (attendees + CRM role) · THE BUSINESS (CRM + Ichor dossier/claims) ·
WHERE THINGS STAND (pipeline + open threads) · LAST CONTACT (Gmail + CRM) · TALKING POINTS.

State: ~/.hermes/meeting_brief_state.json keyed by "<event id>|<start iso>"
(one brief per event occurrence; a reschedule re-fires).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sqlite3
import subprocess
import sys
import urllib.parse
import urllib.request

HOME = "/home/konan"
HERMES = f"{HOME}/.hermes"
ICHOR_DB = f"{HERMES}/ichor.db"
STATE_FILE = f"{HERMES}/meeting_brief_state.json"
COMPOSIO_BIN = os.environ.get("COMPOSIO_BIN", f"{HOME}/.local/bin/composio")
TZ = os.environ.get("BRIEFING_TZ", "America/Boise")
GMAIL_ACCOUNTS = (
    ("business", os.environ.get("BRIEFING_BUSINESS_GMAIL_ACCOUNT", "hermes-cruz")),
    ("personal", os.environ.get("BRIEFING_GMAIL_ACCOUNT", "ca_HpNmlLhekp9e")),
)
OWN_EMAILS = {"konan.rudolph@gmail.com", "konan@theoforgesolutions.com"}
BUSINESS_WORDS = re.compile(
    r"\b(call|meeting|demo|client|proposal|review|sync|consult|discovery|check-?in|"
    r"standup|1:1|interview|kickoff|onboard|walkthrough|scope|quote|estimate|site visit|"
    r"strategy|planning|theoforge|crm|twenty|contract|follow-?up)\b", re.I)
PERSONAL_WORDS = re.compile(
    r"\b(gym|workout|doctor|dentist|haircut|pick ?up|drop ?off|school|lunch with (?!client)|"
    r"dinner with|family|birthday|anniversary|therapy|vet|church)\b", re.I)


def env(key, default=""):
    val = os.environ.get(key)
    if val:
        return val
    try:
        with open(f"{HERMES}/.env") as fh:
            for line in fh:
                if line.startswith(key + "="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return default


def now_local():
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo(TZ))
    except Exception:  # noqa: BLE001
        return dt.datetime.now(dt.timezone.utc)


def composio(slug, payload, account=None, timeout=120):
    cmd = [COMPOSIO_BIN, "execute", slug]
    if account:
        cmd += ["--account", account]
    cmd += ["-d", json.dumps(payload)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        out = json.loads((r.stdout or "").strip() or "{}")
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return None
    if not out.get("successful", True):
        return None
    if out.get("storedInFile"):
        try:
            with open(out.get("outputFilePath") or "") as fh:
                out = json.load(fh)
        except (OSError, json.JSONDecodeError):
            return None
    data = out.get("data")
    return data if isinstance(data, dict) else None


def upcoming_events(now, lo_min, hi_min):
    tmin = (now + dt.timedelta(minutes=lo_min)).isoformat()
    tmax = (now + dt.timedelta(minutes=hi_min)).isoformat()
    data = composio("GOOGLECALENDAR_EVENTS_LIST", {
        "calendarId": "primary",
        "timeMin": tmin, "timeMax": tmax,
        "singleEvents": True, "orderBy": "startTime", "maxResults": 10,
    })
    return (data or {}).get("items") or []


def parse_dt(node):
    raw = (node or {}).get("dateTime")
    if not raw:
        return None
    try:
        return dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def qualifies(ev):
    start = parse_dt(ev.get("start"))
    if start is None:
        return False  # all-day
    if (ev.get("status") or "confirmed") == "cancelled":
        return False
    attendees = [a for a in (ev.get("attendees") or []) if isinstance(a, dict)]
    me = [a for a in attendees if a.get("self")]
    if any((a.get("responseStatus") == "declined") for a in me):
        return False
    externals = [a for a in attendees
                 if not a.get("self") and (a.get("email") or "").lower() not in OWN_EMAILS
                 and a.get("responseStatus") != "declined"]
    title = ev.get("summary") or ""
    if PERSONAL_WORDS.search(title) and not externals:
        return False
    return bool(externals) or bool(BUSINESS_WORDS.search(title))


def load_state():
    try:
        with open(STATE_FILE) as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(state, now):
    cutoff = (now - dt.timedelta(days=30)).timestamp()
    pruned = {k: v for k, v in state.items() if float(v or 0) >= cutoff}
    with open(STATE_FILE, "w") as fh:
        json.dump(pruned, fh, indent=1)


# ── Twenty CRM (REST) ──────────────────────────────────────────────────────

def twenty_rest(obj, limit=200):
    base = env("TWENTY_BASE_URL").rstrip("/")
    key = env("TWENTY_API_KEY")
    if not base or not key:
        return []
    url = f"{base}/rest/{obj}?limit={limit}"
    reqo = urllib.request.Request(url, headers={"Authorization": "Bearer " + key})
    try:
        with urllib.request.urlopen(reqo, timeout=20) as resp:
            data = json.loads(resp.read().decode()).get("data", {})
        return data.get(obj) or []
    except Exception:  # noqa: BLE001
        return []


def crm_lookup(emails, names):
    people = twenty_rest("people")
    companies = twenty_rest("companies")
    opps = twenty_rest("opportunities")
    email_set = {e.lower() for e in emails if e}
    name_l = [n.lower() for n in names if n]
    matched_people, matched_companies = [], []
    for p in people:
        pe = ((p.get("emails") or {}).get("primaryEmail") or "").lower()
        pn = " ".join(filter(None, [(p.get("name") or {}).get("firstName"),
                                    (p.get("name") or {}).get("lastName")])).strip()
        if (pe and pe in email_set) or (pn and any(n in pn.lower() or pn.lower() in n for n in name_l if len(n) > 3)):
            matched_people.append({
                "name": pn or pe, "email": pe, "job": p.get("jobTitle") or "",
                "created": (p.get("createdAt") or "")[:10],
                "updated": (p.get("updatedAt") or "")[:10],
            })
    domains = {e.split("@")[-1].lower() for e in email_set if "@" in e}
    free = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "icloud.com", "proton.me"}
    for c in companies:
        cn = (c.get("name") or "").strip()
        dom = ((c.get("domainName") or {}).get("primaryLinkUrl") or "")
        host = re.sub(r"^https?://", "", dom).strip("/").split("/")[0].lower()
        if (host and host in domains and host not in free) or \
           any(n in cn.lower() or cn.lower() in n for n in name_l if len(n) > 3):
            matched_companies.append({
                "name": cn, "domain": host, "id": c.get("id"),
                "city": (c.get("address") or {}).get("addressCity") or "",
                "updated": (c.get("updatedAt") or "")[:10],
            })
    comp_names = {c["name"].lower() for c in matched_companies}
    matched_opps = []
    for o in opps:
        on = (o.get("name") or "")
        if any(cn in on.lower() for cn in comp_names) or any(n in on.lower() for n in name_l if len(n) > 3):
            amt = (o.get("amount") or {}).get("amountMicros") or 0
            try:
                dollars = float(amt) / 1_000_000
            except (TypeError, ValueError):
                dollars = 0.0
            matched_opps.append({
                "name": on, "stage": o.get("stage"), "amount": dollars,
                "close": (o.get("closeDate") or "")[:10],
            })
    return {"people": matched_people, "companies": matched_companies, "opps": matched_opps}


# ── Ichor lookups ──────────────────────────────────────────────────────────

def ichor_conn():
    try:
        con = sqlite3.connect(f"file:{ICHOR_DB}?mode=ro", uri=True, timeout=15)
        con.row_factory = sqlite3.Row
        return con
    except sqlite3.Error:
        return None


def ichor_profile(con, emails, names, company_names):
    """Entity by email handle → related claims / dossier / open threads."""
    eids, rows = [], []
    if con is None:
        return {"entities": [], "claims": [], "threads": []}
    for e in emails:
        r = con.execute("select entity_id from entity_handles where kind='email' and lower(value)=lower(?) limit 1",
                        (e,)).fetchone()
        if r:
            eids.append(int(r[0]))
    for n in names + company_names:
        r = con.execute(
            "select id from entities where lower(name)=lower(?) and status='active'"
            " order by (type_id='person') desc, (is_system=1) desc, id limit 1", (n,)).fetchone()
        if r:
            eids.append(int(r[0]))
    # email domain -> org entity via domain handle
    for e in emails:
        if "@" not in e:
            continue
        dom = e.split("@")[-1].lower()
        if dom in ("gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "icloud.com", "proton.me"):
            continue
        r = con.execute("select entity_id from entity_handles where kind='domain' and lower(value)=? limit 1",
                        (dom,)).fetchone()
        if r:
            eids.append(int(r[0]))
    eids = list(dict.fromkeys(eids))[:6]
    for eid in eids:
        r = con.execute("select id, name, type_id, is_system, substr(coalesce(summary,''),1,220) summary,"
                        " substr(coalesce(updated_at,''),1,10) updated from entities where id=?", (eid,)).fetchone()
        if r:
            rows.append(dict(r))
    claims, threads = [], []
    for e in rows:
        for c in con.execute(
                "select id, substr(text,1,180) text, status, zone, substr(coalesce(valid_from,''),1,10) from ichor_claims"
                " where status in ('confirmed','hypothesis') and (lower(coalesce(subject,''))=lower(?)"
                " or lower(coalesce(object,''))=lower(?) or lower(text) like ?)"
                " order by (status='confirmed') desc, id desc limit 4",
                (e["name"], e["name"], f"%{e['name'].lower()}%")):
            claims.append(dict(c))
        for t in con.execute(
                "select t.id, t.title, t.status from thread_nodes tn join threads t on t.id=tn.thread_id"
                " where tn.entity_id=? and t.status='open' order by t.id desc limit 4", (e["id"],)):
            threads.append(dict(t))
    # dedupe claims/threads
    claims = list({c["id"]: c for c in claims}.values())[:6]
    threads = list({t["id"]: t for t in threads}.values())[:5]
    return {"entities": rows, "claims": claims, "threads": threads}


def last_contact_via_gmail(emails):
    if not emails:
        return None
    query = " OR ".join([f"from:{e} OR to:{e}" for e in emails[:2]])
    for label, acct in GMAIL_ACCOUNTS:
        data = composio("GMAIL_FETCH_EMAILS",
                        {"query": query[:180], "max_results": 3}, account=acct, timeout=90)
        msgs = (data or {}).get("messages") or (data or {}).get("emails") or []
        if msgs:
            m = msgs[0] if isinstance(msgs, list) else {}
            stamp = m.get("messageTimestamp") or m.get("date") or m.get("internalDate") or ""
            preview = m.get("preview")
            if isinstance(preview, dict):
                preview = preview.get("body") or ""
            return {
                "box": label,
                "date": str(stamp)[:10],
                "subject": str(m.get("subject") or "")[:120],
                "from": str(m.get("sender") or m.get("from") or "")[:80],
                "preview": re.sub(r"\s+", " ", str(preview or ""))[:120],
            }
    return None


def render(ev, now, crm, ich, last_mail):
    start = parse_dt(ev.get("start"))
    tz = now.tzinfo

    def hhmm(x):
        return x.astimezone(tz).strftime("%H:%M") if x and tz else ""

    title = ev.get("summary") or "(no title)"
    attendees = [a for a in (ev.get("attendees") or []) if isinstance(a, dict) and not a.get("self")]
    external_emails = [(a.get("email") or "").lower() for a in attendees
                       if (a.get("email") or "").lower() not in OWN_EMAILS]
    names = [a.get("displayName") or (a.get("email") or "").split("@")[0] for a in attendees
             if (a.get("email") or "").lower() not in OWN_EMAILS]
    company_names = [c["name"] for c in crm.get("companies", [])]

    lines = []
    head = f"⏰ MEETING IN 30 MIN — {title} @ {hhmm(start)}"
    lines.append(head)
    if ev.get("location"):
        lines.append(f"📍 {str(ev['location'])[:120]}")
    if ev.get("hangoutLink"):
        lines.append(f"🔗 {ev['hangoutLink']}")
    elif ev.get("htmlLink"):
        lines.append(f"🔗 {ev['htmlLink'][:160]}")

    lines.append("")
    lines.append("👤 WHO")
    if attendees:
        for a in attendees[:8]:
            email = (a.get("email") or "").lower()
            if email in OWN_EMAILS:
                continue
            person = next((p for p in crm.get("people", []) if p.get("email") == email), None)
            nm = a.get("displayName") or (person or {}).get("name") or email.split("@")[0]
            extra = []
            if person and person.get("job"):
                extra.append(person["job"])
            if a.get("responseStatus") and a.get("responseStatus") != "accepted":
                extra.append(f"RSVP {a['responseStatus']}")
            lines.append(f"• {nm} <{email}>" + (f" — {'; '.join(extra)}" if extra else ""))
    else:
        lines.append("• (no external invitee on the calendar event — check the thread)")

    lines.append("")
    lines.append("🏢 THE BUSINESS")
    wrote_any = False
    for c in crm.get("companies", [])[:2]:
        wrote_any = True
        lines.append(f"• {c['name']}" + (f" ({c['city']})" if c.get("city") else "")
                     + (f" · {c['domain']}" if c.get("domain") else ""))
    for e in ich.get("entities", [])[:3]:
        if e.get("summary"):
            wrote_any = True
            lines.append(f"• {e['name']}: {e['summary']}")
    if not wrote_any:
        lines.append("• no CRM/Ichor record found — new or unlinked contact")

    pend = crm.get("opps", [])
    if pend:
        lines.append("")
        lines.append("📌 PENDING (CRM)")
        for o in pend[:3]:
            amt = f"${o['amount']:,.0f}" if o.get("amount") else "amount n/a"
            lines.append(f"• {o['name'][:90]} — {o.get('stage') or 'stage?'} · {amt}"
                         + (f" · close {o['close']}" if o.get("close") else ""))

    threads = ich.get("threads", [])
    if threads:
        lines.append("")
        lines.append("📂 OPEN THREADS (Ichor)")
        for t in threads[:4]:
            lines.append(f"• {t['title'][:110]}")

    claims = ich.get("claims", [])
    if claims:
        lines.append("")
        lines.append("🧠 WHAT YOU KNOW")
        for c in claims[:5]:
            mark = "✓" if c.get("status") == "confirmed" else "~"
            lines.append(f"• {mark} {c['text'][:150]}")

    lines.append("")
    lines.append("📨 LAST CONTACT")
    if last_mail:
        lines.append(f"• {last_mail.get('date') or '?'} — {last_mail.get('subject') or '(no subject)'}"
                     f" ({last_mail.get('box')} Gmail)")
        if last_mail.get("preview"):
            lines.append(f"  \"{last_mail['preview'][:120]}\"")
    else:
        latest = None
        for p in crm.get("people", []):
            if p.get("updated"):
                latest = max(latest or "", p["updated"])
        if latest:
            lines.append(f"• no recent mail found · CRM record touched {latest}")
        else:
            lines.append("• no prior contact found in mail or CRM")

    return "\n".join(lines)


def run(window_lo=25, window_hi=35):
    now = now_local()
    events = upcoming_events(now, window_lo, window_hi)
    state = load_state()
    fired = False
    for ev in events:
        if not qualifies(ev):
            continue
        start = parse_dt(ev.get("start"))
        key = f"{ev.get('id')}|{start.isoformat() if start else ''}"
        if key in state:
            continue
        attendees = [a for a in (ev.get("attendees") or []) if isinstance(a, dict) and not a.get("self")]
        emails = [(a.get("email") or "").lower() for a in attendees
                  if (a.get("email") or "").lower() not in OWN_EMAILS]
        names = [a.get("displayName") or (a.get("email") or "").split("@")[0] for a in attendees
                 if (a.get("email") or "").lower() not in OWN_EMAILS]
        crm = crm_lookup(emails, names)
        con = ichor_conn()
        ich = ichor_profile(con, emails, names, [c["name"] for c in crm.get("companies", [])])
        if con is not None:
            con.close()
        last_mail = last_contact_via_gmail(emails)
        out = render(ev, now, crm, ich, last_mail)
        print(out, flush=True)
        state[key] = now.timestamp()
        fired = True
    if fired:
        save_state(state, now)
    return 0


if __name__ == "__main__":
    args = [a for a in sys.argv[1:]]
    lo = int(args[0]) if len(args) > 0 else 25
    hi = int(args[1]) if len(args) > 1 else 35
    raise SystemExit(run(lo, hi))
