# Is there an open-source Slack? — landscape, checked 2026-12-15

**For:** Pantheon / Konan · **By:** Hermes
**Method:** GitHub API sweep 2026-12-15 (5 framings: `slack alternative`, `self-hosted team chat`, `chat server discord`, `mattermost plugin agents`, `topic:slack-alternative` — 290 / 328 / 1,586 / 3 / 88 hits), metadata pinned for 13 repos, README + LICENSE of 8 candidates read this session; Slack/Mattermost/Zulip pricing from Sep–Nov 2026 pages. Stars and dates age — they were pulled 2026-12-15.

---

## Short answer

**Adopt — yes, three legitimate ones, and one uncanny wildcard.**

- **Mattermost** is the real Slack replacement: channels, threads, calls, playbooks (approval workflows), and **an MIT-licensed free Team Edition** (≤250 users) plus an **Apache-2.0 Agents plugin with a built-in MCP server**. Critically, **Hermes already ships a Mattermost platform adapter** (`plugins/platforms/mattermost`, REST v4 + WebSocket, threads, files, slash commands, 340-line setup doc). This is the lowest-friction move by a mile.
- **Zulip** is the purist pick: **Apache-2.0, every feature free, no user cap, no history cap** — topic-based threading fits Pantheon's per-pipeline model like a glove. Cost: no voice/video (link-out to Jitsi/Nextcloud Talk), mobile push >10 users needs paid Basic (~$3.50/user), and **Hermes has no Zulip adapter** (needs a webhook bridge).
- **agentes.chat** is Pantheon's thesis in open source (AGPL-3.0): a self-hosted Slack alternative where **AI agents are workspace members** with roles, owners, budgets, MCP connectors, `SKILL.md` skills, routines (schedule/event), memory, approvals-as-cards, tasks, wiki, agent computer + browser. But it was **created 2026-11-09 — 5 weeks old**, 689 open issues, single commercial vendor. Genuinely exciting, genuinely unproven.
- Do **not** forget: **Discord already does free channels/threads/voice/bots.** The only Slack features Discord doesn't give us are shared client channels (Slack Connect), canvas/docs, and a cleaner "work" presentation.

---

## The jobs Slack does for Pantheon (decompose)

**Delivery jobs (what people see)**
1. Channels + threads as the shared message bus
2. Per-god bot identities (posting, DMs)
3. Interactive approvals (Send / Rework / Discard), with audit trail
4. Pipeline state (Lists / status)
5. Living docs (Canvas: digest, god briefs, specs)
6. Voice (huddles)
7. Client-facing channels (Slack Connect)
8. AI front door (Slackbot, Skills, Tasks, MCP client)

**Money/contract jobs (why Slack charges)**
- Per-seat licensing, managed hosting, the Slackbot model/runtime, Agent Exchange, compliance/enterprise search.

**For Pantheon, the money column is irrelevant**: our gods are the AI (Ichor + Pantheon MCP + Hermes sessions), and we prefer self-hosted. We need items 1–6 from a chat app; item 8 is Slack's moat and we already built our own.

---

## What's actually out there (with the numbers)

| Project | Stars / license / last push | What it is | Free-tier catch |
|---|---|---|---|
| **mattermost/mattermost** | 39,862★ · source AGPL-3.0 / compiled Team Edition MIT · pushed 2026-12-16 | Closest Slack drop-in: channels, threads, DMs, files, WebRTC calls, Playbooks (99★ Apache-2.0, checklists + approvals) | v11 reorg: Team Edition ≤250 users, no SSO; default free **Entry** edition shows only last **10,000 messages**; Agents-plugin write tools gated to Enterprise+. ~2 GB RAM + Postgres |
| **mattermost/mattermost-plugin-agents** | 258★ · Apache-2.0 · pushed 2026-12-15 | AI agents in DMs/channels/Agents pane; bring-your-own LLM incl. local; **built-in MCP server** (`/plugins/mattermost-ai/mcp-server/mcp`, OAuth/PAT, 100+ tools); remote MCP servers with per-user OAuth | Some agent features / write tools need paid Professional/Enterprise — verify before relying on it |
| **zulip/zulip** | 26,451★ · Apache-2.0 · pushed 2026-12-16 | Streams + topics (every conversation gets its own thread), outstanding search, self-host Ubuntu/Docker | No user/history cap; mobile push free for 10 users (paid Basic ~$3.50/user beyond); **no voice** (links out); ~4 GB RAM |
| **RocketChat/Rocket.Chat** | 46,587★ · MIT core + `ee/` proprietary · pushed 2026-12-16 | Omnichannel chat/voice/federation; MIT core, air-gapped | "Governed AI" is a paid add-on with MCP; Starter ≤50 users; MongoDB; 4,641 open issues; heavy |
| **stoatchat/stoatchat** (formerly Revolt) | 3,522★ · AGPL-3.0 (LICENSE verified) · pushed 2026-12-15 | Rust Discord-like backend with voice; single docker compose | Small ecosystem, no Slack-style workflows; it's a Discord replacement, not a Slack one |
| **element-hq/synapse** (Matrix) | 4,883★ · AGPL-3.0 · pushed 2026-12-15 | Federated, E2EE-by-default chat; Element apps; bridges to Slack/Discord; Hermes has a native Matrix adapter | Heaviest ops (dedicated Postgres, media repo, federation setup), E2EE key management; voice via Element Call |
| **agentes-chat/agentes-chat** | 2,339★ · AGPL-3.0 · created **2026-11-09**, pushed 2026-12-16 | Agents are workspace members: role/owner/budget, MCP connectors, SKILL.md skills, routines, memory, approvals cards, wiki, tasks, agent computer + browser; Docker Compose + Postgres, Tailscale installer | 5 weeks old; 689 open issues; one vendor; AGPL + CLA + attribution in About screen; no Hermes adapter yet (MCP + webhooks possible) |
| **frappe/raven** | 884★ · AGPL-3.0 · pushed 2026-12-15 | Chat inside Frappe/ERPNext with no-code AI agents on ERP data | **ERPNext v16.28.0 is already running on this host** (docker ps) — lowest-friction experiment, but it ties chat to ERPNext |
| **macro-inc/macro** | 7,036★ · AGPL-3.0 · created 2025-11 | Unified workspace: email, chat, docs, tasks, agents, calls, CRM, shared AI memory (Rust) | SaaS-first (macro.com); self-host unclear; young |
| **hcengineering/platform** (Huly) | 28,346★ · EPL-2.0 · pushed 2026-11-09 | All-in-one (Linear/Jira/Slack/Notion alternative) | Heavy, all-or-nothing; not a drop-in Slack |
| **TryQuiet/quiet** | 2,675★ · GPL-3.0 · pushed 2026-12-07 | P2P chat over Tor + IPFS | Niche; mobile/desktop only, no server UX |

**Filtered out:** Linen (last push 2024-12 → effectively dead), several 2026 "Slack alternatives" with <1k stars and no releases (tutorial-tier), colanode (local-first, 5.2k but pushed Apr 2026 — quiet).

---

## The part that can't be open source

- **Slack's agent runtime and directory** (Slackbot's model, Skills/Tasks polish, Agent Exchange) is closed — no OSS project matches that surface polish in Dec 2026. Closest: Mattermost Agents plugin (open, self-hostable, bring-your-own-model) and agentes.chat (open, agent-members native).
- **Slack Connect**: cross-org federated channels without accounts. OSS equivalents: Mattermost **Guest accounts** (free-ish, self-hosted) or Rocket.Chat omnichannel / Matrix federation. Not identical; plan around it.
- **Slack's compliance/compliance-grade exports** — Rocket.Chat/Mattermost Enterprise cover this; we don't need it.
- **For Pantheon the real moat is Ichor + Pantheon MCP**, not the chat app. Whatever chat we pick is a surface. That's liberating: pick the cheapest surface that fits our adapters.

---

## What I'd actually do — the hybrid, not a migration

**Keep Discord as-is today; don't pay Slack; stand up Mattermost as the parallel "work" workspace.** Effort: a weekend. It reuses everything:

1. **Host Mattermost** via Docker Compose + Postgres on the VPS (~2 GB RAM; watch headroom — the current box is at 7/11 GB used). Download the **MIT Team Edition** binary (not the Entry edition) so there's no 10,000-message cap.
2. **Wire Hermes** using the existing adapter (`plugins/platforms/mattermost`, `MATTERMOST_*` env, bot account token, `MATTERMOST_REPLY_MODE=thread`). One bot per god or one Hermes bot using per-god override — same choice as Discord.
3. **Mirror the 27-channel Discord skeleton**: `#god-*`, `#content-pipeline`, `#email-drafts` (Block Kit doesn't exist — Mattermost attachments/actions do), `#handoffs`, `#general`, `#notifications`.
4. **Approvals** = Mattermost **Playbooks** (Apache-2.0 plugin: checklists + automation) — free, self-hosted, audit trail. Or plain interactive attachment buttons from Hermes.
5. **Optional AI**: install **mattermost-plugin-agents**, point it at our local llama-server / OpenRouter, enable its built-in MCP server so Mattermost's agents pane and external Claude/Codex can reach Pantheon MCP.
6. **Zulip** if we'd rather have topic threading than calls — but budget a small Hermes webhook bridge (no adapter) and keep Discord for voice.
7. **Watch agentes.chat** — revisit in ~3 months. If it survives its first year, it is literally Pantheon-in-a-chat-app and could become the surface.

Cost: $0 software. Hosting: existing VPS (or a $6–12/mo 2GB droplet). Slack: $0.

---

## Options (pick one word)

- **A. Mattermost weekend (recommended)** — MIT Team Edition on the VPS, Hermes adapter wired, Discord skeleton mirrored, Playbooks for approvals. $0 seats, no Slack bill.
- **B. Zulip weekend (purist)** — Apache-2.0, no caps, topic threading; needs a Hermes bridge and loses voice (keep Discord voice).
- **C. Don't move — stay on Discord** — it's free, it has voice, and it already works; only add a Slack-style tool if a specific Slack-only job (client channels) becomes a real need.

---

## Verification notes

- Every repo above has a `pushed_at` and license read from GitHub API/LICENCE file in this session (mattermost LICENSE.txt → "compiled versions … under an MIT LICENSE"; Rocket.Chat LICENSE → MIT core + `ee/` proprietary; Stoat LICENSE → AGPL-3.0).
- Mattermost adapter existence verified on disk: `~/pantheon/hermes-agent/plugins/platforms/mattermost/{adapter.py,plugin.yaml}` + `website/docs/user-guide/messaging/mattermost.md`.
- Local host check: ERPNext v16.28.0 + Twenty + Firecrawl + Vaultwarden already on Docker; 11 GB RAM total, 4 GB available, 4 vCPU, 630 GB free disk.
- Non-code dependency: Slack Connect-style cross-org channels — no OSS equivalent without guest accounts/federation.
