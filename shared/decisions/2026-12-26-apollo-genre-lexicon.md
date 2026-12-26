# 2026-12-26 — Apollo genre-lexicon cycle 93

**Decision:** add three prose-parenthood root profiles to
`~/athenaeum/Codex-Apollo/knowledge/reference/genres/` — Jùjú, Musique Concrète, Turntablism
(434 → 437 files).

**Why these three:** the parent-promise scan's top tier is permanently the compound-slug /
parent-as-synonym artefact class (americana 6p, blackgaze 6p, gothic-americana 6p, chicago-house 5p,
dark-folk 5p, indie-pop 5p), and a fresh 237-name probe (158 absent) produced no new signal — the
high scorers (Swing, Breakbeat, Bubblegum, Chicago house, Juke) are owned or utility matches. These
three were the pool's strongest remaining signals and each is the root named in other profiles'
Key Influence/Origins prose with no Related bullet: Musique Concrète 8 files / 9 refs
(`post-industrial.md` names "Pierre Schaeffer's musique concrète and the tape-music tradition" as
the family root), Turntablism 7 files / 7 refs (`hip-hop.md` "turntablism and scratching as a lead
instrument"), Jùjú 2 files / 4 refs (`afrobeat.md` Description + Key Influence "fuji and jùjú").

**Alternatives considered:** Brill Building (held — `girl-group.md` already owns the scene with a
dedicated "Brill Building Pop (the writer's wing)" bullet); Fuji (4f/5r but only 2 true refs — 8.5 KB
article, left pooled); Space disco (4f/8r, but Wikipedia only carries a ~1.5 KB section inside Italo
disco §Space disco — section redirect, fileable, left pooled); Rock opera (5f/5r, a form rather than
a sonic genre); Liquid funk / Goa trance / Orchestral pop / Latin soul all owned or previously held.

**Evidence:** Wikipedia action API extracts, one title per request — Jùjú music 18,514 chars,
Musique concrète 40,027, Turntablism 34,936.

**Verification:** precheck ALL PASS; packaged verifier ALL CHECKS PASS on the 23,101 B assembly
(`--expect "Jùjú,Musique Concrète,Turntablism" --index genres/INDEX.md`); index rebuilt from disk
(437 rows, +3 / -0, one Total:, one table header, 0 stale KB, 0 broken links across 2,447 refs);
parent `reference/INDEX.md` 434 → 437, date 2026-12-26.

**Reversibility:** high — new files self-contained and deletable; index regenerates from disk;
parent amendments revert from `.bak-20261226-071227` copies (six parents + both indexes).

**Rollback:**
- delete `genres/juju.md`, `genres/musique-concrete.md`, `genres/turntablism.md`
- `cp genres/INDEX.md.bak-20261226-071227 genres/INDEX.md`
- restore the six parents from their `.bak-20261226-071227` files and
  `cp reference/INDEX.md.bak-20261226-071227 reference/INDEX.md`
- re-run `python3 tools/reindex` if it exists; otherwise the rebuild script is at
  `~/.hermes/profiles/apollo/cache/scratch/rebuild-index-20261226.py`
