---
name: frame-md-bridge
description: Convert a DESIGN.md brand spec into HyperFrames frame.md.
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [design, hyperframes, frame.md, DESIGN.md, brand, tokens, video, creative]
    related_skills: [html-video-production, design-md, awesome-design-md, hyperframes, hyperframes-creative]
---

# frame.md bridge (DESIGN.md → video)

HyperFrames reads a **frame-scale design spec** before authoring any scene: the first of
`frame.md` → `design.md` → `DESIGN.md` at the project root wins, and its YAML frontmatter
(`colors`, `typography`, `spacing`, `components`) is **normative** — hex, families and weights are
quoted verbatim, never rounded or invented. `frame.md` is the *video-first companion* to a web
`DESIGN.md`: same file format, but the unit is the frame (1920×1080) and layout numbers are
rescaled for a screen that is watched, not scrolled.

This skill converts an existing `DESIGN.md` (Google design.md spec) into a ready `frame.md`.

## When to use

- A HyperFrames project should inherit a brand that already has a `DESIGN.md` (TheoForge, a client
  site, Pantheon webui, any of `awesome-design-md/design-md/*`).
- A video comes out looking generic (Inter + blue gradient) because no design spec sits at the
  project root — put a `frame.md` there first.
- A brand's `DESIGN.md` changes and its `frame.md` must be regenerated.

Not this: authoring a brand from scratch (use `design-md`), picking a look with no brand (use a
frame preset in `hyperframes/assets/frame-presets/`), or motion direction (use
`hyperframes-creative` / `hyperframes-animation`).

## Run it

```bash
python3 ~/.hermes/skills/creative/frame-md-bridge/scripts/design_to_frame.py \
  /path/to/DESIGN.md                 # writes frame.md next to it (frame.md wins over DESIGN.md)
# options: -o out.md  --scale 1.9  --width 1920  --name "Brand — Frame"
```

Then move/copy the `frame.md` into the HyperFrames project root and let the look contract do the rest:

```bash
cd ~/projects/personal/<project> && hyperframes check     # frame.md is read by the author + lint
```

## What the converter does (and why)

| Source (web) | frame.md (video) | Rule |
|---|---|---|
| `colors` | `colors` — copied verbatim | Brand atoms are strict. Never re-tone a hex. |
| — | `frame_roles` — semantic map (`ground`, `ground-dark`, `text`, `text-muted`, `accent`, `accent-soft`, `border`, `card`, `positive`, `negative`) | Heuristic guess from token names so agents don't hunt for "which one is the background". |
| `typography.*.fontSize` px/rem | `cqw` + `web_size` | `px ÷ 1920 × 100 × scale` (default `scale = 1.9`), floor 1.0cqw, cap 14cqw. Video type runs 2–3× the web size; a 50px web display becomes ~4.95cqw (≈95px at 1920). |
| `letterSpacing` px | `tracking` em | Keeps proportions when the size changes. |
| `spacing` px | `cqw` | Same formula, no scale multiplier. |
| `rounded` | `radii` | Radii stay in px at frame scale (presets do the same). |
| `components.*.border` | `1.5px` minimum | A web 1px hairline vanishes on screen (and under H.264). |
| prose sections | `## Brand — Do's and Don'ts` + Colors/Typography excerpts | Prose is intent: follow it for judgment, not values. Full source stays linked in `## Source`. |

The generated body adds a **Video facts** section from the HyperFrames look contract: no
full-screen linear gradients on dark grounds (H.264 bands), accents at 5% opacity disappear in
compression (15–25% for atmosphere), shadows under ~6% vanish, palette + fonts go on the root
`<html>` as `data-composition-variables` so the piece stays re-brandable in Studio.

## Where the design skills live on this box

| Skill | Role |
|---|---|
| `hyperframes` (official, current) | Render contract + work loop; `references/look.md` is the look contract that reads `frame.md`; `assets/frame-presets/` holds 13 preset FRAME.md templates |
| `hyperframes-creative` (retired suite, kept locally) | Deep art direction: `typography.md`, `visual-styles.md`, `design-picker.md`, `design-spec.md`, `beat-direction.md`, `motion-principles.md`, palettes, frame presets |
| `hyperframes-animation` (retired suite) | Atomic motion patterns, blueprints, transitions, adapters |
| `hyperframes-core` (retired suite) | The old contract; superseded by the official `hyperframes` skill where they disagree |
| `design-md` / `awesome-design-md` | Author or borrow the source `DESIGN.md` (e.g. `~/projects/awesome-design-md/design-md/claude/DESIGN.md`) |

**Precedence when skills disagree:** the official `hyperframes` skill wins on the render contract
(`data-start`, `data-duration`, `window.__timelines`, the `check` gate); the retired creative /
animation suite is a reference library for look and motion craft, not a rulebook.

## Check-gate lessons (measured on a real render)

A 6 s TheoForge proof film (`~/projects/personal/theo-frame-smoke`, built from the generated
`frame.md`) passed `hyperframes check`: **0 errors, 27/27 text contrasts pass WCAG AA**, layout and
motion clean. What the gate taught, now baked into the converter defaults:

- **The type floor is measured, not declared.** The craft check flags reading text under **28px**
  on the 1080 short side. `1.46cqw` looked right on paper but rendered at 25px — the converter's
  floor is now **1.6cqw**, so `caption` / `micro` / `micro-cap` are lifted to it. Borderline bodies
  get bumped to `1.72cqw` in the composition itself.
- **Index chrome is texture, not reading.** Small markers like `01 — THE OFFER` trip `line_unread`;
  put `data-layout-ignore` on them instead of resizing.
- **Root compositions need a registered timeline too.** A root that only mounts scene hosts still
  fails `missing_timeline_registry`; register an empty paused `gsap.timeline()` under the root's
  `data-composition-id` and never `add()` scenes to it.
- **Scenes belong in sub-composition files.** Nested timed elements in `index.html` trip
  `nested_structure_needs_subcomposition` — one `<template>` file per scene under `compositions/`,
  root styled as `#root`, ids prefixed per scene, mounted with `data-composition-src`.
- **Frame 0 must not be empty.** Keep the rule / eyebrow / first word already on screen at t=0
  (`first_frame_empty`), then animate the rest in.
- **The brand pair works.** Gold `#C8A87C` on slate `#141922` with parchment ink `#F5F4ED` cleared
  every contrast check — a DESIGN.md that already passes WCAG survives the frame conversion.
- **Fonts are not bundled.** Source Serif 4 is not on the box's bundle list; EB Garamond stood in
  for display, Inter for body. Say so in the delivery note.

## Brand from a live site (better than the archived DESIGN.md when both exist)

`hyperframes capture <url> --json` writes `capture/extracted/tokens.json` (`cssVariables`, `fonts`,
`colors`, `headings`), the site's own woff2 files under `capture/assets/fonts/` (check the manifest —
the largest file per family is usually the full Latin subset), screenshots, and SVGs. For a live
brand, the capture tokens win over an older DESIGN.md: `theoforgesolutions.com` runs
`--paper #121110 / --ink #F5F3EE / --gold #C8A87C` (warm near-black) where the archived Goldforge
DESIGN.md says `#141922` slate. Copy the real woff2 to `assets/fonts/`, declare `@font-face` in each
scene that uses it (`font-weight: 300 700` for a variable slice), and fetch the real logo
(`/brand/logo-dark.png` — RGBA, use it as a CSS `background` div, not an `<img>`, so it never
inherits a media clip's default 3 s duration).

**Brand lines to carry into every TheoForge film:** the tagline is **"From Ask to Done"** — close
the end card with it (and let the voiceover close on it as its own sentence). **Current positioning
(Dec 2026 site): "One system. Replaces the stack."** — first product Talli for accounting firms, the
five rituals, flat price / no per-seat, CTA "Ask us how we can help". The older "business systems
specialist / 7.2 unbillable hours / Diagnose-Design-Build" framing is superseded — do not reuse its
numbers. A reframed or voiced campaign runs through the Pantheon Creative Studio pipeline
(`creative-studio-producer`: brief → script.json → storyboard.json → audio → motion → review); the
campaign folder is `/home/konan/pantheon/creative-studio/clients/theoforge/pitch-2026`. Hook-slide
art is the hardest part of these films: read **Hook-slide art direction** below before drawing or
delegating it.

## Making it a promo, not a slide deck (proven on the 25.4 s TheoForge pitch film)

`~/projects/personal/theo-pitch-promo` (6 scenes, 0 errors / 0 warnings after polish, real sound).

- **Story from the site's own pitch**: hook → quantified pain (counter 0 → 7.2 h/week) → three
  moves → proof rows (trades) → punchline → end card. Write the beat list on a 100 BPM grid first
  (1.6 s beats for the three-step montage).
- **Enter different ways**: word-stagger blur-in (serif display), scale+blur slam (single words),
  cross-draw SVG (the site's node graph — `stroke-dasharray: 100 130; stroke-dashoffset: 112` → 0
  with `pathLength="100"`), node pop `back.out(2.4)`, value counter via a proxy object
  (`onUpdate` writes `textContent`, seek-safe).
- **Ghost type is texture**: giant serif word at 4–5% ink trips `text_not_painted` + contrast
  warnings — mark it `data-layout-ignore data-layout-allow-overflow` and keep it clear of real copy
  (it still counts as an overlap if it sits under a footer).
- **Glow blobs overflow by design**: `data-layout-allow-overflow` on every `.glow`; the layout gate
  flags clipped containers otherwise.
- **Progress strip**: a full-width 4 px bar at `bottom: 0` reads as a video-player scrubber; put the
  beat progress bar under the eyebrow rule (22cqw at the left margin) instead.
- **Craft floors that bite**: 28 px reading floor at 1080p short side; 0.5 s + 0.3 s/word hold per
  line (`line_unread`) — keep beat sub-lines at 2–3 words, and make the last line hold ≥2 s; a
  punchline that appears late must still sit ≥ its hold before the exit tween.
- **Watch orphans**: explicit `<br/>` after the natural clause (`Same system,` / `shaped to the
  trade.`) beats an accidental one-word last line; do not run a decorative rule through a descender
  — put the underline inside the highlighted phrase span, offset `-1.05cqw`, period outside it.
- **Sound**: `scripts/sfx_bed_generator.py` (deterministic stdlib WAVs: bed, hit, whoosh, count-up
ticks, riser, bell — run it with an output dir) and `<audio id … data-start data-duration
data-volume>` clips on the root — `Audio` section clean. Normalize each file to its own target peak
(a pad at 0.20, hits at 0.85) rather than one ceiling.
- **SVG connector warnings are heuristics**: a decorative node graph still gets
  `connector_orphan / connector_detached` warnings; they are cosmetic, not failures — note them
  rather than redrawing the motif as boxes.

## Hook-slide art direction (Konan's taste — hard-won)

The copy beside the art ("Your firm doesn't have a tools problem. It has a system nobody drew.") is
strong; the graphic gets rejected until it carries the *concept*. Two abstract "clever" motifs
failed on this same slide — an inline node-graph scribble, then a full Iris-designed brass drafting
plate (compass ring, ticks, converging spokes). Re-polishing the same family will not fix it:
change the concept, not the polish. Delegating to Iris alone does not settle the concept either.

Mock directions that scored premium in vision review (send to Konan for the final pick — he chooses
concept, not polish):

- **Scatter → system** — tilted tool chips drifting loose on the left, a gold thread pulling them
  into one clean racked column with a spine and node. Literally the sentence.
- **Thread untangles** — one continuous gold stroke that starts as a soft damped wave and settles
  into a straight line ending in a node and small stations. One idea, huge negative space.
- Rules: one idea per graphic, at most two element types, stroke 3.5–5.5 in a 600 viewBox (survives
  H.264), soft glow behind, no text inside, nothing that reads as a dial / instrument / gadget.

What fails here: a miniature screenshot panel of the same site beside the same headline (redundant,
and micro-copy goes illegible at slot size); the brand monogram at poster scale (reads heritage-firm
— keep it for the end card); sharp ECG-like spikes (read as a medical flatline — keep waves smooth
and wide).

**Offer options as static mocks before animating.** Build 3–4 slide mock HTMLs (real copy, real
brand tokens, candidate art in the `right:5cqw; top:16cqh; 39cqw×39cqw` slot), screenshot each with
headless Chrome, stitch a 2×2 contact sheet, and send the full-size frames:

```bash
google-chrome --headless=new --disable-gpu --no-sandbox --allow-file-access-from-files \
  --hide-scrollbars --force-device-scale-factor=1 --window-size=1920,1080 \
  --screenshot=out.png "file://$PWD/option.html"
```

Run the contact sheet through a vision pass ("premium or amateur?") and drop the weak options
before sending. Mocks cost ~2 minutes; a re-render costs ~4 and a new voice take more — always pick
the art first. Keep the mock frames in `renders/hook-options/` so the next round reasons from
rendered evidence instead of memory.

**Animating a chosen SVG**: inline it into the scene `<template>` (never `<img>`), draw strokes with
`strokeDasharray: "100 130"; strokeDashoffset: 112 → 0` on elements that declare `pathLength="100"`,
fade group opacities to their baked values (0.5–0.85), pop nodes with `back.out(2–2.6)`, fade the
ambient glow in first; select via element arrays (see the per-word sync rule below).

## Voiced promo V2 — timing on the spoken word (proven, TheoForge)

`~/projects/personal/theo-pitch-promo` now holds the **voiced** pitch (40.0 s, 8 scenes, Qwen3-TTS
clone + bed + SFX). `renders/theo-pitch-promo.mp4` is the silent V1; V2 renders to
`renders/theo-pitch-v2-vo.mp4`. Build script: `~/.hermes/cache/scratch/build_theo_promo_v2.py`.

- **Sandwich structure (Konan's rule)**: open with the brand name → run the pitch → close with the
  brand name, and the tagline ("From Ask to Done.") appears **only at the very end**, never earlier.
- **Cut scenes on the spoken word.** Get word timestamps (Groq whisper `verbose_json` +
  `timestamp_granularities[]=word`), subtract any leading trim, then every host boundary and every
  reveal is a spoken word's start time. Scene table += local anchor list in the build script.
- **Per-word sync**: `document.querySelectorAll("#id .w")` then `times.forEach((t,i) => tl.to(arr[i], …))`.
  Never `querySelector(\`#${id} .x\`)` — the bundler rejects template literals in selectors
  (`template_literal_selector` error). Adding `<br/>` inside a `.w` list is fine for `querySelectorAll`
  but breaks `:nth-child` math — use element arrays, not nth-child selectors.
- **Expect `overlapping_gsap_tweens` lint warnings** when words land on irregular spoken times with
  overlapping durations — 30+ warnings, still `Check passed`; do not flatten the sync to silence them.
- **`first_frame_empty` ignores a CSS-background logo**: frame 0 needs visible TEXT (a serif wordmark
  works). And do not stack the logo image + a text wordmark — it reads as duplicated branding.
- **Synced echo rows**: a list row that mirrors the VO line can be shorter-lived than the 0.5 s +
  0.3 s/word floor — mark that row `data-layout-ignore` (the VO is the read); don't slow the voice for it.
- **Iris hero graphic** (`assets/graphics/hook-graphic.svg`, 600×600, ids `hook-*`): inline the SVG
  into the hook template, then `strokeDasharray: "100 130"; strokeDashoffset: 112 → 0` on `#hook-ring`,
  `#hook-loop-path`, `.hook-route`, `#hook-hub-ring/ring2`; fade the plate groups to their own opacity
  (ticks 0.5/0.85, guides 0.55, diagonals 0.85, regs 0.6); pop `.hook-node` and `#hook-hub-core`
  with `back.out(2.2–2.6)`; ambient glow fade first. Reveal order: ambient → ring/plate → loop →
  routes+nodes (converge) → hub.
- **Audio on the root**: `<audio id … src data-start data-duration data-volume>` for VO (1.0), bed
  (0.5), cut whooshes (0.5), landing hits (0.4–0.6), counter ticks, riser into the end card, dings.

## Existing conversions

- TheoForge Goldforge: `~/workspace/theoforge-v3/glh-style/frame.md` (from `DESIGN.md` there)
- Proof film: `~/projects/personal/theo-frame-smoke` (renders/theo-frame-smoke.mp4, 6.0s 1920×1080)
- Pitch promo V1 (silent): `~/projects/personal/theo-pitch-promo` → `renders/theo-pitch-promo.mp4`, 25.4s
- Pitch promo V2 (voiced, sandwich + tagline): same project → `renders/theo-pitch-v2-vo.mp4`, 40.0s
- Hook-slide art mock options (A scatter→system, E thread untangles, D monogram): `renders/hook-options/`
- Iris's rejected drafting-plate SVG + preview: `assets/graphics/hook-graphic.svg`, `hook-graphic-preview.html`

## Pitfalls

- **`frame.md` is always lowercase.** `FRAME.md` (uppercase) is only a preset *template* — copy it
  to lowercase `frame.md` before use, and remember `frame.md` beats `DESIGN.md` when both exist.
- **Don't let the converter overwrite a hand-tuned `frame.md`.** It writes next to the source; diff
  before copying into a project that already has a curated spec.
- **Fonts are not shipped.** A brand family resolves only if it is bundled or has `@font-face` files
  in `assets/fonts/`; otherwise pick the closest bundled family and say so (look.md).
- **`scale` is a legibility lever, not a brand token.** If a headline overflows or feels shouty,
  adjust `--scale` (1.6–2.2) or the composition's fit-to-measure — never the hex or the weight.
- **YAML must parse.** The script validates the frontmatter round-trips; if you hand-edit, re-check
  with `python3 -c "import yaml;yaml.safe_load(open('frame.md').read().split('---')[1])"`.
