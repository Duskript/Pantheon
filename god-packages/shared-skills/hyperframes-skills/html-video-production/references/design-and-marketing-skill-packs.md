# Hyperframes skills, design and marketing packs

The Hyperframes skill ecosystem has three layers: **art direction** (what it looks like and how it moves), **marketing structure** (hook → script → storyboard → CTA), and **mechanics** (the render contract).

## 1. Official skill set — `heygen-com/hyperframes/skills`

Current top-level skills: `hyperframes` (base — render contract, work loop, and the whole art-direction library), `hyperframes-cli`, `hyperframes-registry`, `media-use`, `figma`, `slideshow`, `remotion-to-hyperframes`, `reverse-any-video`, `style-sampling`, `community/`.

`skills/hyperframes/references/`: `look.md`, `motion.md`, `spec.md`, `story.md`, `storyboard.md`, `storyboard-format.md`, `captions.md`, `overlays.md`, `film.md`, `format.md`, `runtimes.md`, `review.md`, `sound.md`, `skill-lifecycle.md`, `plugin-installation.md`, `path-tracing.md`, `types/` (`launch.md`, `explainer.md`, `vertical.md`, `data.md`, `music.md`, `3d.md`, `character.md`).

Frame presets: `skills/hyperframes/assets/frame-presets/<preset>/` — `biennale-yellow`, `blockframe`, `blue-professional`, `bold-poster`, `broadside`, `capsule`, `cartesian`, `cobalt-grid`, `code-editorial`, `coral`, `creative-mode`, `daisy-days`, `editorial-forest`. Each holds a `FRAME.md` design spec (copy to the project root as `frame.md`), a `caption-skin.html` and a `frame-showcase.html` (reference code — read, never mount).

### look.md — the rules worth remembering
- Precedence for a look: project design spec → real brand → reference image/film → the subject's own world. Read the first of `frame.md`, `design.md`, `DESIGN.md` at the project root; **frontmatter is normative** (`colors`, `typography`, `spacing`, `components` — quote values exactly), the prose is intent. Scale type/spacing for video — a 1px border or 6% shadow from a web page vanishes.
- Brand capture: `hyperframes capture <url> --json` writes screenshots, `extracted/visible-text.txt`, `extracted/tokens.json` (colours/fonts) and `design-styles.json`. A non-zero exit, `ok: false` or a `BLOCKED.md` means the capture failed — take no brand data from partial files.
- With no brand, the look lives in the `SPEC.md` LOOK line (hex, px, %, named face + weight). Banned defaults: Inter, Space Grotesk, Instrument Serif, Geist, JetBrains Mono — use only when the brand does.
- Video facts: full-screen linear gradients on dark grounds band under H.264 (use radial, solid, or solid + local glow); an accent below ~5% opacity disappears in compression (15–25% for atmosphere, full saturation for the focal element).
- Declare palette and fonts as variables on the root `<html>` (`data-composition-variables`) so the piece is re-brandable from Studio.

### motion.md — measured defaults (a supplied reference wins)
- Fast moves 0.3–0.6 s with motion blur peaking at the fastest frame; one move = one tween. `data-motion-blur="on"` on the root is an opt-in render-time blur.
- Ease by role: arrivals `expo.out`/`power4.out` (long tail), camera moves and colour floods `power2.inOut`, exits/zooms-through `power3.in`. Same `power2.out` at 0.5 s on everything is the generated-feel default.
- Exits 40–50% shorter than entrances; next element starts when the previous is 30–50% done; stagger letters ~1 frame, words 60–120 ms, list items 40–80 ms.
- Springs by damping ratio: 1.0 no bounce, 0.7–0.85 premium, 0.4–0.6 playful, <0.3 cartoon. Position/size may bounce; opacity/colour never.
- Beat grid: frames per beat = fps × 60 / BPM, computed from the index and rounded — never accumulate a rounded beat (drifts 2 frames in 32 beats at 128 BPM / 30 fps).
- A landed title is dead still; vary entrances within a film (never fade+slide-up on every one).

### Divergences from this box's setup
- The official skill says `npx hyperframes <command>` (and a `plugin-cli.mjs` wrapper). Here the pinned local binary is on PATH — use `hyperframes` directly; the Hermes plugin's confinement assumes a local binary, not a network fetch.
- It also asks to announce and fire a usage note (`hyperframes events --skill=hyperframes`). Telemetry is disabled box-wide; skip the beacon and do not ask the user to opt back in.

## 2. Retired-but-richest design suite — `hyperframes-creative` + `hyperframes-animation`

Retired upstream (the workflow skills were folded into the main skill's `references/`); `npx skills add heygen-com/hyperframes --skill hyperframes-creative` no longer resolves. A full copy is on disk at `~/tools/OpenMontage/.agents/skills/`:

- `hyperframes-creative` (~1.3 MB) — `references/`: `design-spec.md`, `design-picker.md`, `visual-styles.md`, `house-style.md`, `typography.md`, `beat-direction.md`, `motion-principles.md`, `audio-reactive.md`, `composition-patterns.md`, `data-in-motion.md`, `design-adherence.md`, `narration.md`, `prompt-expansion.md`, `video-composition.md`; `palettes/` (9 named schemes: bold-energetic, clean-corporate, dark-premium, jewel-rich, monochrome, nature-earth, neon-electric, pastel-soft, warm-editorial); its own `frame-presets/` (13) and `templates/`; `scripts/` (`contrast-report.mjs`, `extract-audio-data.py`, `package-loader.mjs`).
- `hyperframes-animation` (~39 MB) — atomic motion patterns, scene blueprints, transitions (the directory dwarfs the others; read selectively, don't load whole).
- Plus `hyperframes-core`, `hyperframes-cli`, `hyperframes-media`, `hyperframes-registry`.

Copy from that path when a deep typography/palette/beat pass is needed; never re-install the retired names.

## 3. Marketing structure packs (they own direction, not mechanics — every one defers to `hyperframes` / `hyperframes-cli` / `hyperframes-media`)

- **`OneWave-AI/claude-skills`** (~490★, active) — `hyperframes-ad-director` (brief → hook, script, storyboard, scene HTML, 9:16 / 1:1 / 16:9 cuts), `hyperframes-explainer-builder` (60–90 s site/docs explainer), `hyperframes-testimonial-builder` (reviews → proof reels), `hyperframes-sales-demo-builder` (personalized prospect walkthrough), `hyperframes-local-promo` (15–30 s offer/event/menu clip). Written in Claude Code tool names (`Read, Write, Bash`) — harmless on Hermes. Security-audited (Agent Trust Hub, Socket, Snyk) on skills.sh.
- **`ai-agents-for-agencies-coaches/fb-ad-video-studio`** — direct-response FB/IG/TikTok recipe, seven ad families (motion-graphics, founder talking-head, iMessage thread, revid-story, split-screen, listicle, whiteboard). Tiny repo; its whiteboard family runs its own engine needing ElevenLabs + Gemini.
- **`heygen-com/hyperframes-community-skills`** (~360★) — format workflows, not design language: `camera-3d-captions`, `day-in-my-life`, `duo`, `p5-paint-animation`, `prod-by-claude`, `session-story`, `vox-explainer`.

## 4. Brand handoff and the DESIGN.md → frame.md bridge

- Guides: `docs/guides/claude-design-hyperframes.md` (template-first: brand identity → valid skeleton → agent polishes animation) and `claude-design-send-to-hyperframes.md` (Send-to flow — the two differ; using the template-first rules for Send-to yields low fidelity).
- Bridge: author a brand system with the local `design-md` / `awesome-design-md` / `popular-web-designs` skills, then translate its frontmatter into a project-root `frame.md` (same tokens, rewritten for the frame — scale type, drop web chrome). That is what stops output looking generated.

## 5. Registry — search before hand-writing anything

`hyperframes catalog --json` lists ~450 blocks/components (`hyperframes catalog <words>`, `--type block|component`, `--tag social|captions|transition|typography|product-demo|vertical|...`); `hyperframes add <item>` installs editable source. Tag counts seen: motion-primitive, showcase, transition, typography, overlay, webgpu, reveal, carousel, product-demo, captions, social, mock-ui, lower-third, title-card. Search the registry before writing a named effect, transition, caption style, chart or card.
