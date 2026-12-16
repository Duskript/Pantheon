# Ichor Memory Provider

Unified memory provider for Hermes Agent — merges pantheon-shared-facts and Ichor into one plugin.

## Capabilities

- **Tiered prefetch**: T0 (cache) → T1 (FTS5 keyword) → T2 (ChromaDB semantic) → T3 (Graph walk) → T4 (LLM synthesis)
- **Tier A extraction**: Zero-LLM regex extraction of decisions, commitments, facts, preferences, etc.
- **Shared-facts absorption**: Decision extraction on compression, memory write mirroring, context injection
- **Delegation capture**: Cross-god observation capture
- **Session-end extraction**: Bulk Tier A pass on full session history

## Lifecycle

| Hook | Purpose |
|------|---------|
| `initialize()` | Per-session state setup |
| `prefetch()` | Tiered retrieval before each turn |
| `sync_turn()` | Tier A extraction after each turn |
| `on_turn_start()` | Cadence counters, cache flushing |
| `on_pre_compress()` | Decision extraction + Tier A on compressed messages |
| `on_memory_write()` | Mirror memory tool writes to ichor_events |
| `on_delegation()` | Capture subagent task+result |
| `on_session_end()` | Bulk Tier A extraction |
| `system_prompt_block()` | Inject shared context decisions |

## Config

```yaml
memory:
  provider: ichor
  ichor:
    cadence:
      full_recall: 3    # Turns between full (T2+T3+T4) recalls
      synthesis: 10     # Turns between LLM synthesis passes
```
