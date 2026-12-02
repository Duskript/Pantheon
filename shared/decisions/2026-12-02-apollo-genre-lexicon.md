# 2026-12-02 — Apollo genre lexicon cycle 69 (decisions)

- **Contract confirmed unchanged:** curated profiles written direct to
  `knowledge/reference/genres/<slug>.md`; no staging `Genre-Lexicon.md`. The cron task text still names the
  retired monolith — the filesystem is the source of truth.
- **Files added (3):** `symphonic-gothic-metal.md` · `riot-grrrl.md` · `pluggnb.md`. 362 → 365 profiles.
- **Selection method:** the parent-promise scan is now saturated at its top (whole 3p-and-up tier is compound
  -slug, umbrella or parent-as-synonym artefacts), so the corpus-wide candidate probe decided the batch. All
  three have clean, dedicated parent bullets.
- **Method note for future cycles:** a carried priority can go stale in one cycle — cycle 67 ranked Roots Rock
  #1 and `roots-rock.md` already existed by the time this cycle ran. Test carried slugs against the live
  directory before spending a slot.
- **Decision reversal recorded:** cycle 68 retired Symphonic Gothic Metal on a 3-mention count; the declaring
  parent bullet is in fact a full dedicated variation profile. Retire candidates on declaration *quality*, not
  on mention frequency.
- **Tooling constraint (new):** concurrent large `write_file` calls exceed the transport limit under cron. Write
  one profile header at a time (~2 KB) and append sections with `patch` (~2–3 KB each).
- **Verification:** packaged verifier ALL CHECKS PASS on a 22,548 B assembly with `--index genres/INDEX.md`;
  index rebuilt 365 rows (+3/−0), single `Total:` line, single table-header row; cross-file 365 = 365.
- **Open items carried:** merge pass overdue on seven duplicate profile pairs (`bossa-nova`/`-2`,
  `grunge`/`-2`, `shoegaze`/`-2`, `synthwave`/`synthwave-and-retrowave`, `trip-hop`/`-2`,
  `krautrock`/`krautrock-and-kosmische`, `neo-soul`/`neo-soul-and-neon-soul`); `genres/vaporwave.md` still
  contains the mis-merged industrial block (owner: split-script maintainer, not Apollo).
- **No user-facing notification** — Konan's standing preference disables Apollo status notifications.
