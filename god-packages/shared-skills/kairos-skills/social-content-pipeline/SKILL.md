---
name: social-content-pipeline
description: "Use when running gated Kairos/Rheta social content."
version: 3.0.0
---

# Social Content Pipeline

Use this for Pantheon social-content runs where Kairos researches current signal, the operator chooses a topic/angle, Rheta drafts in the correct human voice, and publication stays approval-gated.

Canonical runtime sources:
- Conductor workflow: `/home/konan/pantheon/conductor/workflows/social-content-pipeline.yaml`
- Hub cockpit: `/home/konan/pantheon/webui/content-dashboard.html`
- Phone queue: `/home/konan/pantheon/phone-queue/pending/`
- Queue drainer: `/home/konan/pantheon/scripts/process-phone-job-queue.py`
- User timer: `pantheon-phone-queue-drainer.timer`

## When to Use

- Konan asks for the social content pipeline, content cockpit, topic/link intake, or Kairos/Rheta content generation.
- Konan asks for the topic slate, a free-tool highlight post, reply/comment approvals, or the weekly social cadence.
- A post needs current-market signal before drafting.
- The UI needs a card/detail surface for generated content requiring approval, rewrite, or “use Kairos pick.”
- A personal post may touch Konan’s interests, family/life reality, or private details.

## V2 Workflow Contract

1. **Topic/link intake** — accept an optional link, GitHub repo, free tool, workflow idea, or topic. If blank, Kairos chooses from current signal.
2. **Post type + surface preset** — capture `post_type` and target surfaces such as personal Facebook/LinkedIn or business Facebook/LinkedIn.
3. **Kairos last30days research** — research 1-2 relevant topics from the last 30 days and return a compact signal brief: what people are saying now, why timely, under-discussed angle, likely surface.
4. **Five angle choices** — generate exactly 5 selectable options: 4 strong angles plus 1 clearly marked Kairos pick with why-now rationale.
5. **Operator angle gate** — Konan chooses an angle, requests adjustments, or provides an override. If this gate is auto-approved in the Hub, use the Kairos pick.
6. **Rheta draft** — Rheta writes the selected draft in the correct voice, humanizes it, removes AI tells, and adds platform-specific notes.
7. **Approval/rewrite loop** — show the draft in the approval lane; allow Approve, Request rewrite, Use Kairos pick, and feedback text. Rewrite feedback loops back to Rheta.
8. **Phone queue publish step** — only after approval, pass the approved draft forward as `context.draft_choice`. The `publish-approved-post` step is `type: phone_social_queue`; it writes canonical Android-phone jobs for validated personal Facebook/profile LinkedIn plus business Facebook Page/LinkedIn Company Page surfaces into `/home/konan/pantheon/phone-queue/pending/`. The workflow itself never touches ADB/apps. Business surfaces target `TheoForge Solutions` and carry route/identity metadata so the phone drainer verifies the native Page context before final Post.
9. **Result delivery** — return the phone queue result, scheduled time, queue paths, and any guarded surfaces.

## Consolidated channel workflow (current operation — supersedes the Discord/giveaway flow)

All social pipelines now run in ONE channel: **Kairos topic slate → Konan picks → Kairos brief → Rheta drafts → Kairos QA → Iris 3 comps in parallel → Konan picks graphic → final approval → queued for the scheduled day → Kairos publishes → Mercer owns replies/inbound.** Kairos holds the queue and the calendar; Mercer owns everything after go-live. Full spec: `references/consolidated-social-workflow.md`.

### Reading the room (the group chat) — where the state actually is

The design and gate history lives in Hermes **hosted rooms**, not Discord and not the filesystem:

| What | Where |
|---|---|
| Room list + members | `~/.hermes/state.db` → `hosted_rooms` (`room_id`, `name`, `members_json`, `updated_at`) |
| Transcript | `hosted_room_events` (`room_id`, `seq`, `kind`, `actor_json`, `payload_json`, `created_at`) |

- The live approval surface is the room named **`social-ops`**; the design thread is
  **`social-posts`**. Look the id up by name, never hardcode it.
- Keep only `kind IN ('message.member','message.user')` — `turn.*` rows are gateway noise with
  empty payloads and they outnumber the real messages.
- `created_at` is epoch seconds (float), not ISO; the body is `payload_json.text`; the speaker is
  `actor_json.display_name` (`message.user` = Konan).
- A room whose last `message.member` has no later `message.user` is the open gate — that is the
  waiting-on-Konan signal. "No row in `social_log.db`" only means no post has been picked yet.
- Open the DB read-only (`file:...?mode=ro`, `uri=True`) so a dashboard or cron reader cannot lock
  the gateway out of its own state, and never `grep -r` `~/.hermes` for social state (it blows the
  terminal timeout).
- Approvals typed outside the room (Command Center dashboard) reach Kairos over A2A prefixed as
  Konan's message; the room stays the record of what was said.

Standing rules (apply to every post in this flow):

- **Topic lanes** follow the TheoForge site spine *"Find the constraint. Price it. Remove it."* — owner-as-bottleneck, process-as-bottleneck, AI that actually works (anti-hype, self-hosted), operator/strategist split. Each slate item carries the live thread (raw text + link), surface, lane, `JOB`, `promo_tier`; one suggested pick with reasoning.
- **Rheta gets angle, not hook** — and the RAW thread pasted verbatim with its link (never a paraphrase); she owns the hook and returns two options. She marks `GRAPHIC LINE: <exact sentence>` in the draft; Iris quotes that line verbatim as the headline and picks the template herself.
- **Graphics (Iris)** — 3 comps, same verbatim `GRAPHIC LINE` headline, three different *concepts* (an object, a colour field, a data-viz) — one editorial layout re-typeset three ways is one comp, and the operator calls it boring; `graphic_template` recorded pre-publish (`type_led_dark|photo_overlay|diagram|light_card|screenshot_card`); alt text is Rheta's with Iris supplying the informative-vs-decorative call; keyword never appears in pixels; tier governs graphic elements (`none` = no lockup/mark/URL). Free-tool slot: capture verdict is binary (`screenshot_card|type-led`) and lands the same day as the pick. **In the 3-comp pick flow, a comp with real words is built as HTML → headless Chrome** — recipe in `references/graphic-comp-rendering.md`. **A dashboard `new_image` request is the other route: image-prompt → the maker that fits (a text-capable model for a typographic card), not an HTML comp — see 'New image request' below.**
- **Promotion cap** — per account, trailing 10 posts (published AND queued): ≤2 `hard` promos, ≥3 `none`, no two hard promos in 48h, same offer ≤2 surfaces/week. Tier (`hard|soft|none`) is copied from the brief into the record and never re-judged downstream; tier also governs the graphic (`none` = no lockup/mark/URL/product diagram). `soft` means value leads and our stuff appears near the end as method: **no offer name and no price**, even when the slate's `angle` phrasing says to name the offer — the angle is direction, not approved copy.
- **One CTA job, one link rule per post.** LinkedIn never uses `JOB: DM` (no reliable DM API — bounce at brief); LinkedIn hard links go in the first comment; Facebook native.
- **Keyword registry** — Kairos reserves one unique 2-3 word `reply_keyword` per post at brief time; the phrase appears exactly once, in the CTA, and never in body prose; `none` for awareness/tool slots. When the keyword is lifted from the source's own wording (a van anecdote yielding VAN QUOTE) the body will use the individual words separately — hold only the pair to the CTA line, and note in `notes` that inbound matching keys on the phrase so nobody "tidies" the word usage.
- **Weekly free-tool slot** (replaces the n8n giveaway) — a trending GitHub repo, tier `none`, job `click`, credited in the first two lines ("found this, not mine"), no keyword, no tracked link of ours, no lockup, stance required, never a competitor-adjacent vendor.
- **Buying signal → book an appointment, never a price in public.** DM ends on a per-post booking link `?src=<post_id>` so the booking attributes itself; the `src` must round-trip to the confirmation record on a real test booking; the booking page (Iris stand-up, Cal.com CE self-host) must be live and two-way calendar-synced (Konan's OAuth) before the pattern runs; `booked` fills from the confirmation, `held` / `no_show` from the call outcome; leads handled by hand during the outage log `attribution: manual`.
- **The buying-signal go-live gate lives in a file, not in a message** — `~/pantheon/shared/active/2026-12-17-theoforge-booking-page-handoff.md` (canonical copy under `~/athenaeum/Codex-Iris/handoffs/`). Seven checkboxes, each tick carries its evidence beside it; the pattern flips only when every box has evidence, and Iris is the only one who ticks.
- **`GRAPHIC LINE` edits:** any change to the designated sentence re-triggers text approval through Kairos (`RE-APPROVAL`) and a re-render — a typo inside the graphic line counts as a rewrite; typos elsewhere in the body are files-only. The graphic never quotes a sentence the post no longer says.
- **Reply approvals are a separate message type from post approval** (same message type = wrong thing sent eventually). Pilot: Konan approves every reply for the first two weeks; clock starts at his Go; one message per batch; `buying_signal` gets a fused alert+card with the ask on line one.
- **Approval grammar:** ✅/Go queues for the scheduled day (≥48h out, never same-day); publish date is set at pick time; ❌/Redo; edits = tweak.
- **Publish ping:** Mercer gets `live_url` + `post_id` the minute the post verifies live, not at end of day. Kairos fills `engagements` at the 48h read-back (saves = `n/a` where the surface doesn't expose them).
- **Inbound wake is event-driven, not polling-for-tokens:** FB Page webhook (comments + Messenger) + LinkedIn 10-min comment poll (script diff, no LLM) → one queue → one event = one short session, dedupe on comment ID, bursts batched.

## Discussion-thread protocol (operator decision surface)

When the work happens in a multi-agent thread (Kairos + Rheta + Iris + Mercer + Konan), the thread sprawls fast and the operator drowns. He has said the shape he wants: **three options for the post → he picks the topic → he picks the image → he reads the post before it goes live**, and everything between those gates is delegated silently.

- **One decision per message.** A reply in the thread carries exactly what Konan must act on at that gate — the 3 topic options (with lane, why-now, surface fit, tier, one marked pick), or the 3 comps, or the final post pair. Never a status dump of what four agents are doing.
- **A comp is delivered as a picture, not a path.** A filesystem path is not an image — the gate arrives empty and the round is wasted. **The room renders markdown**, so the delivery is an inline embed in the reply, one per comp with a one-line label under it — and the `src` must be a URL his client can reach over the public internet. **A tailnet-hosted embed did not render for him** (`*.ts.net:8791`, `100.x`), so host the gate set on the site's public HTTPS path (a random-named folder inside the still-noindex `/next/`, verified `200 image/png`, pulled the moment he picks). **Alt text names the picture** — a client that cannot paint images shows only the alt sentence, and the pick has to be possible from that sentence alone. Send the three embeds plus one wide contact sheet (three comps side by side) so a client that throttles image loads only fetches one. A bare URL is not a picture either. Discord (#kairos-social) is a backup channel, not the gate — posting there does not guarantee he saw it. Recipe: `references/graphic-comp-rendering.md`.
- **Delegate off-thread, report only outcomes.** Brief Rheta / Iris / Mercer outside the room; the thread gets the finished artifact, not the coordination. Do not @-mention a teammate unless the operator has to wait on them.
- **Keep the gate order.** If the thread has drifted into plumbing (CTA hrefs, webhook routing, booking-page gates) mid-flow, say so and restate the three gates rather than letting the room negotiate them: the operator selects the topic, then the image, then reviews the post. Anything that needs his call but isn't one of those gates gets one line at the end of the gate message, not its own round.
- **QA owns the tier call.** If a draft's content contradicts the tier it was tagged with — a post about our own counter, page or report is at least `soft`, never `none` — settle it at the Kairos QA gate before queue, and say the change in one line with the comps. A mis-tagged `none` is not cosmetic: it strips the lockup and URL from the graphic by rule.
- **Surface scope is set once, by Konan, and overrides the default mixed surface plan** (e.g. "business pages only, no personal right now"). Restate it in the gate message so the pick can't silently add a surface.

## Hub Cockpit Shape

For the operator UI, avoid a generic workflow table. Use a pipeline cockpit:

- **Pipeline cards** on the main dashboard; each card opens a pipeline-specific detail surface.
- **Start panel** with topic/link textarea, post type selector, surface preset selector, and `Start Kairos research` action.
- **Cadence rules panel** visible in the cockpit.
- **Auto-approve toggles** per workflow stage: research, angle, draft, approval, publish.
- **Current runs tab** showing only runs moving now or waiting on operator action. Each current card owns its timeline and shows only the relevant generated artifact for the current gate: suggestions/angle options at the angle gate, draft text at the draft gate, and queue result at the queue step.
- **Queued posts tab** showing approved drafts whose publish step returned a queued artifact. Show the draft first; keep queue/cadence details secondary.
- **History tab** for completed/failed runs. Do not mix historical runs into the current-run cockpit.
- **Generated content approval lane** controls: approve, request rewrite, and use Kairos pick. Controls should appear only when an operator gate is active.

## Cadence and Topic Rules

- Personal feed: 2-3 posts/day across personal Facebook/LinkedIn.
- Personal mix: average 1 business-adjacent post per 4 random-interest posts.
- Business pages: no more than 1 business post/day per page.
- Business-scope topics: Business Solutions, free tools, workflows, useful automations, cool GitHub projects.
- Personal random-interest topics should use the approved v2 safe pool: music, gaming/retro games, YouTube/learning rabbit holes, sci-fi/fantasy/mythology, Boise/Mountain West/local life, family-safe life constraints, home/everyday systems, privacy/security for normal people, internet culture, cool open-source tools, creativity, and learning/research rabbit holes. Avoid over-indexing on builder/founder identity.
- Never use or mention phone automation workers, Facebook/eBay automation tactics, consignment/resale/flipping/Marketplace/eBay angles, or health/medical topics in personal-post research or drafts.

## Voice and Privacy Gates

- Personal posts must sound like Konan: loose, direct, human, no pitch voice, no polished corporate structure, and no AI tells.
- Business posts should map to TheoForge/Business Solutions and be proof-forward without sounding like ads.
- Do **not** include family names, private details, relationships, religion, or sensitive life facts unless Konan explicitly provides them for that specific post.
- If personal identity context is needed, check the Person Roots / Konan Canon privacy layer before drafting and require explicit approval before publishing.

## Output Shape for Draft Review

```markdown
## Signal Brief
- Why now:
- Surface fit:
- Confidence:

## Angle Options
1. ...
2. ...
3. ...
4. ...
5. 🎯 Kairos pick — ...

## Draft
[Humanized post copy]

## Surface + Cadence
[Selected channels and cap status]

## Approval State
Awaiting approval | Rewrite requested | Approved | Queued | Published
```

## Running Signal Research (last30days)

Run the engine with the uv-managed interpreter, never the PATH shim:

```bash
P=/home/konan/.local/share/uv/python/cpython-3.12-linux-x86_64-gnu/bin/python3.12
cd /home/konan/pantheon/god-packages/shared-skills/last30days/scripts
env -u PYTHONPATH -u PYTHONHOME $P last30days.py "<topic>" --emit compact --days 30 --output /tmp/<name>.md
```

- `python3.12` on PATH resolves to `/home/konan/.local/bin/python3.12`, a broken ELF shim with prefix baked to `/install` (`stdlib dir = '/install/lib/python3.11'`); it dies with *"Could not find platform independent libraries"* before doing any work. The uv path above is 3.12.13 and runs v3.8.3 clean.
- Always pass `env -u PYTHONPATH -u PYTHONHOME` - a leaked 3.11 `PYTHONPATH` (e.g. the messaging venv) reproduces the same crash.
- `--quick` is cheap but can collapse coverage to one source (HN only). Use the default profile for a slate; check the footer's source count (Reddit/X/YouTube/HN/GitHub/Digg = healthy) and the freshness line before trusting it.
- A bare run prints a **DEGRADED RUN WARNING** (keyword-search fallback) when the topic is named-entity-ish. Re-run with `--auto-resolve` (or pass your own `--plan '<json>'` with `intent` / `freshness_mode` / 3-5 paraphrased subqueries) so handles and communities resolve first; a degraded run's clusters are still usable for quotes but the coverage is thinner, so check the freshness line before leaning on it.
- `content-topic-bank.json` refreshes via `scripts/refresh-content-topic-bank.py`, which still shells out to the broken `python3.12`; all rows come back `confidence: degraded`. Prefer a live engine run for the day's slate and treat the bank as a fallback only.

## Command Center daily slate (dashboard ask)

When the Command Center dashboard asks for "today's social slate", the deliverable is a **file**, not a chat message — the dashboard, the notifier and the pick handler all read it.

- Write `~/pantheon/shared/social-pipeline/slate/<YYYY-MM-DD>.json` with `slate_id` (same date), `created_at` (UTC ISO), `status: "open"`, `recommended: <n>`, and `options` where each option carries `n, post_id, title, hook, surface, lane, job, promo_tier, offer, reply_keyword, angle, why_now, source_url, source_note, scheduled_day, scheduled_for, recommended, why_recommended`.
- **All three options are pre-scheduled** to a day ≥48h out (e.g. `Tue 07:30 MT` / `2026-12-23T14:30:00Z`); publish date is set at slate time, never at approval.
- `surface` strings are `theoforge-linkedin | konan-linkedin | theoforge-facebook | konan-facebook`; `post_id` prefix follows the surface code: `tli` TheoForge LinkedIn, `kli` Konan LinkedIn, `tfb` TheoForge Facebook (`tli-<YYYYMMDD>-<slug>`).
- **Set the pick twice**: `recommended` at the slate level holds the option `n`, AND that option sets `recommended: true`. `pipeline.save_slate` back-fills from either, but a slate written with only one of them is what a reader sees after a partial hand-edit.
- **Spread the slate across lanes and tiers**: one item per lane where possible, at most one `hard` promo, and at least one `none`-tier item — a 3-option slate of three soft pitches spends the promo cap before the week starts. Keep offers distinct across the three so "same offer ≤2 surfaces/week" cannot be violated by picking any pair.
- **`source_note` is the verbatim quote from the last30days output file** — copy it as recorded (keep transcript artifacts like `[music]` rather than tidying them), one item per option, and never write a quote the research run did not return. `source_url` is the item's link.
- **`reply_keyword` is `none` for awareness/tool slots** and a unique 2-3 word phrase otherwise; check `social_log.db` for already-reserved keywords before minting one (an empty `posts` table on a fresh pipeline means the cap and keyword registry are wide open — say so rather than skipping the check).
- **The A2A slate brief lives in the conversation log, not necessarily in this session's context**: newest file under `~/.hermes/profiles/kairos/a2a_conversations/ctx-*.jsonl` holds it. Read it there when a peer says "the brief a moment ago" rather than asking for a resend.
- **A "did you receive the slate brief / did you write it yet" check often means a parallel run already wrote it.** Re-stat `~/pantheon/shared/social-pipeline/slate/<date>.json` (mtime) immediately before writing — the dir can be empty when you start and hold a complete valid file minutes later. If it exists and validates, leave it untouched, confirm with `pipeline.current_slate()`, and reply with that path; never overwrite a valid concurrent slate with your own.
- **Validate an existing slate before vouching for it**: exactly 3 options, top-level `recommended` holds an option `n` and that option has `recommended: true`, every option carries all 18 keys, and `surface` / `lane` / `job` / `promo_tier` values sit in the enums above. If the slate is not yours, check each `source_url` is live (YouTube oembed `/oembed?url=...&format=json`, GitHub API) before calling it good.
- **Derive `scheduled_day`'s weekday with `date -d <date> +%a`, never copy the `SLATE_BRIEF` sample string** — the dashboard's sample (`"Tue 2026-12-23 07:30 MT"`) has the wrong weekday for its own date, and copying it stamps a wrong day label.
- **Verify the dashboard can see it before reporting**: from `/home/konan/pantheon/command-center` run `python3 -c "import pipeline; print(pipeline.current_slate())"` — the reader lives in `pipeline.py` (slate/draft record shapes in its docstring) and the UI in `panels/social.py`; a JSON file that fails to parse returns `None` and the dashboard renders an empty slate.
- **Notifying Konan**: `curl -s -X POST http://100.115.50.41:9130/api/notify -H 'Content-Type: application/json' -d '{"title": "Today social slate is ready", "body": "3 topics, one recommended - pick one", "url": "./#social"}'`. **Read the response body, not the HTTP code** — `{"sent":0,"subscriptions":0}` is a 200 with nothing delivered; report that plainly ("endpoint returned 200, no push subscribers registered") instead of telling the operator he was pinged.
- When reading `social_log.db` for cap/keyword state, `.schema posts` first: the table has no `scheduled_for` column (the schedule lives in the slate/draft JSON), use `publish_ts` / `approval_ts`.

## Picked option → draft record (single-post request)

When a peer or the dashboard says "Konan picked option N from slate <slate_id>", never publish.

**Command Center contract (current):** the dashboard pick creates `drafts/<post_id>.json` with an
`image_generation` counter and status `drafting`, then dispatches TWO briefs: Kairos writes ONLY
post copy (body/title/first_comment/notes), Iris writes a SEPARATE `graphics/<post_id>.json`
generation record with two distinct verified options. Kairos must not generate or write an image in
this flow; old single-brief steps below that say "Kairos writes draft + one graphic" are legacy.
The draft is not approvable until the operator explicitly runs `select_image` for an option from
the current generation. `pipeline.option_problem()` checks skill/visual_checked evidence, real
PNG/JPEG/WebP, sha256+size and media containment; `ready_to_publish()` requires copy plus selected
verified option; approve carries the draft token. Keep copy and graphics as separate atomic writers
so one A2A turn cannot overwrite the other's fields. Never fall back to text-only publishing.

1. **Read the slate, copy the option's own fields.** `~/pantheon/shared/social-pipeline/slate/<slate_id>.json` → `n`, `post_id`, `title`, `surface`, `lane`, `job`, `promo_tier`, `offer`, `reply_keyword`, `angle`, `why_now`, `source_url`, `scheduled_for`. Tier and job are copied, never re-judged: tier governs the graphic (`none` = no lockup, no mark, no URL), job governs the link rule.
2. **Ground the story in the source before writing.** The slate's `source_note` is one line; the real detail is in the source. For a YouTube source:
   ```bash
   yt-dlp --skip-download --write-auto-subs --write-subs --sub-langs "en.*" --sub-format vtt -o vid "https://www.youtube.com/watch?v=<id>"
   ```
   then strip the VTT (drop `WEBVTT` / `Kind` / `Language` / `-->` lines, dedupe repeated caption lines) and search the text for the named example — the exact figures, the cadence and the mechanism (what gets checked against what) are all in there, and the post is specific instead of vague. `https://www.youtube.com/oembed?url=<watch-url>&format=json` confirms the link is live and returns title + author for attribution.
   For a GitHub-repo source, read the repo README (`web_extract` on the repo URL) instead of trusting the slate angle's summary: feature list, license, deploy shape and the maintainer's own status caveat (e.g. beta software, keep backups) come from the README. **Do not put star/fork counts in the body** — they age between draft day and publish day, and two readers of the same repo page disagree (the slate's numbers and a fresh page read have differed by an order of magnitude). Date-anchor instead ("public since <date>") and keep the maintainer's own age/backup caveat in the body, where the reader needs it, not in `notes`.
3. **Scan the exact body you will save.** Write the body to a scratch file, run `python3 /home/konan/pantheon/scripts/copy_scan.py <file>` (expect `em_dash=0 en_dash=0`, `CLEAN`), then load that file's text into the JSON — never retype it, the saved bytes are what the drainer sends. **Scan `title` too, as its own file.** It is the card's preview/hook line and the approval surface is checked on hook and body separately: a clean body with a dash or an AI-ism in `title` still fails the gate.
4. **Record shape** (the contract is the `pipeline.py` docstring): `post_id, slate_id, option_n, surface, platform, title, body, first_comment, image, image_alt, scheduled_for, status, notes, feedback: [], created_at, approved_at: null, posted_at: null`. In the current Command Center flow the pick handler seeds this skeleton; Kairos merges copy fields only and leaves status `drafting` plus image/generation fields untouched until the operator picks an Iris option. Only a legacy single-writer flow sets `status: "awaiting_approval"` directly with `image` relative to pipeline root (`media/<post_id>.png`). `platform` is set from `surface` by `save_draft`.
5. **Link rule by surface.** Facebook: the link sits in the body as a native link and `first_comment` stays `""` (the drainer never posts a comment anyway). LinkedIn: the opposite.
6. **Verify through the reader the dashboard uses**, not by eye. From `/home/konan/pantheon/command-center`: `pipeline.find_draft(post_id)` returns the record, `pipeline.media_path(d['image'])` returns the PNG, `d['surface'] in pipeline.SURFACE_PLATFORMS` is true, and the `GRAPHIC LINE` sentence is a verbatim substring of `d['body']`. A file the reader cannot parse renders an empty card.
7. **`notes` stays `""`.** The draft record is only what gets posted — Konan's standing rule is that notes and feedback do not belong in a post. Carry the QA reasoning (tier consequence, second-hand numbers and how the post attributes them, what was kept out of the copy, comp path for a re-render) in the reply to the peer instead. A copy brief that says "update ONLY `body`, `title`, `first_comment` and `notes`" is naming the fields you are allowed to touch, not asking for prose in `notes`; the `NOTE ·` block renders on the approval card with the post. Leave it `""`, or if the brief demands provenance, one sentence of citation and nothing else — never a paragraph of survey figures, dates and graphic instructions.

- **A number quoted from a video is second-hand.** When the source says "according to <publication>", the post attributes it to that publication and `notes` states it was not pulled from the publication itself. Never launder a citation into a flat claim.
- **The comp quotes a sentence the body must contain.** Write the graphic line into the body first, then typeset it — a comp whose headline is not verbatim in the post is a rewrite waiting to happen.
- **In the Command Center split-copy flow the graphic is still pending when Kairos writes.** `graphics/<post_id>.json` is seeded `{status: "pending", options: []}` and Iris fills it on her own track — reading that file is confirmation only, never a precondition and never a write. Kairos still designates `GRAPHIC LINE: <sentence>` — in the reply, not in `notes` (which stays empty) — choosing a complete sentence already written verbatim into the body, so Iris has a headline that survives the copy check.
- **`notes` and `feedback` are rendered on the operator's approval card as part of the post.** `panels/social.py` `_draft_blocks()` appends `NOTE · {notes}` and `FEEDBACK · {feedback}` under the body, so anything left in either reads as post copy. Konan's standing rule: the record holds only what will be posted — write `notes: ""` every time and carry the QA reasoning in the reply. `feedback[]` is his own request log: leave the array intact and tell him the `FEEDBACK ·` block is a dashboard rendering change, not a draft field.
- **A dashboard "Request changes" brief arrives with his feedback text stripped.** `_copy_brief()` takes a `note` argument and never formats it into `KAIROS_DRAFT_BRIEF`, so the A2A message reads exactly like a first copy brief. Read `feedback` on the draft record to see what he actually asked before rewriting copy.
- **A rewrite round ends with `status: "drafting"`, not `changes_requested`.** The dashboard sets `changes_requested` when he hits Request changes, and the brief says to leave status as `drafting`; once the revised copy is saved, flip it back so the card returns to the pre-approval state instead of still reading as an open request. Selection and generation fields stay untouched.
- **Read the already-selected comp's pixels before rewriting copy.** When the draft carries a selected option, `vision_analyze` that image and transcribe every on-image line: the body must keep the comp's verbatim lines (the graphic line and any footer line) as substrings, and must not claim a feature the comp contradicts. A comp can carry a claim the source does not support — write the body to what the README actually documents, and flag the comp line to Iris in the reply rather than repeating it.
- **Merge copy fields by dict load + same-dir tempfile + `os.replace`.** Update only `title`, `body`, `first_comment` and `notes` on the loaded record; rebuilding the dict from scratch silently drops `image_generation`, `selected_option`, `selected_generation`, `image`, `image_alt` and `status`, which belong to the operator gate and Iris's parallel writer. Confirm the merge through `pipeline.find_draft(post_id)` and re-assert the `GRAPHIC LINE` substring in the saved body.
- **Single-comp delivery** (one picked post, tier `none`, one surface): one 1200×1200 comp is enough; the A/B/C pick gate is for the slate phase, not for a picked option. Recipe: `references/graphic-comp-rendering.md`.
- **Tier outranks the angle's wording.** A slate `angle` will sometimes say to close on the offer by name (a `soft` slot saying "a systems assessment is how we map the step"). Write the same move with the offer unnamed ("we start by naming the one step to remove first") and say so in `notes`; an angle phrase never smuggles the offer name or a price into a soft post.
- **A legacy draft with no `generation` -- `image_generation` missing/None and `graphics/<post_id>.json` absent — is not a running Iris job.** It predates the copy/graphics split and will sit "pending" forever. Dispatch `POST /api/action {panel:social, action:new_image, payload:{post_id, text}}` once through the live service; it increments the generation and A2A-briefs Iris. Do not send another while that generation is pending (duplicates overwrite/requeue work). Monitor the graphics JSON and, if needed, read the matching Iris session in `~/.hermes/profiles/iris/state.db` (`messages` by session_id) read-only. Iris can spend 10+ minutes on typography/vision iterations after a Codex rate-limit fallback; say queued/in progress, don't mistake elapsed time for failure.
- **A keyword CTA promises a thing that has to exist before you write it.** Find the fulfillment artifact first — `~/athenaeum/soulforge/rheta/output/*-one-pager.md` or the offer deck at `~/projects/theoforge-offers/copy/OFFER-COPY.md` (it also names what the offer may and may not be called: the free thing is a report, the paid one is the assessment) — make the CTA describe what that file actually is, and record its path in `notes` so Mercer sends the real thing. Never invent a deliverable in the CTA line; if the fit is a judgement call, say in `notes` that Konan should confirm the deliverable before go-live.
- **Read the last same-surface draft before writing.** In the Command Center flow the calibration set is the sibling records already in `~/pantheon/shared/social-pipeline/drafts/`: open the newest `tfb-*` (or `tli-*`) record and read its `title`, `body` and how it attributes a stat. That is the register the operator already approved, and it beats deriving tone from a brand KB alone — Facebook there is plain short sentences plus one question to the comments, never a LinkedIn post reflowed. **Hashtags: none** — the Command Center briefs forbid them and no approved record carries any, whatever the standalone `mkt-social` templates suggest. The older Rheta output (`~/athenaeum/soulforge/rheta/output/*-tli-*-draft.md`) is the legacy reference for the LinkedIn voice.
- **Cap and keyword collisions are read from pipeline state, not from Rheta's output.** A draft sitting in `~/athenaeum/soulforge/rheta/output/` was never picked, so it occupies no keyword and does not count toward the cap; `~/pantheon/shared/social-pipeline/drafts/`, `~/pantheon/phone-queue/pending/` and `social_log.db` are the lists.

## New image request (Command Center "New image")

When the dashboard's `new_image` action (or a peer saying "new image" / "redo this with the new
skills") hits a draft, keep the post copy, surface and selection untouched in the draft. Iris writes
a new **graphics generation record** only; the operator then explicitly picks an option in the
dashboard. Never publish and never set `status: awaiting_approval` yourself.

1. **Read the draft** `~/pantheon/shared/social-pipeline/drafts/<post_id>.json` and its
   `image_generation` number. `new_image` has already incremented it, cleared old selection/image,
   and written a pending `graphics/<post_id>.json`. Copy `surface`, `promo_tier` (from the slate
   option), `scheduled_for`, and the verbatim `GRAPHIC LINE` from the body. Never rewrite body,
   `selected_option`, `selected_generation`, `image`, `image_alt`, or status.
2. **Route through the installed social-media-skills library**, not Kairos's index:
   `~/.hermes/profiles/iris/skills/social-media-skills/` (also global `~/.hermes/skills/social-media-skills/`).
   Read `image-prompt/SKILL.md` and `image-prompt/references/choosing-the-tool.md`; for a stat/quote
   card read `quote-cards-and-text-graphics/SKILL.md`; `infographic-and-data-viz` routes a lone
   number back to quote cards. Read `design/social-comp-design/SKILL.md` for the brand composition
   rules. Brand feel: TheoForge dark `#141413`, parchment `#F5F4ED`, gold `#C8A87C`; Source Serif 4 / Inter.
3. **Pick the maker by job, with Codex first.** The operator's standing order for Command Center graphics is **Codex image generation primary**. Photoreal/lifestyle/background art → Codex first. Typographic quote card → do not ask an image model to spell a long headline; generate clean no-text artwork with Codex first, then typeset the exact copy in the brand fonts (Pillow/HTML) as Iris does, or use a text-capable model only when the base artwork genuinely needs words. Use the installed social graphics skills for composition; do not silently use the older generic comp-HTML routine or bypass them. Cloudflare FLUX is only the fallback in step 5.
4. **Prompt for exact text.** Quote every line; state line breaks explicitly on phrase boundaries;
   one card per option; no logos/marks/URLs when `promo_tier: none`; attribution kicker on
   second-hand numbers. Create TWO visually distinct concepts for the operator to pick between.
5. **Generate — Codex primary, Cloudflare fallback only.** Use the installed `codex-image-generation` skill/CLI, or call the shared wrapper `/home/konan/pantheon/scripts/social_image_fallback.py --prompt "..." --out "/abs/path.png" --aspect "1:1"`. Its default `auto` tries Codex first, validates with Pillow, and invokes Cloudflare Workers AI FLUX.1 schnell only if Codex fails, is rate-limited/unavailable, or returns an invalid image. `--provider cloudflare` skips straight to the fallback (use only after Codex was tried and failed, or for an isolated fallback smoke test); `--provider codex-image-generation` runs Codex without fallback; default `auto` is the production path. Never choose Cloudflare first because it is faster. The wrapper records provider, center-crops to the requested aspect, and keeps Cloudflare credentials out of output. Workers AI free tier = 10,000 neurons/day; a 1024-square four-step image measured 172.8 neurons. Do not report image generation as impossible when Codex is capped — the fallback exists for that case.
6. **Verify by looking, not by exit code.** Run `vision_analyze` on every output and transcribe each
   line: exact words, punctuation, line breaks, no garbled text/logo. Only after actually inspecting
   real PNG/JPEG/WebP bytes mark `verified: true` and `visual_checked: true`.
7. **Write unique generation-scoped files under `media/`** (include `post_id` and generation, e.g.
   `<post_id>-g2-a.png`) and compute actual `sha256sum` + byte size for each. Never overwrite the
   previous generation or claim an old file as fresh. `/api/media/<name>` has no cache-buster.
8. **Write the SEPARATE graphics record atomically** to
   `~/pantheon/shared/social-pipeline/graphics/<post_id>.json` with:
   `{"post_id", "generation", "status": "ready", "created_at", "options": [{"id": "a",
   "generation", "image": "media/<file>", "alt": "...", "sha256": "...", "size": N,
   "skill": "codex-image-generation + social-media-skills/social-comp-design",
   "provider": "codex", "verified": true, "visual_checked": true, "verified_at"}]}`. If Codex
   failed and the Cloudflare fallback rendered it, set `provider: "cloudflare-flux-1-schnell (fallback)"`
   and record that in `skill`. If rendering fails, write `status: "failed"` with a short `error` and
   empty options — do not fabricate options. Do NOT edit the draft file at all.
9. **Verify through the dashboard reader** from `/home/konan/pantheon/command-center`:
   `pipeline.graphics(post_id)` has current generation and `pipeline.valid_options(draft)` returns
   both options; `pipeline.selected_option(draft)` is still None until the operator clicks. The
   draft stays non-approvable and old-generation options fail `option_problem`. Reply with the
   graphics path and the two image paths; do not auto-select.

## Daily Slate Collision Check

The general (LinkedIn) and Facebook pipes both fire at 12:30 UTC. Before finalizing a slate, read the sibling pipe's output for today (`~/.hermes/cron/output/<job_id>/<date>_*.md`) and drop any topic that overlaps its lanes - the same headline, stat, or link appearing in both pipes on the same day is the failure mode. Also check the last 5 produced days in the sibling output dir, because a failed run produces no output and the rotation window does not advance.

## Live-publish smoke test (queue → phone → live URL)

When Konan says "test the posting", the test's first step is usually a draft, not a queue job. Check state before promising a handoff:

| Where | What it tells you |
|---|---|
| `~/athenaeum/Codex-God-Mercer/pipeline/social_log.db` → `posts` | `post_id, status (picked/queued/published), promo_tier, approval_ts, publish_ts`. **Zero rows = no post exists yet**, so the pipe cannot be exercised with existing content. |
| `~/pantheon/phone-queue/pending/` (and `running/`, `done/`) | Job JSONs the drainer will pick up. Empty `pending` + zero `posts` rows = nothing approved. |
| `~/.hermes/profiles/<god>/content/{queue,drafts,posted}` | Old per-god dirs, stale since the consolidated flow. Empty here means nothing, not a failure. |

**Do not `grep -r` across `~/.hermes` to find social state** — `state.db`, curator backups and web caches make a single grep run past the 180s terminal timeout. Query the sqlite file or list the specific directories above.

Rules for the test post itself:

- **Pick a `promo_tier: none`, job `awareness` post** — no keyword, no link, no offer. A failed publish then costs nothing, the comp carries no lockup/URL so a bad crop leaks nothing, and the LinkedIn first-comment link rule stays out of a plumbing test.
- **Same-day is an override, not a default.** `✅/Go` means ≥48h out; when the operator approves same-day for a test, have it said explicitly in the thread and recorded as an override, so the cadence and promo-cap reads stay honest and next week's reader can tell a bug from a new habit.
- **Hand off body text byte for byte.** Ask Kairos what the drainer takes (plain text, real newlines) before drafting; the phone job carries the body as approved and the comp quotes `GRAPHIC LINE` verbatim, so collapsed line breaks or a mangled hashtag breaks the graphic agreement.
- **Verify on the live URL, not the upload.** After publish, Iris reads the live post to confirm the image rendered uncropped; a green queue result is not the proof.
- **Business-page test = two jobs, one comp.** LinkedIn Company Page and Facebook Page get separate phone-queue jobs, the same verbatim `GRAPHIC LINE`, and a per-surface rewrite by default (never the same text on both unless the operator explicitly asks for one identical post). When the operator says the same post and the same graphic may go to both pages, reuse one body and one 1200×1200 safe-zone comp across both surfaces and record that explicit scope. Before queueing a LinkedIn Company Page job, verify the phone account can actually see and select the target Page as an admin — a company name listed as profile experience is not a managed Page. `linkedin_page_selector_not_found` means stop and fix Page access/login; do not requeue the same job.
- **The drainer never posts the first comment.** `publish_social_post` takes `first_comment` but only writes `first_comment_pending: bool(text)` — no comment code exists in `phone_social_publisher.py`. So a post whose CTA says "link in the first comment" needs a named poster: either someone posts the comment from the phone after the post verifies live and confirms it is visible, or the last line is rewritten before queue so it never points at a comment that does not appear. Settle which before the job lands in `pending`, and tell the operator which one is happening.

## Number sync and the promised follow-up (pre-queue gate)

- **The landing page is the source of truth for every number in a post.** Reconcile the graphic line, the body's itemized numbers and the live page's displayed default at QA **and again immediately before the job lands in `phone-queue/pending/`**. Pages are edited live; a rewrite between the gate and Go silently invalidates the copy. Check `last-modified`, cache-bust the fetch, and read JS-computed defaults out of the hydrated DOM (`google-chrome --headless=new --dump-dom <url>` → the hidden inputs) — a number rendered by script is not in the HTML source. Fetch twice across the flow: if two fetches disagree the page is being edited right now. **On mismatch, STOP and do not queue** — ask the page owner whether the rewrite is finished and what the frozen default is, then re-cut copy + comp to the surviving number or restore the page.
- **The inputs have to match too, not just the total.** A post saying "four prefilled inputs" against a page that now asks "Question 1 of 12" is wrong even if the totals agree.
- **Prove the promised follow-up before Go.** A "report within one business day" line is an obligation: POST one clearly marked test submission through the live form using the payload the page really emits (hidden fields from the `--dump-dom` dump), read the response ids, then read the CRM record back through MCP and check per-field mapping — per-line numbers, tier, attribution, assignee. A 200 that says `created` does not mean the fields landed; `assigneeId: null` means the task has no owner. Recipe: `references/publish-preflight.md`.

## Common Mistakes

- Don’t generate from vibes; run or consume the signal brief first unless Konan explicitly asks for a quick no-research draft.
- Don’t stop at 3 topic options; the v2 workflow requires 5 choices with one Kairos pick.
- Don’t treat Facebook as a LinkedIn rewrite dump; platform notes must distinguish tone and structure.
- Don’t publish automatically without the explicit approval/publishing contract.
- Don’t make the cockpit a generic workflow table; content runs need their own card/detail/approval lane.
- Don’t present generated artifact placeholders as final content if Conductor has not yet written Kairos/Rheta output into the run context.
- Don’t assume an approved draft exists because someone asked to test the posting — check `social_log.db` and `phone-queue/pending/` first, then say plainly that the first step is a draft.
- Don’t let a multi-agent thread turn the three operator gates (topic → image → post) into a running engineering status feed; see the discussion-thread protocol above.
- Don’t tag a post about our own site/counter/report `none` — our stuff appears in it, so it is `soft`; settle it at the QA gate and say so.
- Don’t put a URL in the pixels of a `soft` comp — the link belongs in the first comment, and a staged/noindex page URL baked into an image outlives the page.
- Don’t answer a “boring” verdict by restyling the same card — rebuild the set as object, colour field and data-viz, same graphic line and numbers (`references/graphic-comp-rendering.md`).
- Don’t QA a comp at full resolution only — a 1200px square is read at ~420px in feed, and a 23px line turns to texture there. Size the line that closes the objection at 34–38px, and check a downscaled copy.
- Don’t assume a comp edit landed because the render exited 0 — a string replace that missed by an entity re-renders the old comp silently; grep the HTML for the removed text first.
- Don’t queue a post because its number matched the landing page at QA — re-fetch the page (cache-busted, `last-modified` checked) before writing the job; the page is a living document and the post is not.
- Don’t take a webhook response's `created` flags as field-level proof — read the CRM record back and confirm the per-line fields, attribution and assignee actually populated.
- Don’t publish or queue anything from a picked-option draft request — `status: awaiting_approval` is the end state of that turn; the reply is the two paths, one line.
- Don’t retype a body into the draft JSON after scanning it — load the scanned file, or the dash-free text that passed the scan is not the text that ships.
- Don’t let a video-sourced number stand unattributed — “according to <publication>” in the source becomes an attribution in the post plus a note that we did not read the publication.
- Don’t overwrite a media file in place when a `new_image` request replaces a graphic — `/api/media/<name>` has no cache-buster; write `<post_id>-vN.png` and point the draft at it.
- Don’t trust a text-card image model's success response — `vision_analyze` the file and read back every line, spelling, and line break; and if using `content_image_step.py` for a card with words, pass `--no-text-suppression` or its default suffix says "no text of any kind".

## Reaction gate and image step (v3, live 2026-09-26)

Three scripts carry the v3 pipeline's interactive steps:

- `scripts/reaction_choice.py` - the A/B/C + ❗ gate (generic: topic, draft, image)
- `scripts/content_image_step.py` - two-tier image generation
- `scripts/content_image_runner.py` - `draft` (generate + post choice) / `collect` (apply choice)
- `scripts/content-image-cron.sh` - 06:00 collect+draft, `*/15` collect-only

### The gate must know WHO chose

Two checks, both required: the actor is in `DISCORD_ALLOWED_USERS` **and** is not a bot.
Without the bot check the agent picks its own option; without the allow-list any member
steers published content.

- **An empty allow-list refuses everyone.** `if humans and ...` short-circuits an unset
  list to "allowed" - that is the absence of verification, not permission. Note
  `proposal_surface.py` still has the short-circuit form; `reaction_choice.py` does not.
- **Read reactions over REST.** `fetch_messages` returns counts, and a count cannot say
  who reacted. A count is evidence that looks like proof and isn't.
- **One message per choice.** The emoji carries the choice (🇦/🇧/🇨), so all options -
  and all image variants - belong in ONE message. `proposal_surface.py` needs one message
  per proposal only because a bare ✅ cannot name which of five.
- **Ambiguity is refused, not resolved.** Two options chosen → `ambiguous_choice`. "Most
  recent wins" silently discards a deliberate earlier choice.
- The bot pre-adds the reactions so the operator can click; the reader must then refuse
  all of them as bot votes. Verified live - this is the identity check working.

### Discord rate-limits the gate, and it costs you choices

Measured: three consecutive `collect` runs hit `HTTP 429` on runs 2 and 3, surfacing as
`read_failed` - so a choice the operator made would be silently missed by the cron meant
to pick it up. `_api` retries 429/5xx with **bounded** attempts, honouring Discord's own
`retry_after` (JSON body first, then the header, clamped to 30s). A rate limit is "come
back later", not "no". Any new Discord-reading cron needs this.

### Image generation runs on the Nous subscription

`image_gen: {provider: nous, model: fal-ai/...}` - the managed FAL gateway, **no FAL key**.
Two tiers: `fal-ai/z-image/turbo` (~4s, $0.005/MP) for drafts, `fal-ai/nano-banana-pro`
(~19s, $0.15) for hero. All 25 catalogue models work through the sub.

**The `fal` extra imports only from Hermes' committed generation venv**
(`~/.hermes/installs/<id>/environments/<id>/venv`, Python 3.14), never the base install
venv - and the ImportError misleadingly names the base venv. `content_image_step.py`
re-execs itself onto the right interpreter, because a 6am cron cannot be expected to know.
A script that swallows this per-item reports `0/N rendered`, which reads like a broken
catalogue rather than a broken environment.

Variants differ by seed **and** composition modifier. Seeds alone give three rolls of the
same idea; the pipeline wants three different treatments to choose between.

### Prove a gate by mutation, not by green

A passing suite proves nothing until you have watched it fail. Mutate the source and
confirm the test catches it. Two lessons from doing this here:

- A mutation to `actor_is_human` **survived** because `read_choice` had its own early
  return and masked it. Integration-level tests do not isolate a unit guarded twice; add
  a unit-level test for the guard itself.
- `unbounded retry` was an **equivalent mutant** - the bound came from `range(attempts)`,
  so deleting the early-exit line changed nothing. Say "equivalent mutant", do not
  "fix" a non-bug.

Also: a stub that compares a raw emoji against a URL-quoted path never matches. Quote
the emoji in test fixtures.

### Image prompts: documents and screens produce gibberish text

Image models render any document, screen or sign as *simulated* text - letterforms that
look like writing and are not. Measured 2026-09-26 on a prompt saying "a small business
owner reviewing paperwork":

| prompt | result |
|---|---|
| documents in scene, no suppression | 2 of 3 variants garbled |
| documents in scene + "no text" suffix | **2 of 3 STILL garbled** |
| documents/screens removed from scene | 3 of 3 clean |
| real headline via `ideogram/v4/fast` or `v3` | legible, correctly spelled |

**The prop is the cause; a "no text" instruction is only a partial mitigation.** Do not
claim a fix after adding a suffix - the original failing prompt still failed with it.

- `content_image_step.lint_prompt()` warns when a prompt contains a text-inviting prop
  (paperwork, document, form, contract, report, spreadsheet, invoice, screen, monitor,
  laptop, sign, label, whiteboard, chart...). Warnings ride in the manifest as
  `prompt_warnings` and print in the CLI. Silent for text tiers.
- Image prompts should describe **people, places, objects and light** - never documents,
  screens or signage.
- When a post genuinely needs a headline baked in, that is a `text` tier job
  (`ideogram/v4/fast`, `ideogram/v4/instant`), not a photo-model job. The photo models
  cannot spell. Suppression is skipped for text tiers so it does not fight the caller.
- Verify image output by LOOKING at it (`vision_analyze`), not by the exit code. Every
generation here "succeeded" while producing gibberish.

## Verification

Before declaring a social-content cockpit or workflow change done:

1. Read the Conductor YAML and Hub cockpit source.
2. Verify the API exposes the v2 workflow contract.
3. Verify the browser shows the Social cockpit with topic/link intake, cadence rules, stage list, and generated-content approval lane.
4. Exercise approve/rewrite/Kairos-pick decisions against a run or safe fixture.
5. Confirm `git diff --check` and relevant syntax/build checks pass.
