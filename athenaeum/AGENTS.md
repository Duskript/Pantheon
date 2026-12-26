# AGENTS.md — Athenaeum Session Compiler Spec

> This is the "compiler specification" for the session compilation pipeline.
> It tells the LLM how to compile raw gateway conversations into permanent,
> searchable knowledge in the Athenaeum knowledge graph.
>
> Adapted from the claude-memory-compiler pattern (coleam00/claude-memory-compiler).

## Architecture

```
gateway sessions (JSON/SQLite)  = source code  (raw conversation material)
LLM                             = compiler     (extracts and organizes knowledge)
Athenaeum codices               = executable   (structured, queryable knowledge base)
Hades nightly                   = build system (orchestrates compilation)
```

## Layer 1: Raw Sessions (Gateway)

Source files at `~/.hermes/sessions/*.json` and `~/.hermes/state.db`.
These are **immutable sources** — append-only, never edited after the fact.
Once compiled, they can be archived/deleted.

### Session File Format

Each gateway session JSON contains:
- `session_id`: unique identifier (e.g., `20260512_191910_1bf0679d`)
- `model`: LLM model used
- `platform`: "telegram", "discord", "webui", "cli"
- `messages`: array of OpenAI-format conversation messages
- `system_prompt`: the system prompt used
- `session_start` / `last_updated`: timestamps

## Layer 2: Transcripts in Athenaeum (Cleaned Source)

After domain classification, each session is written as a cleaned markdown
transcript in the appropriate Codex's sessions/ directory:

```
Codex-{domain}/
├── sessions/
│   ├── INDEX.md              # Master catalog of all session transcripts
│   ├── 20260512_191910_1bf0679d.md
│   ├── 20260513_083021_abc12345.md
│   └── ...
│   dist/
│   └── compiled/              (see Layer 3)
```

### Transcript Format

```markdown
---
session_id: "20260512_191910_1bf0679d"
compiled_at: "2026-05-14T03:00:00Z"
source: "gateway:telegram"
model: "deepseek-v4-flash"
platform: "telegram"
duration_minutes: 45
message_count: 127
token_estimate: 85000
---

# Session: 2026-05-12 — Title

**User:** Cyber
**Platform:** Telegram DM
**Date:** 2026-05-12T19:19:10Z — 2026-05-12T20:04:10Z

## Exchange 1: [Topic]

**User:** [message content — cleaned, no base64 images]
**Assistant:** [response content — with reasoning if present]

## Exchange 2: [Topic]

...
```

## Layer 3: Compiled Knowledge (LLM-Owned)

The LLM owns this directory entirely. Humans read it but rarely edit it directly.

```
Codex-{domain}/
└── distilled/
    ├── INDEX.md              # Master catalog — every article with one-line summary
    ├── compilation-log.md    # Append-only chronological build log
    ├── concepts/             # Atomic knowledge articles
    ├── connections/          # Cross-cutting insights linking 2+ concepts
    └── qa/                   # Filed query answers (compounding knowledge)
```

### INDEX.md Format

```markdown
# Distilled Knowledge Index — Codex-{domain}

| Article | Type | Summary | Compiled From | Updated |
|---------|------|---------|---------------|---------|
| [[concepts/sqlite-wal-mode]] | concept | WAL mode trade-offs on NFS | 20260512_191910_1bf0679d | 2026-05-14 |
| [[connections/memory-and-persistence]] | connection | How session persistence relates to memory providers | 20260512_191910_1bf0679d, 20260513_083021_abc12345 | 2026-05-14 |
| [[qa/how-to-prune-session-data]] | qa | Safe pruning conditions | 20260513_083021_abc12345 | 2026-05-14 |
```

### concept/ Article Format

```markdown
---
title: "SQLite WAL Mode on NFS"
aliases: [wal-nfs, sqlite-locking-protocol]
tags: [database, sqlite, filesystem, nfs]
sources:
  - "Codex-Forge/sessions/20260512_191910_1bf0679d.md"
created: 2026-05-14
updated: 2026-05-14
---

# SQLite WAL Mode on NFS

[2-4 sentence core explanation]

## Key Points

- WAL mode requires shared-memory (mmap) and fcntl byte-range locks
- These don't work on NFS/SMB/CIFS — raises SQLITE_PROTOCOL
- Fallback to journal_mode=DELETE on detected incompatible filesystems

## Details

[Deeper explanation, encyclopedia-style paragraphs]

## Related Concepts

- [[concepts/sqlite-journal-modes]] - Comparison of WAL vs DELETE vs TRUNCATE
- [[concepts/hermes-state-db]] - How Hermes uses SQLite

## Sources

- [[Codex-Forge/sessions/20260512_191910_1bf0679d.md]] - Debugging session
```

### connections/ Article Format

```markdown
---
title: "Connection: Memory Providers and Session Persistence"
connects:
  - "concepts/session-persistence"
  - "concepts/memory-providers"
sources:
  - "Codex-Pantheon/sessions/20260513_083021_abc12345.md"
created: 2026-05-14
updated: 2026-05-14
---

# Connection: Memory Providers and Session Persistence

## The Connection

[What links these concepts — the non-obvious relationship]

## Key Insight

Session persistence (SQLite) and memory providers (Honcho, Mem0) serve
different roles: persistence is for transaction safety, memory is for
cross-session context. They're complementary, not alternatives.

## Evidence

- Session persistence writes happen on every turn
- Memory provider on_session_end fires on session expiry
- Both must be satisfied before pruning is safe

## Related Concepts

- [[concepts/session-persistence]]
- [[concepts/memory-providers]]
```

### qa/ Article Format

```markdown
---
title: "Q: How to Safely Prune Session Data"
question: "What conditions must be met before pruning session data from memory and disk?"
consulted:
  - "concepts/session-compilation-pipeline"
  - "concepts/memory-pruning-safety"
filed: 2026-05-14
---

# Q: How to Safely Prune Session Data

## Answer

Session data can be pruned from memory AND disk only when:

1. The session has been compiled into the Athenaeum
2. A compiled flag is set in state.db
3. The compiled knowledge articles are verified to exist
4. No active conversation is using the session

The compilation pipeline (Hades nightly) must run before any pruning.

## Sources Consulted

- [[concepts/session-compilation-pipeline]] - Pipeline architecture
- [[concepts/memory-pruning-safety]] - Safety conditions

## Follow-Up Questions

- What if compilation fails? → Keep data, retry next cycle
- Can I prune without compilation? → No — this causes data loss
```

## Core Compilation Operation

### 1. Compile (session → distilled/)

For each un-compiled session:

1. Load the session transcript (from state.db or JSON)
2. Read the target Codex's `distilled/INDEX.md` to understand current knowledge state
3. Read existing concept articles that may need updating
4. For each distinct piece of knowledge found in the session:
   - If an existing concept covers this topic: UPDATE it with new info, add session as source
   - If new topic: CREATE new `concepts/` article
5. If the session reveals a non-obvious connection between 2+ existing concepts: CREATE a `connections/` article
6. If significant Q&A was exchanged: CREATE a `qa/` article
7. UPDATE `distilled/INDEX.md` with new/modified entries
8. APPEND to `distilled/compilation-log.md`

**Important guidelines:**
- A single session typically produces 1-5 knowledge articles
- Prefer updating existing articles over creating near-duplicates
- Use `[[Codex-{domain}/distilled/concepts/article-name]]` style wikilinks
- Write in encyclopedia style — factual, concise, self-contained
- Every article must have YAML frontmatter
- Every article must link back to its source session(s)

### 2. Classify (session → Codex domain)

Before compilation, classify which Codex the session belongs to:

| If session primarily contains... | Target Codex |
|---|---|
| Code, architecture, technical discussions | Codex-Forge |
| System configuration, gateway, Pantheon internals | Codex-Pantheon |
| Music, lyrics, songcraft | Codex-SKC |
| Health, medical research | Codex-Asclepius |
| Fiction, worldbuilding, narrative | Codex-Fiction |
| User profile, personal context | Codex-User |
| Work, IT helpdesk, professional | Codex-Work |
| Infrastructure, homelab, Proxmox | Codex-Infrastructure |
| General chat, uncategorized | Codex-General |

### 3. Lint (Health Checks)

Run periodically (part of Hades health checks):

1. **Broken wikilinks** — links pointing to non-existent articles
2. **Orphan pages** — articles with zero inbound links
3. **Un-compiled sessions** — sessions in gateway not yet compiled
4. **Stale articles** — source session modified since compilation
5. **Missing backlinks** — A links to B but B doesn't link back
6. **Sparse articles** — below 200 words, likely incomplete

Items 1, 2 and 5 are answered by the link layer: `scripts/link-index.py` builds
`~/.hermes/pantheon/athenaeum-links.db` from every `[[wikilink]]` and relative
markdown link in the tree, and the MCP tools `athenaeum_links`,
`athenaeum_backlinks`, `athenaeum_dangling` and `athenaeum_orphans` query it.
`scripts/index-rebuild.py` keeps the maps current by refreshing a generated
block between `<!-- AUTO-INDEX:START -->` and `<!-- AUTO-INDEX:END -->` in the
root and per-Codex INDEX.md files.

## Scratch & Temp Files

Temporary work goes in `~/athenaeum/tmp/` — never loose at the Athenaeum root and
never left inside a Codex. It is not permanent knowledge: the daily cron job
`athenaeum-tmp-cleanup.py` (03:40 America/Boise) deletes anything there older
than 7 days, plus top-level `tmp_*` entries, `__pycache__` dirs and
`reports/**/.run-*` scratch older than 14 days. If a file matters, it belongs in
a Codex with an INDEX entry before the week is out.
