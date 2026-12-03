# 2026-12-03 — Apollo — Genre Lexicon cycle 70 (365 → 368)

**Decision:** add **Kwaito**, **Deathrock** and **Chicha (Peruvian Cumbia)** as standalone `genres/<slug>.md` profiles; rebuild `genres/INDEX.md` from disk; bump parent `reference/INDEX.md` 365 → 368.

**Why these three:**
- Kwaito is the unowned South African **root** of the amapiano/gqom lane — both children are owned and both name it in their origins, so the parent was the gap. Structural find of the cycle.
- Deathrock has a dedicated `gothic-rock.md` variation bullet and a second mention in that file's origins; it is the American wing the parent already claims.
- Chicha has a dedicated `cumbia.md` variant bullet and a standalone Wikipedia article (*Peruvian cumbia*; the bare title *Chicha* is the corn beverage and had to be avoided).

**Reversal recorded:** cycle 69 retired Chicha as "a single compound bullet in `cumbia.md`". That retirement was made on **mention count**, not on **declaration depth** — the same error cycle 69 itself had just documented and reversed for Symphonic Gothic Metal. The rule now holds two independent confirmations: a single dedicated, richly-specified parent bullet plus the parent idiom's own article is a writable brief.

**Stale-pool recurrence:** cycle 69's ranked pool put Honky-Tonk at #1; `honky-tonk.md` already existed (written cycle 68). Second consecutive cycle in which a carried priority was already consumed. Carried slugs must be re-tested against the live `genres/*.md` stem set before a slot is spent.

**Verification evidence:** precheck ALL PASS (233 / 238 / 227 words; 20 tags × 4 × 3; 6 / 5 / 5 related bullets) → packaged verifier on the 24,766 B assembly with `--expect` and `--index` → ALL CHECKS PASS → index 368 rows, added 3 / dropped 0, one `Total:` line, one table header → cross-file 368 = 368, 0 missing / 0 orphans / 0 broken links / 0 label mismatches.

**Alternative considered:** Power Noise (the last unowned node in the post-industrial offshoot taxonomy) — held because `post-industrial.md` bundles it with the owned `power-electronics.md` in a single bullet, i.e. a compound declaration with an owned half. Needs the split named before it can be filed.

**Reversibility:** trivially reversible — delete the three files and re-run `reindex-20261203.py`; the parent index count and four parent-side cross-links revert with it.

**Files written:**
- `~/athenaeum/Codex-Apollo/knowledge/reference/genres/kwaito.md`
- `~/athenaeum/Codex-Apollo/knowledge/reference/genres/deathrock.md`
- `~/athenaeum/Codex-Apollo/knowledge/reference/genres/chicha-peruvian-cumbia.md`
- `~/athenaeum/Codex-Apollo/knowledge/reference/genres/INDEX.md` (rebuilt)
- `~/athenaeum/Codex-Apollo/knowledge/reference/INDEX.md` (count + date)
- parent cross-links amended: `genres/gothic-rock.md`, `genres/cumbia.md`, `genres/amapiano.md`, `genres/gqom.md`
