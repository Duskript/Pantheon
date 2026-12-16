# Iris — Goldforge design system (2026-12-13, rev 02)

**What:** TheoForge's palette re-tokenised onto GoHighLevel's marketing architecture.
Named design system: **Goldforge**. Rev 02 moved the canvas from warm ink to **dark slate**
and added a full motion layer.

**Where:** `~/workspace/theoforge-v3/glh-style/`
- `DESIGN.md` — 30 colours / 16 type scales / 7 radii / 8 spacing / 15 components,
  `design.md lint` → **0 errors** (21 warnings: prose-only token refs + 3 known
  semi-transparent-fill contrast false positives).
- `index.html` — full landing page from spec tokens only, with the motion layer (verified
  at 1440 and 390: no horizontal overflow, 1 h1, no tap target < 44px).
- `tokens.css` / `tokens.tailwind.css` / `tokens.tailwind.json` — CLI exports.
- `README.md` — decision table, palette table, motion inventory, constraints.

**Live:** `https://pantheon-laptop.tail164759.ts.net/goldforge/` (tailnet only) — static
server bound to `127.0.0.1:8127`, exposed through
`tailscale serve --set-path /goldforge`. Not public, not relay-7, not `/next/`.

**Rev 02 palette:** canvas `#141922`, raise `#252C38`, raise-2 `#2B3341`, deep `#090C11`,
gold `#C8A87C`, parchment `#F5F4ED`, oxblood `#7A3030` (light track only — 1.7:1 on slate).

**Two load-bearing decisions:**
1. **Cool canvas, warm accent.** The temperature split is the depth engine. A large warm
   bloom over the slate turns the page brown and kills the slate read — ambient wash is
   cool-blue `rgb(94 116 150 / 11%)`. Warm light only small and behind objects.
2. **Tonal step is the depth lever.** Canvas → raise is a 21/24/28 RGB delta, measured in
   the render (card 37,44,56 / canvas 16,20,28 / shadow floor 12,14,21 / lit top edge
   45,54,68). A 3-4 point delta on a dark page reads as no card at all.

**Mapping kept from rev 01:** cyan `#1fb9e6` → gold `#C8A87C` (ink-on-gold 8.21:1,
gold-on-canvas 7.84:1); blue ramp → sand→gold→oxblood; Poppins 900 → Source Serif 4 @600;
10px buttons → 6px; cyan glow → gold glow. Green dropped entirely — growth folds into gold.

**Motion:** grain, scroll progress, 25 staggered reveals, stat counters, chart bar growth,
node pulse, hero aura drift, composite parallax, pointer-tracked card spotlight, button
sweep, nav glass. All gated on `prefers-reduced-motion` and verified — with reduced motion
on, 0 elements hidden, 0 bars collapsed. `html.js-anim` gates every hidden state so a JS
failure leaves the page visible.

**Deviations from the reference, deliberate:** featured pricing card is the **entry offer**
(stage one) not the middle tier — the assessment is the thing being sold; featuring the
middle would advertise a stage nobody can buy yet. Eyebrows on the light track are oxblood
`#7A3030`, never gold-deep (3.0:1 at 12px).

**Not deployed to production.** No Caddy change, no rsync, live homepage untouched, so no
snapshot was required.

**Open:** inline lead-capture form (GoHighLevel's signature above-the-fold pattern) unbuilt
— needs a real endpoint, i.e. a Marvin wireup, not a design decision.
