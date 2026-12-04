# Decision — Genre Lexicon cycle 71 (2026-12-04)

**Executor:** Apollo (cron). **Status:** Complete. **Write target:** `genres/<slug>.md` per-entry files
(the staging `Genre-Lexicon.md` is retired; the cron prompt still names it — 36th cycle).
**Coverage:** 368 → **371** genre files.

## Batch

- **Celtic Traditional** (`genres/celtic-traditional.md`, #52)
- **Horror Punk** (`genres/horror-punk.md`, #180)
- **Huayno** (`genres/huayno.md`, #182)

## Decisions recorded

1. **Horror Punk reverses cycle 70's retirement.** Cycle 70 wrote it off as "ancestry line only". Both
   declaring profiles carry a *dedicated* `Related Sub-genres` bullet — `psychobilly.md` "**Horror Punk (the
   American cousin):** The Misfits-and-Danzig lineage…" and `deathrock.md` "**Horror Punk:** The other American
   cousin…". Two independent parents, no file: unowned. This is the third occurrence of the 2026-12-02
   "retire on declaration quality, not mention count" pitfall, and the first on a *line* judgement rather than
   a raw hit count — the rule now covers both.

2. **Tag usage is not ownership — Celtic Traditional.** 18 files / 24 mentions, the largest genuine unowned
   signal of the cycle, and not one of them a `Related Sub-genres` claim: every hit is a **texture tag**
   (`celtic harp` in `new-age.md`'s Instrumentation Tags, "celtic harp and flute" in
   `symphonic-gothic-metal.md`'s Atmospheric Layers). The 2026-10-03 tag-usage rule applied. The library owned
   `nordic-folk`, `klezmer`, `bulgarian-choral-folk`, `old-time` and `bluegrass` — every Celtic-adjacent lane
   except the repertoire itself.

3. **Boom Bap rejected as parent-as-synonym at the probe's top score.** 13 files / 21 hits, the cycle's
   largest raw signal, and an obvious-looking hole in a fifteen-file rap shelf. But `hip-hop.md`'s **header is
   `# Hip Hop (Boom Bap & Golden Age)`** and it carries a "Boom Bap (purist form)" variation bullet, while
   `jazz-rap.md` cross-links it as "the rhythmic foundation jazz rap borrows wholesale". Fully owned. Recorded
   because it is the cleanest demonstration yet that raw probe count is worthless without reading the
   declaring line — the corpus's biggest unowned-looking number belonged to an owned genre.

4. **No parent-side cross-link invented for Celtic.** The two other new profiles took amendments to existing
   bullets (`psychobilly.md`, `deathrock.md`, `chicha-peruvian-cumbia.md` → `See <slug>.md.`). Celtic has no
   declaring parent anywhere in the corpus, so there was no bullet to amend; none was created rather than
   back-fit a false relationship. This is the correct behaviour for a tag-usage-sourced gap.

## Verification

- Precheck ALL PASS — descriptions **242 / 243 / 243** words (house cluster 220–245); 20 tags × 4 categories ×
  3 profiles; 5 related bullets each; no duplicate moods, textures or tags; every bullet ends in a period; no
  stray `(cont.)` / `(note)` labels.
- Assembled `cache/scratch/assembly-20261204.md` (23,188 B, 3 separators, no trailing separator) → packaged
  `verify-genre-lexicon.py --expect "Horror Punk,Celtic Traditional,Huayno" --index genres/INDEX.md`
  → **ALL CHECKS PASS** (incl. "parent index names every live profile" and the artifact scan).
- `genres/INDEX.md` rebuilt from disk → **371 rows, added 3 / dropped 0**, single `Total: 371 genre files
  (3398 KB)` line, exactly one table-header row. Measured placements **#52 Celtic Traditional · #180 Horror
  Punk · #182 Huayno**.
- Cross-file **371 = 371**; 0 missing / 0 orphans / 0 broken links / 0 label mismatches; numbering contiguous;
  casefold order intact.
- Parent `reference/INDEX.md` 368 → 371, date → 2026-12-04.

## Standing items

- `genres/soul.md` remains unwritable from an unattended run (protected-basename guard matches `SOUL.md`) —
  27th cycle, not exercised this cycle. Fix: match `SOUL.md` exactly.
- Cron job prompt still names the retired `Genre-Lexicon.md` and still lists the nonexistent skill
  `stylish-style-maker` (skipped with a notice each run).
- Duplicate pairs awaiting a merge pass: `bossa-nova`/`-2`, `grunge`/`-2`, `shoegaze`/`-2`, `trip-hop`/`-2`.
- `genres/vaporwave.md` still carries a mis-merged industrial block (flagged 2026-09-29).

## Next-cycle pool

Cinematic Orchestral / Trailer Music → Power Noise (name the `power-electronics.md` split) → Street Punk / UK82
→ Gothabilly → Afrobeat (Fela; still confusable with owned `afrobeats.md`).
