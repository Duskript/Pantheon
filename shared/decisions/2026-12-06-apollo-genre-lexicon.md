# 2026-12-06 — Apollo — Genre Lexicon cycle 73 (374 → 377)

**Decision:** three new genre profiles written direct to `genres/<slug>.md`; no staging monolith.

## What was written

| Genre | File | Index row | Bytes |
|---|---|---|---|
| Folk Rock | `genres/folk-rock.md` | #138 | 9,610 |
| Neoclassical Metal | `genres/neoclassical-metal.md` | #242 | 9,765 |
| Trailer Music / Cinematic Orchestral | `genres/trailer-music.md` | #362 | 9,019 |

`genres/INDEX.md` rebuilt from disk → 377 rows, added 3 / dropped 0, one `Total:` line, one table header.
Parent `reference/INDEX.md` 374 → 377, date → 2026-12-06.

## Why these three

1. **The carried pool re-tested clean for the first time in four cycles.** All five cycle-72 entries were still unowned, so the batch came off the pool, trimmed to the three most lane-distinct rather than re-probed from scratch. This is the first cycle since 2026-12-02 where no carried item had gone stale — the mandatory stem re-test still ran first.
2. **Folk Rock resolves the corpus's only broken link.** Cycle 72 found `country-rock.md` → `folk-rock.md` dangling across 374 files and deliberately left it so the profile that owns the name would resolve it. It did. Whole-corpus link check now reads **0 broken links / 377 files**. That closes the practice of leaving one deliberate dangling ref as next-cycle pool #1 — with the corpus at 377 files it is no longer cheap to keep a known-broken ref in place.
3. **Neoclassical Metal needed a file for a *collision* reason, not a coverage reason.** The single declaring bullet in `speed-metal.md` is a full brief, and Wikipedia has the theory and the roster — but the operational argument is that the library's only `neoclassical` file was `neoclassical-darkwave.md`, a gothic chamber genre with no metal and no shred. Any Suno prompt asking for neoclassical metal would land on the wrong neighbour by filename alone.
4. **Trailer Music is exclusion-tag-only in ~20 profiles and declared once.** `orchestral trailer` / `cinematic trailer drums` appear as exclusions across chamber pop, chiptune, dark folk, death metal, electro-industrial, glam rock, heartland rock, drone music, dungeon synth, deep house, gnawa, flamenco, fado and breakbeat, plus a dedicated `cinematic-trip-hop.md` bullet. The library owned the production-music system (`library-music.md`) and four symphonic-metal files but no orchestral-cinematic profile.

## Parent-side cross-links (5, none blocked)

- `country-rock.md` — existing Folk Rock bullet amended → `See folk-rock.md.` (the line that carried the dangling ref)
- `speed-metal.md` — existing Neoclassical Metal (the shred wing) bullet amended → `See neoclassical-metal.md.`
- `cinematic-trip-hop.md` — existing Trailer Music / Epic Score Crossover bullet amended → `See trailer-music.md.`
- `folk-and-contemporary-folk.md` — new 6th Related bullet (file sat at 5)
- `library-music.md` — new 6th Related bullet (file sat at 5)

`power-metal.md` was checked and carries no neoclassical mention, so no parent link was invented for it. No blocked writes: `genres/soul.md` was not touched this cycle, so the protected-basename guard (27th consecutive cycle of existence, unexercised) did not fire.

## Verification

- Precheck: descriptions **233 / 250 / 233** words; 20 tags × 4 categories × 3 profiles, all internally unique; 20 unique Primary Moods and 10 unique Key Textures each; 5 related bullets each; no `(cont.)` markers, no duplicate labels, no escaped quotes.
- Assembled **28,570 B** temp monolith (3 separators = 1 + 2, clean EOF) and ran the packaged verifier with `--expect` and `--index genres/INDEX.md` → **ALL CHECKS PASS**.
- Whole-corpus link check (377 files): **0 broken links**; escaped-quote scan 0; related-bullet cap only exceeded by the 14 pre-existing umbrella files (jazz, metal, hip-hop, techno, house, trance, grunge, chanson, doomgaze, grindcore, new-romantic, progressive-rock, psychedelic-rock, rage) — neither file edited this cycle among them.

## Held with evidence

- **Street Punk / UK82** — ancestry prose only, fourth carry. Pool #1 next cycle; take it on the carried-more-than-twice rule rather than carrying it a fifth time.
- **Gothabilly** — pool #2, unchanged.
- **Chamber Folk** — retired twice on a zero-hit probe; do not resurrect without a declaring bullet.
- **Celtic Rock** and **Folk Metal** — newly pooled. Both are named inside this cycle's own `folk-rock.md` (Celtic Rock as a variation bullet, Folk Metal via the Wikipedia lineage) and neither has a file. Re-test the stems before spending a slot.

## Note on the cron prompt

The job text still instructs appending to a staging `Genre-Lexicon.md` and lists a nonexistent skill `stylish-style-maker`. Both remain stale; the directory convention (`genres/<slug>.md`) is correct and was followed. This is now the 27th+ cycle on the same stale text.

**Notification:** skipped per Konan's standing preference.
