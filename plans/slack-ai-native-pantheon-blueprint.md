# Pantheon on Slack — AI-Native Blueprint

**Status:** Exploration / Phase 0 candidate
**Date:** 2026-12-15
**Author:** Hermes
**Input:** live Discord guild "Pantheon" (27 channels, 4 categories, 13 roles, 14 members) + Slack 2026 AI platform research

---

## 1. TL;DR — the verdict

1. **The move is viable today.** Hermes already ships a Slack gateway (Socket Mode, per-bot tokens), so every god can be its own Slack app exactly like it's its own Discord bot. Channel/thread semantics port 1:1.
2. **Slack in 2026 is not "Discord with a different logo."** It has an AI layer Discord doesn't: Slackbot as a personal agent, **Slackbot Skills** (canvas-stored playbooks), **Slackbot Tasks / Agent Tasks** (scheduled + event-triggered agent runs), **Workflow Builder AI steps with human-approval steps**, **Lists**, **Slack Code channels**, **Slackbot MCP client**, and **Slack Connect**.
3. **The architecture that fits Pantheon:** Slack = surfaces (channels, canvases, lists, approvals, huddles) + human front door (Slackbot). Pantheon gods stay the brains (own Slack app identities, own memory via Ichor, own MCP tools). Don't replace gods with Slackbot — plug Slackbot into Pantheon via MCP and let it route.
4. **The single biggest win:** `Slackbot MCP client` → Pantheon MCP server. Konan asks one agent in Slack ("what's blocked across pipelines?") and it queries Pantheon tools under his own permissions. Discord has no equivalent.
5. **The catch:** Slackbot agent, Skills, AI workflow steps, and channel-level AI exclusions are gated to **Business+ v2 ($15/user/mo annual)** — with a hard per-user cap of **15 Slackbot messages/week and 3 task runs/day** on Business+. Enterprise+ ($45/user/mo, quote) lifts the caps and adds AI exclusions. For a 14-member server that's ~$210/mo vs $0.

---

## 2. What Slack actually is now (Dec 2026) — the pieces that matter

| Capability | What it does | Plan gate |
|---|---|---|
| **Slackbot (AI agent)** | Personal agent over messages, files, channels, calendars, connected apps. Permission-scoped to the asking user, cites sources, private per user. Can act: send messages, create channels, set status, draft email/calendar. | Business+ ($15/u/mo annual). 15 msgs/u/week, 3 task runs/day. Enterprise+ uncapped. |
| **Slackbot Skills** | Reusable instruction sets stored as **canvases** — "AI playbooks" (Daily Priorities, Meeting Prep, Research Synthesis, Incident Management, Weekly Update, Project Kickoff + custom). | Business+ v2 / Enterprise+ (add-on on older plans) |
| **Slackbot Tasks / Agent Tasks** | Agent runs triggered by **events** (new List item, reaction, keyword in channel) or **schedules** (weekly pipeline report Wed 8:45am). Third-party agents can have tasks too. | Business+ / Enterprise+ |
| **Workflow Builder (agentic)** | Steps: **AI Generate** (summarize/translate/draft/classify), **Start Conversation with Slackbot**, **Start Conversation with an Agent**, automated message triggers (keyword filters over up to 20 public channels), and **automatic human-review/approval steps** before an AI output hits a business app. | Workflow Builder on Pro+; AI steps + agent steps on Business+ |
| **Slackbot MCP client** | Slackbot connects to remote MCP servers (HTTP) declared in the Slack app manifest (`mcp_servers` + `mcp:connect` scope). Tested working Oct 2026 on a free workspace with a tunneled server. | Beta-ish; works across plans |
| **Slack MCP server** | Official hosted remote MCP at `https://mcp.slack.com/mcp` (OAuth). Lets external AI clients (Claude, Cursor, Perplexity, any registered app) search/read/write Slack under user permissions. | All plans; approved clients |
| **Slack Code channels** | Project-based channels where team + AI coding agents (Claude Code, Devin, Copilot, Vercel, custom via Slack Code API) work in the open. | Aug 2026 feature; security model inherited |
| **Add Agent to Slack / Agent Kit / AgentExchange** | Bring external agents in as native Slack apps; `slack create agent` scaffolds one in minutes; marketplace for agents. | All plans |
| **Canvas / Lists / Huddles** | Docs pinned to channels; structured task/record lists; audio huddles with AI notes/recaps. | Pro+ (AI notes Pro $7.25; recaps Business+) |
| **AI guardrails** | AI respects Slack permissions; no training on customer data; **channel/canvas/list exclusion** from AI context. | Exclusion controls: Enterprise+ |
| **Native CRM / Salesforce** | Slack CRM + Agentforce sales/IT/HR agents inside Slack. | Not relevant — Pantheon uses Twenty CRM. |

Sources: slack.com/blog/news/feature-drop-jan26, slack.com feature pages (slackbot, code-channels, agentic-platform), promptql.io/blog/ai-native-slack (Oct 24 2026), vantagepoint.io May 2026 admin update, lapaasvoice.com Nov 18 2026 Agentic Automation Hub, iamglad.ai / insearch.ai / rock.so Slack pricing (Sep–Nov 2026), slack.green Oct 2 2026 Slackbot MCP client test.

---

## 3. Discord → Slack mapping (concrete, against the live server)

| Discord (live) | Slack equivalent | AI-native upgrade |
|---|---|---|
| Server "Pantheon" (14 members) | Single Slack workspace, 14 human seats | Slack Connect for client-facing channels (guests don't need seats) |
| Category **Pantheon Gods** | Channel name prefix `god-` (Slack has no enforced categories; sidebar sections are per-user) | `#pantheon-start` Channel Canvas = directory of gods, owners, channels; Slackbot can answer "who owns design?" |
| `#hermes-ops` `#marvin` `#hephaestus-forge` `#rheta-copy` `#iris-studio` `#thoth-library` `#apollo-muse` `#caduceus-health` `#kairos-social` `#mercer-sales` `#colliape-muse` `#mercury` + `#marvin` (dup) | Same names; each god = Slack app (bot user) posting via `chat.postMessage` | Each god's **Channel Canvas** = standing brief + latest digest + open threads. Slackbot thread summary replaces scrolling |
| Discord **threads** / auto-threading | Native Slack threads (`thread_ts`) — same shape; Slack does not auto-thread per message, so Hermes handles it (it already does for Discord) | Slackbot "summarize thread" + reply-in-thread |
| Category **Pipelines** + 6 channels (linkedin/facebook personal/business, theoforge blog, jobs) with approval cards | Collapse to **2 channels** (`#content-pipeline`, `#jobs-pipeline`) + a **Slack List** per pipeline holding items/status/owner/platform | Workflow: new List item → **AI Generate** draft → **approval step** (human) → hand to publisher god. Native audit trail |
| `#email-drafts` (Send/Rework/Discard buttons) | `#email-drafts` + Block Kit buttons (works today via Hermes) | Workflow Builder approval step OR Slackbot native action with explicit confirm. Keep the "never send without approval" rule as a workflow gate |
| `#important-emails` | Same | Slackbot daily recap; Hermes pushes only matches |
| `#client-notifications` | Same + optional Slack Connect channel per client | Client sees it in their own Slack if they have one |
| `#contact-intake` (card photo → Twenty CRM) | Same; Hermes app listens for file uploads (Events API) | Slackbot file/visual context can pre-read the card; Hermes still writes the Twenty record |
| Category **CRM** | Fold into `#contact-intake` + Slack List view of open deals (or Slack CRM later — not now) | Agent Task: "new List row" → enrichment prompt |
| `#general` | `#general` | Daily digest canvas pinned |
| `#notifications` (cron/system) | `#notifications` | Slackbot Task / scheduled prompt for per-user briefings ("Today" view) |
| `#hermes-voice` + "Hermes VC" voice channel (voice-brain) | `#hermes-voice` + **huddles** (Slack has no persistent voice rooms; huddles are ad hoc) | Huddle notes/recap auto-generated — replaces custom transcription |
| Roles: Hermes, Marvin, Thoth, … (13) | **Slack apps** (identity) + **user groups** `@hermes`, `@marvin` (mentionable, group DMs) | User group mention = notify the god's channel |
| Per-god Discord bot tokens | Per-god Slack app: `SLACK_BOT_TOKEN` (xoxb) + `SLACK_APP_TOKEN` (xapp, Socket Mode). Hermes gateway `platforms.slack` supports this | — |
| `DIGEST.md` (shared, 2h cron) | Daily **Canvas** updated by Hermes + pinned; kept as file in repo too | Slackbot reads canvases as knowledge sources |
| Dawn Patrol / morning briefing | `#dawn-patrol` channel + **Slackbot Skill** "Dawn Patrol" (canvas playbook) + scheduled prompt 06:00 | Built-in "Daily Priorities" skill for Konan's personal layer |
| Handoffs between gods (handoff docs) | `#handoffs` channel + Canvas per handoff; or DM between apps | Slackbot summarizes the handoff; Workflow can route to assignee |
| Voice channel / VC | Huddles | — |
| Forum channels | **None** — Slack has no forum primitive. Use threads + Lists | — |

---

## 4. Target architecture

See `slack-pantheon-architecture.png`.

```
HUMANS (Konan, clients) ──▶ Slack workspace
                                │
   ┌────────────────────────────┴───────────────────────────────┐
   │  Slack surfaces          │  Slack AI layer                  │
   │  #god-* channels         │  Slackbot (personal agent)       │
   │  #content-pipeline       │  Slackbot Skills (canvas)        │
   │  #email-drafts approvals │  Slackbot Tasks / Agent Tasks    │
   │  Slack Lists (pipelines) │  Workflow Builder (AI + approve) │
   │  Channel Canvases        │  Slack Code channels             │
   │  Huddles                 │  Slackbot MCP CLIENT ──┐         │
   └──────────────────────────┴────────────────────────┼─────────┘
                                                       │ remote MCP
   ┌───────────────────────────────────────────────────▼─────────┐
   │  PANTHEON AGENTS — one Slack app per god (Socket Mode)      │
   │  Hermes · Marvin · Thoth · Rheta · Iris · Kairos · Mercer…  │
   └───────────────────────────────┬─────────────────────────────┘
                                   │ MCP + local tools
   ┌───────────────────────────────▼─────────────────────────────┐
   │  PANTHEON CORE: Pantheon MCP · Ichor memory · Conductor     │
   │  cron/heartbeats · Ichor tiers · Twenty CRM · Resend · social│
   └─────────────────────────────────────────────────────────────┘
```

**Division of labor — the rule:**
- **Slackbot** = the human's front door and router. Personal, private, permission-scoped. It can call Pantheon MCP (ichor_retrieve, handoff, draft queue) and hand off to a god app.
- **God apps** = shared, persistent, stateful specialists with Ichor memory and their own channels. They do the work and post into channels.
- **Workflow Builder** = deterministic glue + approval gates (native audit trail).
- **Slack Lists** = pipeline/system-of-record *state* (replaces pinned status messages and emoji reactions).
- **Canvas** = living docs (digest, god briefs, specs) and the storage format for Slackbot Skills.

---

## 5. Proposed channel skeleton (27 → ~20)

Naming convention replaces categories (Slack sorts alphabetically; prefixes create visual grouping, sidebar sections are per-user):

**Ops (5)**
- `#general`
- `#notifications`
- `#dawn-patrol`
- `#hermes-voice` (huddles)
- `#pantheon-start` (Canvas directory, pinned; new-member map)

**Gods (12)** — keep exact Discord names so muscle memory + webhook maps port unchanged:
`#hermes-ops` `#marvin` `#hephaestus-forge` `#rheta-copy` `#iris-studio` `#thoth-library` `#apollo-muse` `#caduceus-health` `#kairos-social` `#mercer-sales` `#colliape-muse` `#mercury`
- Note: two channels named `marvin` exist in Discord (`#marvin` under Text Channels, `#marvin` under Pantheon Gods) — Slack requires unique names. Collapse to one `#marvin`.

**Pipelines (2 + Lists)**
- `#content-pipeline` (replaces 5 content channels) + Slack List `Content Pipeline` (rows: platform, pillar, status, owner, due, link)
- `#jobs-pipeline` + Slack List `Jobs`

**Inbox / approvals (4)**
- `#email-drafts` (approval buttons; hard gate before any send)
- `#important-emails`
- `#client-notifications`
- `#contact-intake`

**Optional new (2)**
- `#handoffs` (god→god handoff docs as canvases; replaces DM-based handoff)
- `#code` — Slack Code channel for Marvin (coding agents working in the open, visible to Konan)

---

## 6. What Slack gives us / what it takes away

**Gains**
1. **One front door for Konan** — Slackbot answers cross-cutting questions ("what's blocked?", "draft a reply to X") and calls Pantheon MCP; no need to know which god channel to visit.
2. **Native approval gates with audit trail** — Workflow Builder human-review steps formalize the client-comms rule ("never send without Konan's go") better than hand-rolled buttons.
3. **Scheduled + event-driven agents without custom cron** — Slackbot Tasks / Agent Tasks (new List item → draft; reaction → suggested reply) replace some Hermes cron jobs and `#notifications` noise.
4. **Slack Code channels** — multiplayer agent coding surface for Marvin + Claude Code/Codex/OpenCode; timeline visible like our Discord ops threads.
5. **Slack Connect** — client-facing channels without giving clients a seat (Clara, TheoForge prospects); big structural win for the business side.
6. **Canvas per god** — digest/spec/brief as a living doc instead of 500 unread messages; also the storage unit for Skills.
7. **Huddle notes** — free transcription/summary; the voice-brain channel gets a native recorder.
8. **Enterprise search (Enterprise+)** across Google Drive/SharePoint etc. — helps research gods.

**Costs / risks**
1. **Money.** Business+ $15/user/mo annual ($18 monthly) for the AI layer; 14 seats ≈ $210/mo. Free/Pro = no Slackbot agent, no Skills, no AI workflow steps. Enterprise+ (quote, ~$45/user/mo per Najar) needed for AI exclusion controls + uncapped Slackbot. Slackbot on Business+ is capped at **15 messages/user/week and 3 task runs/day** — fine for 14 people, tight if a god "borrows" a human's Slackbot.
2. **Slackbot is personal and private.** Shared/team AI context is not Slackbot's default (Slack Code is the exception). Our gods-as-apps remain the only shared agent identity — good news for architecture, but don't expect Slackbot to replace them.
3. **No channel categories.** Sidebar sections are per-user; naming prefixes + Canvas directory are the only shared structure. Slightly worse than Discord's enforced categories.
4. **No forum channels.** Pipeline per-item state has to live in Lists or threads.
5. **History migration is not practical.** Slack history APIs are rate-limited (tier 3-ish, ~50 msg/min/channel) and there's no bulk import for a new workspace. Plan: fresh workspace, archive Discord read-only, keep Ichor/Athenaeum as the real memory of record.
6. **Data boundary.** Slackbot's model runs inside Slack (Anthropic Claude per press reports), not trained on customer data; but only Enterprise+ can exclude specific channels/canvases/lists from AI context. Client channels (`#client-notifications`, anything under Slack Connect) should be AI-excluded once/if on Enterprise+, or kept off Slack AI.
7. **Socket Mode apps.** 12–13 apps × Socket Mode connections = 12–13 websocket sessions; Hermes gateway already handles reconnect/watchdog per platform, but it's more moving parts than one Discord bot. Alternative: one god-router app + per-god bot identities via multiple apps only where needed. (Keep per-god apps for identity parity.)
8. **9 TBDs in Slack's newer features** — Slackbot MCP client was still beta-flagged in mid-2026 (`mcp:connect` scope gated on some workspaces, worked Oct 2026 on free). Treat MCP-as-Slackbot-tool as a pilot, not a dependency.

---

## 7. Phased rollout (each phase has a concrete "done" test)

**Phase 0 — Proof (½ day, $0 on the Free plan — no card needed)**
- Create workspace on Business+ trial.
- Create 3 Slack apps: Hermes, Marvin, plus one specialist (Thoth).
- Wire Hermes `platforms.slack` config (`SLACK_APP_TOKEN`, `SLACK_BOT_TOKEN`, channel allowlist) on a staging host; mirror `#hermes-ops`, `#general`, `#email-drafts`.
- Done = Hermes posts digest + replies in a thread + an approval button message round-trips.

**Phase 1 — Skeleton (1–2 days)**
- Create ~20 channels + naming convention + `#pantheon-start` Canvas directory.
- Create Slack Lists for Content Pipeline + Jobs; migrate open items from Discord pins.
- Done = Konan can navigate the workspace and see pipeline state in Lists, no Discord open.

**Phase 2 — Fleet parity (2–3 days)**
- Roll remaining 9 god apps; port webhook map (channel-per-god), handoff routing (`#handoffs`), `#hermes-voice` huddle.
- Port client-comms approval to Workflow Builder approval step (or keep Block Kit until then).
- Done = every live Discord automation has a Slack twin; Discord set to read-only for 1 week.

**Phase 3 — AI-native layer (1 week)**
- Expose Pantheon MCP over HTTPS; register as `mcp_servers` in the Hermes Slack app manifest → Slackbot MCP client pilot.
- Convert Dawn Patrol + Daily digest + Meeting Prep into **Slackbot Skills** (canvases) and scheduled prompts / Slackbot Tasks.
- Wire Agent Tasks: new List row → AI Generate draft → approval step → `#content-pipeline`.
- Done = Konan asks Slackbot "what's blocked in pipelines?" and gets an answer sourced from Pantheon MCP with citations.

**Phase 4 — Client surface**
- Slack Connect channels per client (read-only announcements first), `#client-notifications` to `#client-<name>`.
- Done = one client receives a notification in their own Slack, no Discord account needed.

---

## 8. Cost math — you almost certainly don't need the paid AI tier to start

**Slack bills human seats only. Bot/app users are free.** The guild's 14 members include 12 god bots; the real bill is Konan's seat(s), not 14. The earlier $210 figure assumed 14 humans — wrong. Corrected below.

| Plan | Per human seat/mo (annual) | What it actually unlocks | Verdict |
|---|---|---|---|
| **Free** | **$0** | Channels, threads, 90-day history (older hidden, >1yr deleted), **10-app cap**, 1:1 huddles only, Canvases/Lists read-only, no Workflow Builder, Slack Connect 1:1 only, basic AI + Slackbot trial | **Pilot here. $0.** |
| Pro | $7.25 | Unlimited history, unlimited apps, group huddles, Canvases/Lists editable, Workflow Builder, Slack Connect shared channels (→250 orgs). No Slackbot agent — summaries/huddle notes only | Buy only if shared channels / group huddles / >10 apps bite |
| Business+ | $15 | Adds Slackbot agent + Skills + Tasks + AI workflow steps (15 msgs/u/wk, 3 task runs/day) | Buy only if you want Slackbot-as-front-door or no-code approval flows |
| Enterprise+ | ~$45 (quote) | Uncapped Slackbot, channel-level AI exclusions, enterprise search | Only if client channels force it |

**What the paywall actually costs us, concretely:**
- **Free plan app cap = 10.** 12 god apps don't fit. Workaround if staying free: one Hermes app with `chat:write.customize` (posts per-god username/icon), or split gods across workspaces — loses per-god DM/interactivity identity. Pro removes the cap.
- **Group huddles are Pro-only.** Discord voice channel → Slack huddles needs Pro, else voice-brain stays on Discord.
- **Slack Connect shared channels are Pro-only.** Client-facing channels need Pro ($7.25/seat — trivial for 1–2 seats).
- **Workflow Builder + editable Canvases/Lists are Pro-only.** Block Kit approval cards still work on Free via our own apps.
- **Slackbot agent (and its MCP client) is the Business+ differentiator.** Our gods already are the AI; Slackbot only adds the personal front door. Skip it unless the pilot proves it matters.

**Cheapest viable stack:** Free workspace + Hermes router app (+ Marvin if Slack Code is wanted) + Free-plan Block Kit approvals → upgrade to Pro (1–2 seats, ~$7–15/mo) when shared channels/group huddles/app count bite → Business+ only if Slackbot proves itself. Trial terms: Slack's Business+ trial is time-limited (historically 14 days) but Free is free forever.

---

## 9. Open decisions for Konan

- **A. Full move** — build Slack as the primary workspace, Discord read-only. Biggest upside, 1–2 weeks of work; $0 on Free, ~$7–30/mo on Pro.
- **B. Parallel pilot** — run Phase 0–1 in a 3-channel pilot alongside Discord, judge after a week on real use (voice, digest, approvals). Low risk.
- **C. Slack as a tool, not a home** — keep Discord as home, connect Slack MCP server to Hermes and use Slack only where it's better (Slack Connect client channels, Slackbot for personal briefings). $0–$210/mo depending on plan.

*Recommendation: B → A. The pilot proves the two things that matter (Slackbot + MCP, and approval flows) before paying for 14 seats on a bet.*
