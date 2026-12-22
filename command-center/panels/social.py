"""Social — the daily social pipeline: slate → pick → draft + image → approve → post.

## Purpose
This is the section Konan opens every morning. It renders the three-topic slate
(one option marked recommended) from `pipeline.py`, the picked option's drafted
post with its generated image, and the final Approve / Request changes / New
image buttons. Approving enqueues the phone-queue publish job; nothing publishes
without an explicit approval.

## Where the state lives
`~/pantheon/shared/social-pipeline/`
  * `slate/<date>.json`    — the morning slate (3 options, one recommended)
  * `drafts/<post_id>.json` — full post body + image + status
  * `media/<file>`         — graphics, served by `GET /api/media/<name>`
Plus the pre-existing sources: hosted rooms `social-ops` / `social-posts`,
`~/pantheon/phone-queue/{pending,running,done}`, and
`~/athenaeum/Codex-God-Mercer/pipeline/social_log.db`.

## Actions
  * `pick`      {slate_id, n}      → marks the slate picked, tells Kairos over A2A to
                                     write the full post + graphic into `drafts/<post_id>.json`
  * `approve`   {post_id}          → runs the publish guard and enqueues a `social-post`
                                     phone-queue job due at `scheduled_for`
  * `changes`   {post_id, text}    → records feedback and sends it to Kairos
  * `new_image` {post_id, text?}   → asks for another graphic option
  * `ask_slate` {}                 → asks Kairos to produce today's slate now
  * `check_job` {post_id}          → reads the phone-queue state back onto the draft
  * `say`       {text}             → free-text reply into the social-ops room

## Why the slate is a file and not a chat message
The morning cron writes the slate file; the dashboard, Kairos and the notifier
all read it. A file cannot be "missed" the way a room message can, and the
dashboard can show the exact recommendation without parsing prose.
"""
from __future__ import annotations

import re
import sqlite3
import sys
import threading
from datetime import timedelta, timezone
from pathlib import Path

import pipeline
import publishers

from panels import _common as c

ID = "social"
TITLE = "Social"
SUBTITLE = "Morning slate · drafts · graphic approval"
ICON = "spark"
ORDER = 10
TTL = 20
VOLATILE = True
PRIVATE_ERRORS = True

QUEUE_DIR = c.PANTHEON / "phone-queue"
LOG_DB = c.ATHENAEUM / "Codex-God-Mercer" / "pipeline" / "social_log.db"
PHONE_BRIDGE = Path("/home/konan/projects/consignment-dashboard/phone-bridge")
SLATE_RE = re.compile(r"\[SLATE\s+([A-Za-z0-9\-]+)\]")

KAIROS_DRAFT_BRIEF = """Konan picked option {n} from slate {slate_id} in the Command Center dashboard.

post_id: {post_id}
title: {title}
surface: {surface}   (platform string: {platform})
lane: {lane} · job: {job} · promo_tier: {promo_tier} · offer: {offer}
reply_keyword: {reply_keyword}
scheduled_for: {scheduled_for}
angle: {angle}
source: {source_url}

Do this now: write ONLY the post copy in Konan's voice (Rheta's copy contract, no pipeline
vocabulary, no hashtags) for the surface above. Iris owns the graphic, in a separate task.
Read {draft_path}, then update ONLY body, title, first_comment and notes. Preserve every other
existing key (especially image_generation, selected_option, selected_generation, image, image_alt,
status and the graphics record). Leave status as "drafting": the operator must pick an Iris image
before approval. Write the merged JSON atomically to {draft_path}. Do NOT generate an image, do
NOT write {media_dir}, and do NOT publish. Reply with one line confirming the copy is saved."""

IRIS_IMAGE_BRIEF = """Konan needs social graphic options for post {post_id} ({surface}) from the Command Center dashboard.
Topic: {title}
Angle: {angle}
Hook: {hook}
Lane: {lane} · promo tier: {promo_tier} · offer: {offer}
Operator image note: {note}
Generation: {generation}

Use your installed social graphics skills. Read the social-media-skills/image-prompt router and
design/social-comp-design first for the visual direction. Do not use the older comp HTML routine.
Create exactly TWO visually distinct graphics for this topic, sized for {surface}, with legible
on-image text, brand-safe contrast and no invented claims/quotes. Do not include an offer unless
promo_tier permits it. Save the actual rendered files under {media_dir}; use unique filenames
containing {post_id} and generation {generation}. Do NOT edit the post body or publish anything.

IMAGE ENGINE ORDER — STRICT:
1. PRIMARY: Codex image generation. Follow your installed codex-image-generation skill (or run
   `python3 /home/konan/pantheon/scripts/social_image_fallback.py --prompt "<full art prompt>" --out "<png>" --aspect "<ratio>"`).
   The wrapper tries Codex first. Use Codex for BOTH options whenever it works.
2. FALLBACK ONLY: if Codex fails, is rate-limited, unavailable or returns no valid image, use the
   free Cloudflare Workers AI FLUX.1 schnell fallback by adding `--provider cloudflare` to that
   wrapper, or let its default fallback run after the Codex attempt. Never use Cloudflare first
   because it is faster or easier. Record the actual provider in each option.

Read {draft_path} if present to understand the copy. Write a SEPARATE atomically merged record to
{graphics_path} (never put this JSON inside media):
{{"post_id": "{post_id}", "generation": {generation}, "status": "ready", "created_at": "<UTC ISO>",
  "options": [
    {{"id": "a", "generation": {generation}, "image": "media/<file-a>.png",
      "alt": "concise useful alt text", "sha256": "<actual sha256sum of the saved file>",
      "size": <actual byte size>, "skill": "codex-image-generation + social-media-skills/social-comp-design",
      "provider": "codex", "verified": true, "visual_checked": true, "verified_at": "<UTC ISO>"}},
    {{"id": "b", "generation": {generation}, "image": "media/<file-b>.png",
      "alt": "...", "sha256": "...", "size": 0, "skill": "codex-image-generation + social-media-skills/social-comp-design",
      "provider": "codex", "verified": true, "visual_checked": true, "verified_at": "<UTC ISO>"}}
  ]}}
Before writing the record, actually inspect both rendered images (open/view them) and confirm the
files are real PNG/JPEG/WebP, readable at phone size, no clipped text and no broken imagery. Only
then set verified and visual_checked true. If you cannot produce valid files, write
{{"post_id": "{post_id}", "generation": {generation}, "status": "failed", "error": "<short reason>", "options": []}}
instead. Never copy an old graphic or claim a file you did not render. If Codex failed and the
fallback made the option, set "provider": "cloudflare-flux-1-schnell (fallback)" and say so in
"skill"; if both engines fail, report failure rather than silently producing a placeholder. Reply with the graphics path."""

CHANGES_BRIEF = """Konan requested copy changes to post {post_id} from the Command Center dashboard.
Feedback: {note}
Revise ONLY the post body/title/first_comment as needed. Do NOT generate or replace a graphic;
Iris options stay in the separate graphics record. Preserve image_generation, selected_option,
selected_generation, image and image_alt exactly. Update {draft_path} by merging fields and set
status "awaiting_approval" only if the operator already selected an image; otherwise leave it
"drafting". Reply with one line confirming what changed."""

SLATE_BRIEF = """Konan asked the Command Center dashboard for today's social slate now.

Produce the daily social slate: exactly 3 topic options, one marked recommended, written
to {slate_path} with this shape:
{{"slate_id": "{slate_id}", "created_at": "...", "status": "open", "recommended": <n>,
  "options": [{{"n": 1, "post_id": "tli-...", "title": "...", "hook": "...",
    "surface": "theoforge-linkedin|konan-linkedin|theoforge-facebook|konan-facebook",
    "lane": "owner_as_bottleneck|process_as_bottleneck|ai_that_works|operator_strategist_split",
    "job": "comment|dm|click|book|awareness", "promo_tier": "hard|soft|none",
    "offer": "systems_assessment|security_audit|null", "reply_keyword": "...",
    "angle": "...", "why_now": "...", "source_url": "...", "source_note": "<verbatim quote>",
    "scheduled_day": "Tue 2026-12-23 07:30 MT", "scheduled_for": "2026-12-23T14:30:00Z",
    "recommended": true|false, "why_recommended": "..."}}]}}
Use last30days signal where it gives a live thread; never invent a quote. Then notify Konan:
curl -s -X POST http://100.115.50.41:9130/api/notify -H 'Content-Type: application/json' \\
  -d '{{"title": "Today social slate is ready", "body": "3 topics, one recommended - pick one", "url": "./#social"}}'
Reply with the slate path and the recommended option in one line."""


# ── sources ────────────────────────────────────────────────────────────────
def _queue_jobs() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {"pending": [], "running": [], "done": []}
    for state in out:
        folder = QUEUE_DIR / state
        if not folder.is_dir():
            continue
        files = sorted(folder.glob("*.json"), key=c.mtime, reverse=True)[:12]
        for path in files:
            data = c.read_json(path, {}) or {}
            payload = data.get("payload") or {}
            out[state].append({
                "job_id": data.get("job_id") or path.stem,
                "kind": data.get("kind", ""),
                "platform": payload.get("platform", ""),
                "scheduled_for": payload.get("scheduled_for") or data.get("due_at"),
                "finished_at": data.get("finished_at"),
                "status": data.get("status") or state,
                "body": (payload.get("text") or "")[:280],
                "state": state,
                "file": str(path),
            })
    return out


def _post_log() -> dict:
    if not LOG_DB.exists():
        return {"posts": [], "replies": [], "ok": False}
    try:
        conn = sqlite3.connect(f"file:{LOG_DB}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        posts = [dict(r) for r in conn.execute(
            "SELECT post_id, slate_id, status, surface, promo_tier, live_url, publish_ts, "
            "engagements FROM posts ORDER BY created_at DESC LIMIT 40")]
        replies = [dict(r) for r in conn.execute(
            "SELECT reply_id, post_id, commenter, comment_text, reply_pattern, draft_text, "
            "wait_minutes, konan_action FROM replies ORDER BY reply_id DESC LIMIT 20")]
        conn.close()
        return {"posts": posts, "replies": replies, "ok": True}
    except sqlite3.Error as exc:
        return {"posts": [], "replies": [], "ok": False, "error": str(exc)}


def _promo_cap(posts: list[dict]) -> dict:
    trailing = [p for p in posts if p.get("status") in ("published", "queued")][:10]
    hard = sum(1 for p in trailing if p.get("promo_tier") == "hard")
    none = sum(1 for p in trailing if p.get("promo_tier") == "none")
    return {"window": len(trailing), "hard": hard, "none": none,
            "hard_ok": hard <= 2, "none_ok": none >= 3}


def _dispatch_async(peer: str, text: str) -> None:
    """Send the A2A brief on a daemon thread so the click returns immediately.

    The timeout is long (15 min) on purpose: a god's drafting turn includes signal
    research and image generation, and dropping the HTTP connection early can leave
    the turn half-done. The thread is fire-and-forget; the dashboard never waits.
    """
    threading.Thread(
        target=c.a2a_send, args=(peer, text), kwargs={"timeout": 900}, daemon=True
    ).start()


def _push(title: str, body: str, tag: str) -> None:
    try:
        import notify
        notify.send_push(title, body, "./#social", tag=tag)
    except Exception:
        pass


def _job_for_post(post_id: str) -> dict | None:
    """Find the newest phone-queue job for a post id (any state folder)."""
    for state in ("running", "done", "failed", "pending"):
        folder = QUEUE_DIR / state
        if not folder.is_dir():
            continue
        hits = list(folder.glob(f"*{post_id}*.json"))
        if hits:
            data = c.read_json(max(hits, key=c.mtime), {}) or {}
            return {"state": state, "job": data}
    return None


# ── blocks ────────────────────────────────────────────────────────────────
def _drafting_blocks(picked: dict, elapsed: str) -> list[dict]:
    """The 'picked, drafting now' state — without this the slate cards just vanish."""
    option = next((o for o in picked.get("options") or []
                   if int(o.get("n", 0)) == int(picked.get("picked_option") or 0)), {})
    body = "\n".join(x for x in [
        f"Picked option {picked.get('picked_option')}: {option.get('title', '')}",
        (f"HOOK · {option['hook']}" if option.get("hook") else ""),
        (f"SURFACE · {pipeline.SURFACE_LABELS.get(option.get('surface', ''), option.get('surface', ''))}" if option.get("surface") else ""),
        "",
        f"Kairos is writing copy; Iris is generating graphic options. Both land automatically.",
        f"Picked {elapsed}. The draft card appears here automatically — no need to refresh.",
    ] if x is not None)
    return [{
        "type": "cards",
        "title": "Drafting now",
        "items": [{
            "title": f"Option {picked.get('picked_option')} — drafting the post + image",
            "body": body,
            "pre": True,
            "meta": f"slate {picked.get('slate_id')}",
            "badges": [{"text": "drafting", "tone": "warn"}],
            "actions": [
                {"label": "Nudge Kairos", "kind": "action", "action": "nudge_draft",
                 "confirm": True},
            ],
        }],
    }]


def _slate_blocks(slate: dict | None, drafting: bool = False,
                  has_drafts: bool = False) -> list[dict]:
    blocks: list[dict] = []
    if not slate and (drafting or has_drafts):
        return blocks  # a picked slate is already drafting or has a draft on screen
    if not slate:
        blocks.append({"type": "note", "tone": "warn",
                       "text": "No open slate. The morning slate job writes "
                               "~/pantheon/shared/social-pipeline/slate/<date>.json — "
                               "press “Ask Kairos for a slate now” to get one immediately."})
        blocks.append({"type": "actions", "title": "Slate", "items": [
            {"label": "Ask Kairos for a slate now", "kind": "action", "action": "ask_slate",
             "tone": "primary", "confirm": True}]})
        return blocks

    rec = slate.get("recommended")
    cards = []
    for option in slate.get("options") or []:
        n = option.get("n")
        is_rec = bool(option.get("recommended")) or n == rec
        body_parts = []
        if option.get("hook"):
            body_parts.append(f"HOOK · {option['hook']}")
        if option.get("angle"):
            body_parts.append(f"ANGLE · {option['angle']}")
        if option.get("why_now"):
            body_parts.append(f"WHY NOW · {option['why_now']}")
        if option.get("source_note"):
            body_parts.append(f"SOURCE · {option['source_note']}")
        if option.get("source_url"):
            body_parts.append(f"LINK · {option['source_url']}")
        meta_bits = [
            pipeline.SURFACE_LABELS.get(option.get("surface", ""), option.get("surface", "")),
            f"lane {option.get('lane', '—')}",
            f"job {option.get('job', '—')}",
            f"promo {option.get('promo_tier', '—')}",
            option.get("scheduled_day", ""),
        ]
        badges = [{"text": option.get("surface", ""), "tone": "info"}]
        if is_rec:
            badges.insert(0, {"text": "★ recommended", "tone": "good"})
        cards.append({
            "title": f"{n}. {option.get('title', 'Topic')}",
            "body": "\n".join(body_parts),
            "meta": " · ".join(b for b in meta_bits if b),
            "badges": badges,
            "actions": [
                {"label": f"Pick option {n}" + (" (recommended)" if is_rec else ""),
                 "kind": "action", "action": "pick",
                 "payload": {"slate_id": slate.get("slate_id"), "n": n},
                 "tone": "primary" if is_rec else "", "confirm": True},
            ],
        })
    blocks.append({
        "type": "cards",
        "title": f"Today's slate · {slate.get('slate_id')} · pick one",
        "help": "Pick a topic and Kairos writes the full post + graphic; nothing publishes "
                "until you approve the finished post.",
        "items": cards,
    })
    return blocks


def _destination_name(target: dict) -> str:
    channel = str(target.get("channel") or "")
    surface = str(target.get("surface") or "")
    if "urn:li:organization" in channel:
        return "TheoForge LinkedIn company page"
    if "urn:li:person" in channel:
        return "Konan's personal LinkedIn"
    if "facebook" in channel.lower() or surface == "theoforge-facebook":
        return "TheoForge Facebook page"
    if surface == "theoforge-linkedin":
        return "TheoForge LinkedIn company page"
    return channel or pipeline.SURFACE_LABELS.get(surface, surface or "destination")


def _targets_for(draft: dict) -> list[dict]:
    """Resolve publish destinations; all TheoForge posts go to both pages."""
    surface = str(draft.get("surface") or "")
    platform = str(draft.get("platform") or pipeline.SURFACE_PLATFORMS.get(surface, ""))
    if surface.startswith("theoforge-") or platform.startswith("business"):
        base = [
            {"surface": "theoforge-facebook", "platform": "business facebook",
             "label": "TheoForge Facebook", "status": "pending"},
            {"surface": "theoforge-linkedin", "platform": "business linkedin",
             "label": "TheoForge LinkedIn", "status": "pending"},
        ]
    else:
        base = [{"surface": surface, "platform": platform,
                 "label": pipeline.SURFACE_LABELS.get(surface, surface or "destination"),
                 "status": "pending"}]
    previous = {str(t.get("surface")): t for t in draft.get("publish_results") or []
                if isinstance(t, dict) and t.get("surface")}
    for target in base:
        if target["surface"] in previous:
            target.update(previous[target["surface"]])
    # Keep already-verified destinations when a follow-up retry switches the
    # remaining destination (e.g. LinkedIn company page -> personal profile).
    seen = {t.get("surface") for t in base}
    for surface, old in previous.items():
        if surface not in seen and old.get("status") == "posted":
            base.append(old)
    return base


def _recent_posted(drafts: list[dict], days: int = 7) -> list[dict]:
    """Posted history for the last N days (posted_at, falling back to created_at)."""
    now = c.now_utc()
    cutoff = now - timedelta(days=days)
    out = []
    for draft in drafts:
        if draft.get("status") != "posted":
            continue
        stamp = c.parse_iso(draft.get("posted_at") or draft.get("created_at"))
        if stamp is None:
            continue
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        if cutoff <= stamp <= now + timedelta(days=1):
            out.append(draft)
    out.sort(key=lambda d: d.get("posted_at") or d.get("created_at") or "", reverse=True)
    return out


def _draft_blocks(drafts: list[dict], history: bool = False) -> list[dict]:
    if not drafts:
        return []
    cards, graphic_cards = [], []
    for draft in drafts:
        status = draft.get("status", "drafting")
        surface = draft.get("surface", "")
        post_id = draft["post_id"]
        generation = int(draft.get("image_generation") or 1)
        record = pipeline.graphics(post_id) or {}
        options = pipeline.valid_options(draft)
        selected = pipeline.selected_option(draft)
        ready = bool(str(draft.get("body") or "").strip() and selected)
        # Posted history may predate the Iris graphics record; keep its image
        # visible for reference while still refusing to reuse it for publishing.
        image_ref = (draft.get("image") or "") if status == "posted" else (selected or {}).get("image") or ""
        image_file = pipeline.media_path(image_ref)
        body_parts = [draft.get("body") or ("Copy is still being written by Kairos." if status not in ("posted",) else "")]
        if draft.get("first_comment"):
            body_parts.append(f"\n— first comment —\n{draft['first_comment']}")
        if status != "posted" and draft.get("notes"):
            body_parts.append(f"\nNOTE · {draft['notes']}")
        if status != "posted" and draft.get("feedback"):
            body_parts.append("\nFEEDBACK · " + " | ".join(
                (f.get("text", "") if isinstance(f, dict) else str(f)) for f in draft["feedback"]))
        if status != "posted":
            for target in draft.get("publish_results") or []:
                if not isinstance(target, dict):
                    continue
                label = target.get("label") or _destination_name(target)
                state = target.get("status", "pending")
                detail = target.get("error") or target.get("url") or ""
                body_parts.append(f"\nPUBLISH · {label}: {state}" + (f" — {detail}" if detail else ""))
        actions, badges = [], []
        if status == "posted":
            if draft.get("live_url"):
                actions.append({"label": "View live post ↗", "kind": "link", "href": draft["live_url"]})
            badges.append({"text": "posted", "tone": "good"})
        elif status in ("publishing",):
            badges.append({"text": "publishing", "tone": "info"})
        elif status == "phone_queued":
            badges.append({"text": "posting via phone", "tone": "info"})
        elif status in ("approved", "queued"):
            if ready:
                actions.append({"label": "Publish via Composio now", "kind": "action", "action": "publish_now",
                                "payload": {"post_id": post_id, "token": pipeline.draft_token(draft)},
                                "tone": "primary", "confirm": True})
            actions.append({"label": "Check phone queue", "kind": "action",
                            "action": "check_job", "payload": {"post_id": post_id}})
            badges.append({"text": status.replace("_", " "), "tone": "good"})
        else:
            if ready:
                partial = status == "partially_posted"
                badges.append({"text": "partially posted" if partial else "ready to approve",
                               "tone": "warn" if partial else "info"})
                actions.append({"label": "Retry failed destinations" if partial else "Approve & publish now",
                                "kind": "action", "action": "approve",
                                "payload": {"post_id": post_id, "token": pipeline.draft_token(draft)},
                                "tone": "primary", "confirm": True,
                                "confirmText": ("Retry only the destinations that have not posted yet?"
                                                if partial else
                                                "Publish this post to the selected destinations with the verified Iris graphic now?")})
            else:
                if record.get("status") == "failed":
                    badges.append({"text": "graphic failed — regenerate", "tone": "bad"})
                elif record.get("status") == "ready" and options and not selected:
                    badges.append({"text": "choose a graphic", "tone": "warn"})
                elif not options:
                    badges.append({"text": "Iris graphic pending", "tone": "info"})
                else:
                    badges.append({"text": "graphic selection invalid", "tone": "bad"})
            actions.append({"label": "Request copy changes", "kind": "prompt", "action": "changes",
                            "placeholder": "What should the copy change?", "payload": {"post_id": post_id}})
            actions.append({"label": "Generate new image options", "kind": "prompt", "action": "new_image",
                            "placeholder": "Describe the graphic you want (required)",
                            "payload": {"post_id": post_id}})
        if not selected:
            badges.insert(0, {"text": status.replace("_", " ") if status != "drafting" else "drafting", "tone": "info"})
        elif ready:
            badges.insert(0, {"text": "Iris verified graphic", "tone": "good"})
        if status == "posted":
            results = [r for r in draft.get("publish_results") or [] if isinstance(r, dict)]
            if results:
                destination = " + ".join(_destination_name(r) for r in results if r.get("status") == "posted")
            else:
                destination = _destination_name({"channel": draft.get("channel"), "surface": surface})
            meta = (f"{destination} · posted {c.ago(draft.get('posted_at') or draft.get('created_at'))}")
        else:
            destination = " + ".join(t.get("label") or _destination_name(t) for t in _targets_for(draft))
            meta = (f"{destination} · scheduled {draft.get('scheduled_for') or '—'} · graphic gen {generation}")
        card = {
            "title": draft.get("title") or post_id,
            "body": "\n".join(p for p in body_parts if p), "pre": True,
            "meta": meta, "badges": badges, "tone": "warn", "actions": actions,
            "image_url": f"api/media/{image_file.name}" if image_file else "",
            "image_alt": (selected or {}).get("alt") or draft.get("image_alt") or "",
        }
        if status == "posted":
            card.update({"collapsible": True, "summary": "Show full post"})
        cards.append(card)
        if status not in ("posted", "publishing", "approved", "queued", "phone_queued"):
            for option in options:
                is_selected = bool(selected and selected.get("id") == option.get("id"))
                opt_actions = []
                if not is_selected:
                    opt_actions.append({"label": f"Use graphic {option.get('id')}", "kind": "action",
                                        "action": "select_image", "tone": "primary", "confirm": False,
                                        "payload": {"post_id": post_id, "generation": generation,
                                                    "option_id": option.get("id")}})
                graphic_cards.append({
                    "title": f"Graphic {option.get('id')} · {draft.get('title') or post_id}",
                    "body": "Use this image for the post. A graphic is required before approval.",
                    "meta": f"created with {option.get('skill') or 'Iris social design'}",
                    "badges": [{"text": "selected" if is_selected else "Iris verified", "tone": "good" if is_selected else "info"}],
                    "image_url": f"api/media/{Path(option['image']).name}", "image_alt": option.get("alt") or "",
                    "actions": opt_actions,
                })
    if history:
        title = "Previous posts — last 7 days"
    elif any(d.get("status") == "partially_posted" for d in drafts):
        title = "Needs attention"
    else:
        title = "Awaiting your approval" if any(pipeline.ready_to_publish(d) for d in drafts) else "Drafts"
    block = {"type": "cards", "title": title, "items": cards}
    if history:
        block["help"] = "Last 7 days only. Tap a post to read the full copy."
    blocks = [block]
    if graphic_cards:
        blocks.append({"type": "cards", "title": "Iris graphic options — pick one before approval", "items": graphic_cards})
    return blocks


def _gates(events: list[dict]) -> list[dict]:
    """Open room gates (kept from the original room-driven flow)."""
    gates = []
    if not events:
        return gates
    slate_index, slate_id, slate_text = None, None, ""
    for idx, ev in enumerate(events):
        match = SLATE_RE.search(ev["text"])
        if match and not ev["is_user"]:
            slate_index, slate_id, slate_text = idx, match.group(1), ev["text"]
    if slate_index is not None:
        picked = any(ev["is_user"] and "pick" in ev["text"].lower()
                     for ev in events[slate_index + 1:])
        if not picked:
            gates.append({"kind": "slate", "title": f"Room slate {slate_id} — pick one",
                          "body": slate_text[:2000], "at": events[slate_index]["at"]})
    last = events[-1]
    if not last["is_user"]:
        gates.append({"kind": "reply", "title": f"{last['who']} is waiting on your call",
                      "body": last["text"][:1800], "at": last["at"], "who": last["who"]})
    return gates


def gather(ctx: dict) -> dict:
    pipeline.stale_seed()
    slate = pipeline.current_slate()
    all_drafts = pipeline.drafts(200)
    for item in list(all_drafts):
        if any(t.get("status") == "queued" for t in item.get("publish_results") or [] if isinstance(t, dict)):
            _sync_phone_targets(item)
    all_drafts = pipeline.drafts(200)
    posted_history = _recent_posted(all_drafts)
    drafts = [d for d in all_drafts if d.get("status") != "posted"]
    # Approval requires copy plus an operator-selected, hash-verified Iris image.
    # Legacy drafts stay visible, but need a fresh graphic and explicit image pick.
    awaiting = [d for d in drafts if pipeline.ready_to_publish(d)
                and d.get("status") not in ("posted", "publishing", "approved", "queued", "phone_queued")]
    pending_cards = [d for d in drafts if d.get("status") not in ("posted", "publishing", "approved", "queued", "phone_queued")
                     and d not in awaiting]
    latest = (pipeline.slates(1) or [None])[0]
    picked = latest if (latest and latest.get("status") == "picked") else None
    draft_for_picked = next((d for d in all_drafts
                             if picked and d.get("slate_id") == picked.get("slate_id")), None)
    drafting = bool(picked and not draft_for_picked)
    queue = _queue_jobs()

    needs = []
    if drafting and picked:
        needs.append({
            "id": f"drafting-{picked.get('slate_id')}-{picked.get('picked_option')}",
            "title": f"Drafting — option {picked.get('picked_option')} picked {c.ago(picked.get('picked_at'))}",
            "detail": "Kairos is writing copy; Iris is creating social graphics. Use Nudge drafting if still empty.",
            "tone": "info", "panel": "social",
        })
    elif slate:
        rec_title = next((o.get("title", "") for o in slate.get("options") or []
                          if o.get("recommended") or o.get("n") == slate.get("recommended")), "—")
        needs.append({
            "id": f"pick-{slate.get('slate_id')}",
            "title": f"Pick today's social topic ({len(slate.get('options') or [])} options)",
            "detail": f"slate {slate.get('slate_id')} · recommended: {rec_title}",
            "tone": "warn", "panel": "social",
        })
    for draft in awaiting:
        partial = draft.get("status") == "partially_posted"
        needs.append({
            "id": f"approve-{draft['post_id']}-{draft.get('image_generation') or 1}-{draft.get('selected_option') or ''}",
            "title": f"{'Retry failed destination' if partial else 'Approve post'} — {draft.get('title') or draft['post_id']}",
            "detail": "ready with Iris graphic · " + pipeline.SURFACE_LABELS.get(draft.get('surface', ''), draft.get('surface', '')),
            "tone": "warn", "panel": "social",
        })
    for draft in pending_cards:
        needs.append({
            "id": f"pending-{draft['post_id']}-{draft.get('image_generation') or 1}",
            "title": f"Draft needs attention — {draft.get('title') or draft['post_id']}",
            "detail": "review copy, choose an Iris graphic, or retry image generation",
            "tone": "warn", "panel": "social",
        })
    if not slate and not drafting:
        needs.append({"id": "no-slate", "title": "No social slate today",
                      "detail": "The morning slate has not landed — ask Kairos now",
                      "tone": "warn", "panel": "social"})

    blocks: list[dict] = []
    slate_stat = {"label": "Slate", "value": "drafting…", "sub": "option picked", "tone": "warn"} if drafting else (
        {"label": "Slate", "value": f"{len(slate.get('options') or [])} options", "sub": "pick one", "tone": "warn"}
        if slate else {"label": "Slate", "value": "none", "sub": "not generated", "tone": "bad"})
    blocks.append({"type": "stats", "items": [
        slate_stat,
        {"label": "Awaiting approval", "value": len(awaiting),
         "sub": f"{len(pending_cards)} draft(s) need a verified graphic",
         "tone": "warn" if awaiting else "good"},
        {"label": "Queued", "value": len(queue["pending"]) + len(queue["running"]),
         "sub": "phone-queue",
         "tone": "info" if (queue["pending"] or queue["running"]) else "muted"},
        {"label": "Published", "value": len(posted_history),
         "sub": "last 7 days", "tone": "good"},
    ]})

    if drafting and picked:
        blocks += _drafting_blocks(picked, c.ago(picked.get("picked_at")))
    blocks += _slate_blocks(slate, drafting=drafting, has_drafts=bool(drafts))
    blocks += _draft_blocks(drafts)
    blocks += _draft_blocks(posted_history, history=True)

    # Social is intentionally the morning slate, live drafts, Iris graphics and
    # a compact seven-day posting history. Room conversation, quick replies,
    # queue details and channel diagnostics live outside this panel.
    # Room conversation, quick replies, queue details, post log and channel
    # diagnostics live outside this panel so approvals stay at the top.
    return {"blocks": blocks, "needs": needs}


# ── actions ─────────────────────────────────────────────────────────────────
def _draft_path(post_id: str) -> str:
    return str(pipeline.DRAFT_DIR / f"{post_id}.json")


def _copy_brief(draft: dict, option: dict, note: str = "") -> str:
    surface = str(draft.get("surface") or option.get("surface") or "")
    return KAIROS_DRAFT_BRIEF.format(
        n=draft.get("option_n") or option.get("n", 1), slate_id=draft.get("slate_id", ""),
        post_id=draft["post_id"], title=draft.get("title") or option.get("title", ""), surface=surface,
        platform=pipeline.SURFACE_PLATFORMS.get(surface, surface), lane=option.get("lane", ""),
        job=option.get("job", ""), promo_tier=option.get("promo_tier", ""), offer=option.get("offer", ""),
        reply_keyword=option.get("reply_keyword", ""), scheduled_for=draft.get("scheduled_for", ""),
        angle=option.get("angle", ""), source_url=option.get("source_url", ""),
        media_dir=str(pipeline.MEDIA_DIR), draft_path=_draft_path(draft["post_id"]))


def _graphics_brief(draft: dict, option: dict, generation: int, note: str = "") -> str:
    surface = str(draft.get("surface") or option.get("surface") or "")
    return IRIS_IMAGE_BRIEF.format(
        post_id=draft["post_id"], surface=surface, title=draft.get("title") or option.get("title", ""),
        angle=option.get("angle", ""), hook=option.get("hook", ""), lane=option.get("lane", ""),
        promo_tier=option.get("promo_tier", ""), offer=option.get("offer", ""),
        note=note or "two strong options for this topic", generation=generation,
        media_dir=str(pipeline.MEDIA_DIR), draft_path=_draft_path(draft["post_id"]),
        graphics_path=str(pipeline.graphics_path(draft["post_id"])))


def _pick(payload: dict) -> dict:
    slate_id = str(payload.get("slate_id") or "")
    try:
        n = int(payload.get("n"))
    except (TypeError, ValueError):
        return {"ok": False, "message": "missing pick number"}
    try:
        result = pipeline.pick(slate_id, n)
    except ValueError as exc:
        return {"ok": False, "message": str(exc)}
    option = result["option"]
    surface = option.get("surface", "")
    post_id = option.get("post_id")
    # Skeleton holds the generation counter. Copy (Kairos) and graphics (Iris)
    # are written separately so their async turns cannot overwrite each other.
    draft = pipeline.save_draft({
        "post_id": post_id, "slate_id": slate_id, "option_n": n, "surface": surface,
        "platform": pipeline.SURFACE_PLATFORMS.get(surface, surface),
        "title": option.get("title", ""), "body": "", "first_comment": "", "image": "",
        "image_alt": "", "scheduled_for": option.get("scheduled_for", ""), "status": "drafting",
        "image_status": "pending", "image_generation": 1, "selected_option": "",
        "selected_generation": 0, "notes": "", "feedback": [],
    })
    pipeline.save_graphics({"post_id": post_id, "generation": 1, "status": "pending", "options": []})
    _dispatch_async("kairos", _copy_brief(draft, option))
    _dispatch_async("iris", _graphics_brief(draft, option, 1))
    _push("Topic picked — writing copy + graphics", f"Option {n}: {option.get('title', '')}", "social-draft")
    return {"ok": True,
            "message": f"Picked option {n} ({post_id}). Kairos is writing copy; Iris is making graphic options.",
            "post_id": post_id}


def _mark_posted(draft: dict, results: list[dict]) -> dict:
    """Record verified publish receipts for every destination, then notify."""
    posted = [r for r in results if r.get("status") == "posted"]
    primary = next((r for r in posted if r.get("url")), posted[0])
    receipt = {"provider": "composio", "destinations": [{
        "surface": r.get("surface"), "platform": r.get("platform"), "post_id": r.get("post_id") or "",
        "url": r.get("url") or "", "channel": r.get("channel") or "",
        "posted_at": r.get("posted_at") or pipeline.now_iso(),
    } for r in posted]}
    pipeline.update_draft(draft["post_id"], status="posted", posted_at=pipeline.now_iso(),
                          approved_at=draft.get("approved_at") or pipeline.now_iso(),
                          live_url=primary.get("url") or "",
                          channel=" + ".join(_destination_name(r) for r in posted),
                          platform_post_id=primary.get("post_id") or "", publish_receipt=receipt,
                          publish_results=results, publish_error="")
    names = ", ".join(_destination_name(r) for r in posted)
    _push("Posted", f"{draft.get('title', draft['post_id'])[:70]} — live on {names}", "social-posted")
    return {"ok": True, "message": f"Posted to {names}.", "urls": [r.get("url") for r in posted],
            "results": [{"destination": _destination_name(r), "url": r.get("url"),
                         "post_id": r.get("post_id")} for r in posted]}


def _queue_phone_target(post_id: str, draft: dict, target: dict) -> tuple[str, str]:
    """Queue one destination on the verified Android phone lane."""
    if str(PHONE_BRIDGE) not in sys.path:
        sys.path.insert(0, str(PHONE_BRIDGE))
    from phone_job_queue import enqueue_job
    image = pipeline.media_path(draft.get("image") or "")
    if image is None:
        return "", "selected graphic missing"
    job_id = f"cc-{post_id}-{target.get('surface')}-phone"
    existing = _job_for_post(job_id)
    if existing and existing.get("state") in ("pending", "running"):
        return job_id, ""
    job = enqueue_job(
        kind="social-post",
        payload={"platform": target.get("platform") or "business linkedin",
                 "text": str(draft.get("body") or ""),
                 "first_comment": draft.get("first_comment") or "",
                 "media_paths": [str(image)], "scheduled_for": pipeline.now_iso(),
                 "approved_by": "command-center-dashboard", "post_id": post_id, "dry_run": False},
        due_at=pipeline.now_iso(), source="command-center",
        reason="TheoForge LinkedIn Page via phone lane", queue_item_id=job_id)
    return job.get("job_id") or job_id, ""


def _sync_phone_targets(draft: dict) -> bool:
    """Refresh queued phone destinations from the drainer's verified job result."""
    results = [dict(t) for t in draft.get("publish_results") or [] if isinstance(t, dict)]
    changed = False
    for target in results:
        if target.get("status") != "queued" or not target.get("job_id"):
            continue
        found = _job_for_post(str(target["job_id"]))
        if not found:
            continue
        state, job = found["state"], found["job"]
        result = job.get("result") or {}
        if state == "done" and job.get("ok") and result.get("ok"):
            target.update(status="posted", url=result.get("url") or result.get("post_url") or "",
                          post_id=result.get("post_id") or "", channel="phone verified business linkedin",
                          posted_at=job.get("finished_at") or pipeline.now_iso(),
                          verified_live=True, error="")
            changed = True
        elif state == "failed" or (state == "done" and not job.get("ok")):
            target.update(status="failed",
                          error=str(result.get("message") or job.get("error") or result.get("status")
                                    or "phone job failed")[:300])
            changed = True
    if not changed:
        return False
    posted = [t for t in results if t.get("status") == "posted"]
    queued = [t for t in results if t.get("status") == "queued"]
    failed = [t for t in results if t.get("status") not in ("posted", "queued")]
    if results and not queued and not failed:
        _mark_posted(draft, results)
        return True
    errors = "; ".join(f"{t.get('label') or _destination_name(t)}: {t.get('error') or 'failed'}" for t in failed)
    if posted and not queued:
        pipeline.update_draft(draft["post_id"], status="partially_posted", publish_results=results,
                              live_url=posted[0].get("url") or "",
                              channel=" + ".join(_destination_name(t) for t in posted),
                              publish_error=errors)
    elif queued:
        pipeline.update_draft(draft["post_id"], status="phone_queued", publish_results=results,
                              publish_error=errors)
    elif failed:
        pipeline.update_draft(draft["post_id"], status="awaiting_approval", publish_results=results,
                              publish_error=errors)
    return True


def _publish_via_composio(payload: dict) -> dict:
    """Publish a draft only after explicit approval of verified image generation.

    TheoForge posts target both the Facebook page and LinkedIn company page.
    Each destination is attempted independently and its receipt saved at once;
    retrying after a partial failure skips destinations already marked posted.
    """
    post_id = str(payload.get("post_id") or "")
    token = str(payload.get("token") or "")
    if not token:
        return {"ok": False, "message": "Refresh the draft before approving — review token missing."}
    before = pipeline.find_draft(post_id) or {}
    prior = str(before.get("status") or "awaiting_approval")
    problem, draft = pipeline.claim_publish(post_id, token)
    if problem:
        return {"ok": False, "message": problem}
    body = str(draft.get("body") or "").strip()
    targets = _targets_for(draft)
    image = pipeline.media_path(draft.get("image") or "")
    if not body or image is None or not all(t.get("platform") for t in targets):
        restore = prior if prior in ("approved", "queued", "partially_posted") else "awaiting_approval"
        pipeline.update_draft(post_id, status=restore)
        return {"ok": False, "message": "Copy, destination or selected Iris asset is missing — nothing published."}
    if str(PHONE_BRIDGE) not in sys.path:
        sys.path.insert(0, str(PHONE_BRIDGE))
    try:
        from phone_post_guard import validate_post_payload
        guard = validate_post_payload(body, targets[0].get("platform"))
    except ImportError:
        guard = {"ok": True}
    except Exception:
        guard = {"ok": False, "message": "publish guard failed"}
    if not guard.get("ok"):
        restore = prior if prior in ("approved", "queued", "partially_posted") else "awaiting_approval"
        pipeline.update_draft(post_id, status=restore)
        reasons = "; ".join(guard.get("reasons") or [guard.get("message", "rejected")])
        return {"ok": False, "message": f"Publish guard refused: {reasons}"}

    for target in targets:
        if target.get("status") == "posted":
            continue
        platform = target.get("platform") or ""
        # Composio's managed LinkedIn OAuth lacks organization scopes, so the
        # TheoForge company page is published through the phone's verified
        # LinkedIn Page composer. Facebook and personal posts stay API-first.
        if target.get("surface") == "theoforge-linkedin":
            try:
                job_id, queue_problem = _queue_phone_target(post_id, draft, target)
            except Exception as exc:
                job_id, queue_problem = "", f"phone queue unavailable ({type(exc).__name__})"
            if job_id:
                target.update(status="queued", job_id=job_id, error="", channel="business linkedin")
                pipeline.update_draft(post_id, publish_results=targets)
                continue
            result = {"ok": False, "error": queue_problem or "phone queue did not accept the job"}
        else:
            try:
                result = publishers.publish(platform, body, image)
            except Exception as exc:
                result = {"ok": False, "error": f"publish uncertain ({type(exc).__name__})"}
        if result.get("ok") and result.get("post_id") and result.get("url"):
            target.update(status="posted", post_id=result.get("post_id"), url=result.get("url"),
                          channel=result.get("channel") or "", posted_at=pipeline.now_iso(), error="")
        else:
            target.update(status="failed",
                          error=result.get("error") or "provider returned no verifiable post ID/URL",
                          uncertain=bool(result.get("uncertain")), attempted_at=pipeline.now_iso())
        pipeline.update_draft(post_id, publish_results=targets)

    posted = [t for t in targets if t.get("status") == "posted"]
    queued = [t for t in targets if t.get("status") == "queued"]
    failed = [t for t in targets if t.get("status") not in ("posted", "queued")]
    if not queued and not failed and posted:
        return _mark_posted(draft, targets)
    errors = "; ".join(f"{t.get('label') or _destination_name(t)}: {t.get('error') or 'failed'}" for t in failed)
    if queued and not failed:
        pipeline.update_draft(post_id, status="phone_queued", publish_results=targets,
                              live_url=posted[0].get("url") if posted else "",
                              channel=" + ".join(_destination_name(t) for t in posted),
                              publish_error="")
        names = ", ".join(_destination_name(t) for t in posted)
        return {"ok": True,
                "message": (f"Posted to {names}. " if names else "")
                           + "TheoForge LinkedIn Page is queued on the phone lane and will publish shortly."}
    if posted or queued:
        pipeline.update_draft(post_id, status="partially_posted", publish_results=targets,
                              live_url=posted[0].get("url") if posted else "",
                              channel=" + ".join(_destination_name(t) for t in posted),
                              publish_error=errors)
        names = ", ".join(_destination_name(t) for t in posted + queued)
        return {"ok": False, "message": f"Partially posted to {names}. Remaining: {errors}"}
    restore = prior if prior in ("approved", "queued", "partially_posted") else "awaiting_approval"
    pipeline.update_draft(post_id, status=restore, publish_results=targets, publish_error=errors)
    return {"ok": False, "message": f"Nothing was posted. {errors}"}


def _publish_phone(payload: dict) -> dict:
    """Fallback queue: only ready drafts carrying the same explicit approval token."""
    post_id = str(payload.get("post_id") or "")
    token = str(payload.get("token") or "")
    if not token:
        return {"ok": False, "message": "Refresh the draft before queuing — review token missing."}
    before = pipeline.find_draft(post_id) or {}
    prior = str(before.get("status") or "awaiting_approval")
    problem, draft = pipeline.claim_publish(post_id, token)
    if problem:
        return {"ok": False, "message": problem}
    body = str(draft.get("body") or "").strip()
    platform = draft.get("platform") or pipeline.SURFACE_PLATFORMS.get(draft.get("surface", ""), "")
    image = pipeline.media_path(draft.get("image") or "")
    if not body or not platform or image is None:
        pipeline.update_draft(post_id, status=prior if prior in ("approved", "queued") else "awaiting_approval")
        return {"ok": False, "message": "Draft needs copy, surface and a verified Iris graphic"}
    if str(PHONE_BRIDGE) not in sys.path:
        sys.path.insert(0, str(PHONE_BRIDGE))
    try:
        from phone_job_queue import enqueue_job
        job = enqueue_job(
            kind="social-post",
            payload={"platform": platform, "text": body,
                     "first_comment": draft.get("first_comment") or "",
                     "media_paths": [str(image)], "scheduled_for": pipeline.now_iso(),
                     "approved_by": "command-center-dashboard", "post_id": post_id, "dry_run": False},
            due_at=pipeline.now_iso(), source="command-center", reason="operator approved on dashboard",
            queue_item_id=f"cc-{post_id}-phone")
    except Exception as exc:
        pipeline.update_draft(post_id, status=prior if prior in ("approved", "queued") else "awaiting_approval")
        return {"ok": False, "message": f"phone queue unavailable: {exc}"}
    pipeline.update_draft(post_id, status="queued", approved_at=draft.get("approved_at") or pipeline.now_iso(),
                          job_id=job.get("job_id"), channel="phone lane")
    return {"ok": True, "message": f"Queued on the phone lane (job {job.get('job_id')}) — publishes in ~1-2 min.",
            "job_id": job.get("job_id")}


def _approve(payload: dict) -> dict:
    """Approve publishes immediately through Composio after the verified-image gate."""
    return _publish_via_composio(payload)


def _resolve_draft(payload: dict) -> dict | None:
    """Find the draft a prompt action refers to.

    The prompt action carries `post_id` in its payload; a cached older PWA build may send
    only `{text}`, so fall back to the single draft awaiting approval when there is exactly one.
    """
    post_id = str(payload.get("post_id") or "")
    if post_id:
        return pipeline.find_draft(post_id)
    awaiting = [d for d in pipeline.drafts(10)
                if d.get("status") not in ("posted", "publishing", "approved", "queued", "phone_queued")]
    return awaiting[0] if len(awaiting) == 1 else None


def _changes(payload: dict) -> dict:
    note = str(payload.get("text") or "").strip()
    if not note:
        return {"ok": False, "message": "feedback text required"}
    draft = _resolve_draft(payload)
    if not draft:
        return {"ok": False, "message": "draft not found — refresh and select a draft"}
    post_id = draft["post_id"]
    feedback = list(draft.get("feedback") or [])
    feedback.append({"at": pipeline.now_iso(), "text": note})
    pipeline.update_draft(post_id, status="changes_requested", feedback=feedback)
    picks = pipeline.slates(20)
    picked = next((sl for sl in picks if sl.get("slate_id") == draft.get("slate_id")), {})
    option = next((o for o in picked.get("options") or [] if int(o.get("n", 0)) == int(draft.get("option_n") or 0)), {})
    _dispatch_async("kairos", _copy_brief(draft, option, note=note))
    return {"ok": True, "message": "Feedback sent to Kairos for copy only. Iris graphic stays as selected."}


def _new_image(payload: dict) -> dict:
    note = str(payload.get("text") or "").strip()
    draft = _resolve_draft(payload)
    if not draft:
        return {"ok": False, "message": "draft not found — refresh and select a draft"}
    post_id = draft["post_id"]
    generation = int(draft.get("image_generation") or 1) + 1
    pending = list(draft.get("feedback") or [])
    pending.append({"at": pipeline.now_iso(), "text": f"new image request: {note or 'another option'}"})
    pipeline.save_graphics({"post_id": post_id, "generation": generation, "status": "pending", "options": []})
    pipeline.update_draft(post_id, feedback=pending, image_generation=generation, image_status="pending",
                          selected_option="", selected_generation=0, image="", image_alt="", status="drafting")
    picks = pipeline.slates(20)
    picked = next((sl for sl in picks if sl.get("slate_id") == draft.get("slate_id")), {})
    option = next((o for o in picked.get("options") or [] if int(o.get("n", 0)) == int(draft.get("option_n") or 0)), {})
    _dispatch_async("iris", _graphics_brief(draft, option, generation, note=note or "fresh graphic options"))
    _push("New image requested — Iris", f"{draft.get('title', post_id)[:80]}", "social-image")
    return {"ok": True, "message": f"Asked Iris for a fresh generation ({generation}) of graphic options for {post_id}."}


def _select_image(payload: dict) -> dict:
    """Explicit image pick: validate the archived asset and its evidence, no auto-pick."""
    post_id = str(payload.get("post_id") or "")
    draft = pipeline.find_draft(post_id)
    if not draft:
        return {"ok": False, "message": "draft not found — refresh"}
    try:
        generation = int(payload.get("generation"))
    except (TypeError, ValueError):
        return {"ok": False, "message": "graphic generation missing"}
    if generation != int(draft.get("image_generation") or 1):
        return {"ok": False, "message": "Those graphic options are stale — refresh the draft."}
    record = pipeline.graphics(post_id) or {}
    option = next((o for o in record.get("options") or [] if o.get("id") == payload.get("option_id")), None)
    problem = pipeline.option_problem(draft, option, generation)
    if problem:
        return {"ok": False, "message": f"Graphic refused: {problem}"}
    pipeline.update_draft(post_id, image=option["image"], image_alt=option["alt"],
                          selected_option=option["id"], selected_generation=generation,
                          image_status="ready", status="awaiting_approval")
    return {"ok": True, "message": f"Graphic {option['id']} selected. Review the post, then approve explicitly."}


def _nudge_draft(payload: dict) -> dict:
    picked = next((s for s in pipeline.slates() if s.get("status") == "picked"), None)
    if not picked:
        return {"ok": False, "message": "no picked slate to nudge"}
    option = next((o for o in picked.get("options") or []
                   if int(o.get("n", 0)) == int(picked.get("picked_option") or 0)), None)
    if not option:
        return {"ok": False, "message": "picked option missing from the slate"}
    draft = pipeline.find_draft(option.get("post_id")) or pipeline.save_draft({
        "post_id": option.get("post_id"), "slate_id": picked.get("slate_id"),
        "option_n": picked.get("picked_option"), "surface": option.get("surface", ""),
        "platform": pipeline.SURFACE_PLATFORMS.get(option.get("surface", ""), ""),
        "title": option.get("title", ""), "body": "", "image": "", "image_alt": "",
        "scheduled_for": option.get("scheduled_for", ""), "status": "drafting",
        "image_generation": 1, "selected_option": "", "selected_generation": 0,
    })
    generation = int(draft.get("image_generation") or 1)
    sent = []
    if not str(draft.get("body") or "").strip():
        _dispatch_async("kairos", _copy_brief(draft, option))
        sent.append("copy")
    if not pipeline.valid_options(draft):
        _dispatch_async("iris", _graphics_brief(draft, option, generation))
        sent.append("Iris graphics")
    if not sent:
        return {"ok": True, "message": "Copy and verified graphic options are already present."}
    return {"ok": True, "message": f"Nudged {', '.join(sent)} for {draft['post_id']}."}


def _ask_slate(payload: dict) -> dict:
    from datetime import datetime
    slate_id = datetime.now().strftime("%Y-%m-%d")
    path = pipeline.SLATE_DIR / f"{slate_id}.json"
    pipeline.ensure_dirs()
    _dispatch_async("kairos", SLATE_BRIEF.format(slate_path=str(path), slate_id=slate_id))
    return {"ok": True, "message": f"Asked Kairos for today's slate ({slate_id}). It will appear here when written."}


def _say(payload: dict) -> dict:
    text = str(payload.get("text") or "").strip()
    if not text:
        return {"ok": False, "message": "empty message"}
    prompt = f"Konan sent this from the Command Center dashboard (reply surface: social-ops): {text}"
    res = c.a2a_send("kairos", prompt)
    if res["ok"]:
        return {"ok": True, "message": f"Sent to Kairos: “{text[:120]}”"}
    return res


def _check_job(payload: dict) -> dict:
    post_id = str(payload.get("post_id") or "")
    draft = pipeline.find_draft(post_id)
    if not draft:
        return {"ok": False, "message": f"draft {post_id} not found"}
    found = _job_for_post(draft.get("job_id") or post_id)
    if not found:
        return {"ok": False, "message": "no phone-queue job found for this post yet"}
    job, state = found["job"], found["state"]
    if state == "done" and job.get("ok"):
        pipeline.update_draft(post_id, status="posted", posted_at=pipeline.now_iso())
        return {"ok": True, "message": f"Job {job.get('job_id')} finished: posted."}
    if state == "failed":
        return {"ok": False, "message": f"Job {job.get('job_id')} failed: {job.get('error') or job.get('status')}"}
    return {"ok": True, "message": f"Job {job.get('job_id')} is {state} ({job.get('status')})."}


ACTIONS = {
    "pick": _pick,
    "publish_now": _publish_via_composio,
    "publish_phone": _publish_phone,
    "nudge_draft": _nudge_draft,
    "approve": _approve,
    "changes": _changes,
    "new_image": _new_image,
    "select_image": _select_image,
    "ask_slate": _ask_slate,
    "say": _say,
    "token": _say,
    "check_job": _check_job,
}
