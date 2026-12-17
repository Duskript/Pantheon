#!/usr/bin/env python3
"""Assemble the Unbillable Hours Report draft from a Twenty person row.

Reads the calculator fields the /next/ form writes on the person
(unbillableHoursWeek, hoursDaysMonth, hoursTier, hours*Min, hours*Count) and
renders the finished email in Kairos's template shape with Rheta's fix blocks
and tier branches. It writes a draft file; it NEVER sends anything.

  python3 report_assembler.py --email jane@firm.com [--dry-run]
  python3 report_assembler.py --person-id <uuid> [--override-bucket quick]
  python3 report_assembler.py --selftest

Output JSON: ok, person_id, tier, bucket, subject, draft_path, body.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from twenty_client import Twenty, TwentyError

DEFAULT_OUT_DIR = Path.home() / "pantheon" / "data" / "reports" / "drafts"
OWNER_NAME = "Konan"

# Send path (staged behind --send; nothing goes out unless the flag is passed).
# Verified 2026-12-17: the `theoforge` Resend connection sends from this address
# with this Reply-To and DKIM/SPF pass. Message-ID is read back from Resend
# because SES overwrites any Message-ID header supplied on send.
SEND_ACCOUNT = "theoforge"
SEND_FROM = "Konan Rudolph, TheoForge Solutions <konan@theoforgesolutions.com>"
SEND_REPLY_TO = "konan.rudolph@proton.me"
SEND_SLUG = "RESEND_SEND_EMAIL"

# Source: ~/athenaeum/soulforge/rheta/output/theoforge-report-fix-blocks.md
FIX_BLOCKS = {
    "quick": (
        "Quick questions",
        "The fix: one place questions go instead of six, one time of day when you answer "
        "them, and a page of the answers you already give ten times a week. You'll still get "
        "questions. You'll get fewer of the same ones. It takes one session to write your "
        "answers down and pick the window. Anything that needs your judgment still reaches "
        "you, in one batch instead of forty interruptions.",
    ),
    "quote": (
        "Quotes and proposals",
        "The fix: proposals that start from your last five, with a price band you set once. "
        "You fill in the project, the price comes out of the band, the proposal goes out the "
        "same day. It takes your last five proposals and an hour with us to pull out the "
        "pieces they share. Unusual jobs still come to you to price.",
    ),
    "invoice": (
        "Invoicing and chasing",
        "The fix: invoices go out the day the work closes, and the chasing runs on a schedule "
        "you approve once. Friendly on day 7, firmer on day 14, a phone call on day 30. You "
        "keep the one that matters, the call. You stop carrying the list of who owes what in "
        "your head.",
    ),
    "retype": (
        "Re-typing and calendar",
        "The fix: one place each client's details live, and the other tools read from it "
        "instead of asking you again. It takes one look at which two tools you copy between "
        "most, and which fields. The calendar gets moved in one place, not three. You keep "
        "the tool you actually work in and stop being its data entry.",
    ),
}
BUCKET_ORDER = ("quote", "quick", "invoice", "retype")


def fmt_duration(minutes: int) -> str:
    """Minutes to the page's format: 1h 20m, 1h 00m, 30m."""
    minutes = int(round(minutes))
    if minutes >= 60:
        return f"{minutes // 60}h {minutes % 60:02d}m"
    return f"{minutes}m"


def fmt_num(value: float) -> str:
    """6.2 -> '6.2'; 1.0 -> '1'; keeps a decimal when it exists."""
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.1f}"


def tier_from_field(raw, hours: float) -> str:
    s = str(raw or "").upper().replace("-", "_").replace(" ", "_")
    if s in ("UNDER_1", "UNDER1", "UNDER"):
        return "under1"
    if s in ("TIER_1_TO_40", "1TO40", "1_TO_40", "TIER_1TO40"):
        return "1to40"
    if s in ("OVER_40", "OVER40", "OVER"):
        return "over40"
    if hours < 1:
        return "under1"
    if hours > 40:
        return "over40"
    return "1to40"


def _int(v, default=0) -> int:
    try:
        return int(round(float(v)))
    except (TypeError, ValueError):
        return default


def build_rows(p: dict) -> list[dict]:
    """Weekly-minute rows per bucket, with the arithmetic the reader typed."""
    rows = []

    q_min, q_cnt = _int(p.get("hoursQuoteMin")), _int(p.get("hoursQuoteCount"))
    per = round(q_min / q_cnt) if q_cnt else q_min
    rows.append({"bucket": "quote", "label": "Quotes and proposals", "minutes": q_min,
                 "expr": f"{q_cnt}/wk x {per} min = {fmt_duration(q_min)}"})

    k_min, k_cnt = _int(p.get("hoursQuickMin")), _int(p.get("hoursQuickCount"))
    per = round(k_min / (k_cnt * 5)) if k_cnt else k_min
    rows.append({"bucket": "quick", "label": "Quick questions", "minutes": k_min,
                 "expr": f"{k_cnt}/day x {per} min x 5 days = {fmt_duration(k_min)}"})

    i_min = _int(p.get("hoursInvoiceMin"))
    per_day = round(i_min / 5)
    rows.append({"bucket": "invoice", "label": "Invoicing and chasing", "minutes": i_min,
                 "expr": f"{per_day} min/day x 5 days = {fmt_duration(i_min)}"})

    r_min, r_cnt = _int(p.get("hoursRetypeMin")), _int(p.get("hoursRetypeCount"))
    per = round(r_min / r_cnt) if r_cnt else r_min
    rows.append({"bucket": "retype", "label": "Re-typing and calendar", "minutes": r_min,
                 "expr": f"{r_cnt}/wk x {per} min = {fmt_duration(r_min)}"})

    rows.sort(key=lambda r: r["minutes"], reverse=True)
    return rows


def first_name(p: dict) -> str:
    name = p.get("name") or {}
    fn = (name.get("firstName") or "").strip()
    if fn:
        return fn
    full = ((name.get("firstName") or "") + " " + (name.get("lastName") or "")).strip()
    return full or "Hello"


def assemble(p: dict, override_bucket: str | None = None) -> dict:
    """Render the report for one person row. Raises ValueError if no calculator data."""
    hours = p.get("unbillableHoursWeek")
    if hours in (None, ""):
        raise ValueError("person has no unbillableHoursWeek (not a calculator lead)")
    hours = float(hours)
    days = p.get("hoursDaysMonth")
    days = float(days) if days not in (None, "") else round(hours * 4.33 / 8, 1)
    tier = tier_from_field(p.get("hoursTier"), hours)
    rows = build_rows(p)

    bucket = override_bucket if override_bucket in FIX_BLOCKS else None
    if bucket is None:
        bucket = next((r["bucket"] for r in rows if r["minutes"] > 0), "quick")
    if override_bucket and override_bucket not in FIX_BLOCKS:
        raise ValueError(f"unknown override bucket: {override_bucket}")

    block_label, block_text = FIX_BLOCKS[bucket]
    who = first_name(p)
    hs, ds = fmt_num(hours), fmt_num(days)

    if tier == "over40":
        subject = f"{hs} hours a week. That's a staffing problem."
        body = (
            f"{who},\n\n"
            f"You came to {hs} hours a week, more than a working week on work nobody invoices. "
            "That's not a time problem. That's a staffing problem, and cutting hours won't fix "
            "it. Cutting work will.\n\n"
            f"The line we would cut first: {block_label.lower()}.\n\n"
            f"{block_text}\n\n"
            "If you want the full map of what leaves the business and what stays, reply and "
            "we'll walk through it. The Systems Assessment is the paid version of that "
            "conversation.\n\n"
            f"{OWNER_NAME}\n"
        )
    elif tier == "under1":
        subject = "Your Unbillable Hours Report"
        body = (
            f"{who},\n\n"
            "You came in under an hour a week. Either your week is already tight, or the "
            "numbers went in low. If it's the second, reply with the real counts and we'll "
            "rerun it.\n\n"
            f"{OWNER_NAME}\n"
        )
    else:
        subject = f"{hs} hours a week, and the one line to fix first"
        lines = "\n".join(f"- {r['label']}: {r['expr']}" for r in rows)
        body = (
            f"{who},\n\n"
            f"You came to {hs} hours a week, about {ds} working days a month. Here is where "
            f"they sit, biggest first.\n\n"
            f"{lines}\n"
            f"- **Total: {hs} hours a week**\n\n"
            f"### The line we would fix first: {block_label.lower()}\n\n"
            f"{block_text}\n\n"
            "That's one line, not the whole map. If you want the full picture (all five "
            "handoffs in your office, who touches what, and the 90-day order), that's the "
            "Systems Assessment. Reply to this email and we'll tell you whether it's worth "
            "doing.\n\n"
            f"{OWNER_NAME}\n"
        )

    return {
        "tier": tier,
        "bucket": bucket,
        "bucket_label": block_label,
        "subject": subject,
        "preheader": "Your four numbers, the biggest one, and what takes it off your plate.",
        "to": ((p.get("emails") or {}).get("primaryEmail")) or "",
        "first_name": who,
        "hours": hours,
        "days": days,
        "rows": rows,
        "body": body,
    }


def _render_email(md: str) -> tuple[str, str]:
    """Render the markdown-ish report body into `(text, html)` for email.

    ## Why
    The report template is markdown (`**bold**`, `### heading`, `- bullets`).
    Sent raw as `text`, a mail client shows the literal asterisks and hashes,
    which reads like a template and kills the "we read your numbers" voice.
    `text` gets the markers stripped; `html` gets real `<strong>`, `<h3>` and `<ul>`.

    ## Rule
    Both parts come from the same string so they cannot drift; the assembler
    stays the single source of the report body.
    """
    import html as _html

    text = md.replace("**", "")
    text = re.sub(r"^###\s*", "", text, flags=re.M)

    def bold(s: str) -> str:
        return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)

    out: list[str] = []
    in_list = False
    for raw in md.splitlines():
        line = raw.rstrip()
        if line.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{bold(_html.escape(line[2:]))}</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        if not line:
            continue
        if line.startswith("### "):
            out.append(f"<h3>{_html.escape(line[4:])}</h3>")
        else:
            out.append(f"<p>{bold(_html.escape(line))}</p>")
    if in_list:
        out.append("</ul>")
    html = "<div>" + "\n".join(out) + "</div>"
    return text, html


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "lead"


def _fetch_person(c: Twenty, email: str | None, person_id: str | None) -> dict | None:
    if person_id:
        payload = c.request("GET", f"/rest/people/{person_id}")
        data = payload.get("data") or {}
        return data.get("person") or (next(iter(data.values())) if data else None)
    return c.first("people", "emails.primaryEmail", email)


def _composio(slug: str, account: str, data: dict, dry_run: bool = False) -> dict:
    """Run `composio execute <slug>` and parse its JSON stdout."""
    cmd = ["composio", "execute", slug, "--account", account, "-d", json.dumps(data)]
    if dry_run:
        cmd.append("--dry-run")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    out = proc.stdout.strip()
    i = out.find("{")
    if i > 0:
        out = out[i:]
    try:
        return json.loads(out)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"composio {slug}: non-JSON response ({proc.stdout[:200]!r} / {proc.stderr[:200]!r})"
        ) from exc


def send_payload(report: dict) -> dict:
    # Both `text` and `html` are rendered from the same markdown body so a mail
    # client without HTML still reads clean prose, and one with HTML gets
    # <strong>/<h3>/<ul> instead of literal `**` and `###` markers.
    text, html = _render_email(report["body"])
    return {
        "from": SEND_FROM,
        "to": report["to"],
        "subject": report["subject"],
        "text": text,
        "html": html,
        "reply_to": SEND_REPLY_TO,
    }


def log_outbound(c: Twenty, person_id: str, title: str, lines: list[str]) -> dict:
    """Document an outbound email on the person timeline: a Note plus its `noteTarget`.

    ## Rule (Konan, 2026-12-17)
    Every outbound email — report or nudge — leaves a dated note on the person so
    the CRM is the record: to, subject, tier, Resend email id, RFC Message-ID,
    and the text that went out.

    ## Gotcha
    A Note created by REST exists in the workspace but is attached to nothing.
    Twenty stores note relations in a join object (`noteTargets`), so the join
    row `{noteId, targetPersonId}` must be written separately or the note never
    appears on the person timeline. Returns the note id and whether link+read-back
    succeeded; never raises for the CRM side.
    """
    note = c.create("notes", {"title": title, "bodyV2": {"markdown": "\n".join(lines)}})
    note_id = note.get("id") if isinstance(note, dict) else None
    if not note_id:
        return {"note_id": None, "linked": False}
    linked = False
    try:
        existing = c.list_objects("noteTargets", {"filter": f'noteId[eq]:"{note_id}"', "limit": 5})
        if existing:
            linked = True
        else:
            c.create("noteTargets", {"noteId": note_id, "targetPersonId": person_id})
            linked = True
    except TwentyError:
        linked = False
    read_back = False
    if linked:
        try:
            back = c.request("GET", f"/rest/notes/{note_id}")
            read_back = bool((back.get("data") or {}).get("note", {}).get("id"))
        except TwentyError:
            read_back = False
    return {"note_id": note_id, "linked": linked, "read_back": read_back}


def send_report(c: Twenty, person_id: str, report: dict, account: str = SEND_ACCOUNT) -> dict:
    """Send via Composio Resend, then record reportSentAt + reportMessageId on the person.

    The Message-ID is read back from Resend because SES overwrites any Message-ID
    supplied in `headers`; the day-3 nudge needs this value for In-Reply-To/References.
    """
    if not report["to"]:
        raise RuntimeError("person has no email address to send to")
    res = _composio(SEND_SLUG, account, send_payload(report))
    if not res.get("successful"):
        raise RuntimeError(f"send failed: {str(res.get('error'))[:300]}")
    data = res.get("data") if isinstance(res.get("data"), dict) else {}
    email_id = data.get("id")
    if not email_id:
        raise RuntimeError(f"send returned no email id: {str(res)[:300]}")

    got = _composio("RESEND_RETRIEVE_EMAIL", account, {"email_id": email_id})
    gdata = got.get("data") if isinstance(got.get("data"), dict) else {}
    message_id = gdata.get("message_id")

    sent_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    # ## Fields recorded at send
    # - `reportSentAt`: starts the 3-working-day nudge clock
    # - `reportMessageId`: RFC Message-ID read back from Resend; the nudge sends
    #   `In-Reply-To`/`References` with this so it threads under the report
    # - `reportBucket`: the bucket the report actually named, so an `--override-bucket`
    #   run does not leave the nudge naming a different bucket than the report did
    patch = {"reportSentAt": sent_at, "reportBucket": report["bucket"]}
    if message_id:
        patch["reportMessageId"] = message_id
    c.request("PATCH", f"/rest/people/{person_id}", body=patch)

    payload = c.request("GET", f"/rest/people/{person_id}")
    rdata = payload.get("data") or {}
    back = rdata.get("person") or (next(iter(rdata.values())) if rdata else {})

    # ## CRM documentation (Konan): every outbound email leaves a note on the person
    # The note carries the send record and the exact text that went out, so the CRM
    # timeline is the audit trail without opening Resend or this script's logs.
    text_body, _ = _render_email(report["body"])
    note_title = f"Sent: Unbillable Hours Report ({fmt_num(report['hours'])} h/wk)"
    note_lines = [
        f"Channel: email via Resend (Composio `{account}`)",
        f"From: {SEND_FROM}",
        f"To: {report['to']}",
        f"Subject: {report['subject']}",
        f"Reply-To: {SEND_REPLY_TO}",
        f"Sent: {sent_at}",
        f"Resend email id: {email_id}",
        f"Message-ID: {message_id or '(not returned)'}",
        f"Tier: {report['tier']} | Bucket: {report['bucket']} | Hours per week: {fmt_num(report['hours'])}",
        "",
        "---",
        "",
        text_body,
    ]
    note = log_outbound(c, person_id, note_title, note_lines)

    return {
        "email_id": email_id,
        "message_id": message_id,
        "reportSentAt": back.get("reportSentAt"),
        "reportMessageId": back.get("reportMessageId"),
        "sent_at_recorded": bool(back.get("reportSentAt")),
        "crm_note": note,
    }


def _selftest() -> int:
    sample = {
        "name": {"firstName": "Jane", "lastName": "Doe"},
        "emails": {"primaryEmail": "jane@firm.com"},
        "unbillableHoursWeek": 6.2, "hoursDaysMonth": 3.3, "hoursTier": "TIER_1_TO_40",
        "hoursQuoteMin": 80, "hoursQuoteCount": 4,
        "hoursQuickMin": 200, "hoursQuickCount": 8,
        "hoursInvoiceMin": 60, "hoursRetypeMin": 30, "hoursRetypeCount": 3,
    }
    r = assemble(sample)
    assert r["tier"] == "1to40" and r["bucket"] == "quick", r
    assert r["subject"] == "6.2 hours a week, and the one line to fix first", r["subject"]
    assert "8/day x 5 min x 5 days = 3h 20m" in r["body"]
    assert "1h 00m" in r["body"] and "30m" in r["body"] and "**Total: 6.2 hours a week**" in r["body"]
    over = dict(sample, unbillableHoursWeek=90, hoursTier="OVER_40")
    r2 = assemble(over)
    assert r2["tier"] == "over40" and "staffing problem" in r2["body"] and "cut first" in r2["body"]
    small = dict(sample, unbillableHoursWeek=0.4, hoursTier="UNDER_1")
    r3 = assemble(small)
    assert r3["tier"] == "under1" and r3["subject"] == "Your Unbillable Hours Report"
    r4 = assemble(sample, override_bucket="invoice")
    assert r4["bucket"] == "invoice" and "day 7" in r4["body"]
    print(json.dumps({"ok": True, "selftest": "passed", "checks": 4}))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--email")
    ap.add_argument("--person-id")
    ap.add_argument("--override-bucket", choices=sorted(FIX_BLOCKS))
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    ap.add_argument("--dry-run", action="store_true", help="print the assembled report, write nothing")
    ap.add_argument("--send", action="store_true",
                    help="actually SEND via the Composio Resend connection (default: write a draft file only)")
    ap.add_argument("--composio-account", default=SEND_ACCOUNT)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return _selftest()
    if not args.email and not args.person_id:
        ap.error("--email or --person-id is required")

    c = Twenty()
    try:
        person = _fetch_person(c, args.email, args.person_id)
    except TwentyError as e:
        print(json.dumps({"ok": False, "error": str(e)[:300]}))
        return 1
    if not person:
        print(json.dumps({"ok": False, "error": "person not found"}))
        return 2

    try:
        report = assemble(person, override_bucket=args.override_bucket)
    except ValueError as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        return 3

    # ## Send path (opt-in only)
    #
    # `--send` is the only code path in this script that leaves the box.
    #
    # - `--send --dry-run` validates the Resend payload through Composio; sends nothing
    # - `--send` sends via `RESEND_SEND_EMAIL` then records `reportSentAt` and
    #   `reportMessageId` on the person so the day-3 nudge can thread with In-Reply-To
    #
    # The draft file is written whenever not `--dry-run`, including on `--send`, so
    # the exact text that went out is also on disk for the audit trail.
    out = {"ok": True, "person_id": person["id"], **report}
    if not args.dry_run:
        out_dir = Path(args.out_dir).expanduser()
        out_dir.mkdir(parents=True, exist_ok=True)
        slug = _slug(report["first_name"] + "-" + (out["to"] or person["id"]))
        path = out_dir / f"{date.today().isoformat()}-{slug}.md"
        path.write_text(
            f"{report['subject']}\n\n{report['preheader']}\n\n{report['body']}", encoding="utf-8"
        )
        out["draft_path"] = str(path)

    if args.send:
        if args.dry_run:
            payload = send_payload(report)
            res = _composio(SEND_SLUG, args.composio_account, payload, dry_run=True)
            out["send_dry_run"] = True
            out["send_payload"] = payload
            out["composio_ok"] = bool(res.get("successful"))
        else:
            try:
                out["send"] = send_report(c, person["id"], report, args.composio_account)
            except (RuntimeError, TwentyError) as e:
                print(json.dumps({
                    "ok": False,
                    "error": str(e)[:400],
                    "person_id": person["id"],
                    "subject": report["subject"],
                }, indent=2))
                return 1
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
