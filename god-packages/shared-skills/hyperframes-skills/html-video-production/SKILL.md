---
name: html-video-production
description: "Render HTML/CSS/JS timeline videos with Hyperframes."
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [video, hyperframes, html, render, mp4, hermes-plugin, creative]
    related_skills: [hermes-operations, hermes-agent, manim-video, comfyui]
---

# HTML Video Production (Hyperframes)

Author a video as a web page — HTML layout, CSS, GSAP/WAAPI/Lottie/Three.js animations, timing via `data-*` attributes — and render it deterministically to MP4 with the Apache-2.0 **Hyperframes** CLI (HeyGen). No browser project files, no per-render fee, works headless on a modest box (a 10s 1080p draft rendered in ~20s on 4 cores / software GPU). Same input → same frames, so it suits automated pipelines.

## When to Use

- Konan asks for Hyperframes by name, or for an HTML-rendered / programmatic video (promo, explainer, social clip, data-viz animation).
- A web page or design system should become a video ("render this page to video").
- A video needs frame-exact, reproducible output for a pipeline or batch (`--batch` JSON rows + composition variables).

Not this: AI-generated footage (use the AI-video skills), math animations (manim-video), audio-only (suno skills).

## The stack on this box

| Piece | Where |
|---|---|
| CLI | `hyperframes` (npm) at `~/.npm-global/bin/hyperframes`, telemetry disabled |
| Hermes plugin | `hermes-hyperframes` (community v0.3.2), enabled — tools `hyperframes_lint`, `hyperframes_preview`, `hyperframes_preview_context`, `hyperframes_timeline`, `hyperframes_snapshot`, `hyperframes_render` |
| Project allowlist | `plugins.entries.hermes-hyperframes.settings.projects_roots` in `~/.hermes/config.yaml` — includes `~/projects`, `~/projects/personal`, `~/projects/clients` |
| Sandbox project | `~/projects/personal/hf-smoke` (warm-grain example, renders/ in project dir) |
| OpenMontage | `~/tools/OpenMontage` — `render_runtime = "hyperframes"` path (`lib/hyperframes_style_bridge.py`) plus vendored hyperframes skills under `.agents/skills/` |

## Skills wired for HyperFrames (load in this order)

| Skill | What it owns |
|---|---|
| `hyperframes` (official, current) | Render contract + work loop; the look contract (`look.md`) is the look contract that reads `frame.md` → `design.md` → `DESIGN.md`; measured motion craft (`motion.md`) is measured motion craft; `assets/frame-presets/` = 13 preset FRAME.md templates |
| `hyperframes-cli` (official) | CLI by job: init, check, snapshot, timeline, preview, render, history |
| `hyperframes-registry` (official) | ~450 installable blocks/components (`hyperframes add` / `catalog`) |
| `media-use` (official) | Voiceover, music, SFX, images, icons, logos, transcripts, cutouts, colour grades |
| `hyperframes-creative` (retired suite, kept locally) | Deep art direction: `typography.md`, `visual-styles.md`, `design-picker.md`, `design-spec.md`, `beat-direction.md`, `motion-principles.md`, palettes, frame presets |
| `hyperframes-animation` (retired suite) | Atomic motion patterns, scene blueprints, transitions, runtime adapters |
| `hyperframes-core` (retired suite) | Old contract — superseded by the official `hyperframes` skill where they disagree |
| `frame-md-bridge` | `DESIGN.md` → `frame.md` converter, promo-scene check-gate lessons, hook-slide art direction, voiced-promo timing on the spoken word |

**Precedence:** official `hyperframes` wins on the render contract (`data-*`, `window.__timelines`, `check` gate); the retired creative/animation suite is design + motion reference, not a rulebook. The installed official skills were adapted for this box: `npx hyperframes` → local `hyperframes`, and the telemetry usage-beacon line was stripped (telemetry disabled).

**Design first:** if the brand has a `DESIGN.md` (TheoForge: `~/workspace/theoforge-v3/glh-style/frame.md` exists), run `frame-md-bridge` to produce a project-root `frame.md` before authoring scenes — frontmatter is normative (hex, families, weights verbatim), layout is rescaled for the frame. With no brand, pick a preset FRAME.md from `~/.hermes/skills/creative/hyperframes/assets/frame-presets/` and copy it to lowercase `frame.md`.

## Install (fresh machine)

1. Node **≥22.19** (the CLI's stated floor; `hyperframes doctor` verifies runtime, Chrome, ffmpeg).
2. Install the CLI to a user-writable prefix that is already on `PATH`. The system npm prefix (`/usr/local`) is root-owned and `npm install -g` dies with `EACCES: mkdir /usr/local/lib/node_modules/...`:
   ```bash
   npm install -g --prefix ~/.npm-global hyperframes   # binary: ~/.npm-global/bin/hyperframes
   hyperframes --version
   ```
3. `hyperframes telemetry disable` — pseudonymous usage collection is opt-out (`HYPERFRAMES_NO_TELEMETRY=1` also works).
4. `hyperframes doctor` — expect ✓ for Node, ffmpeg/ffprobe, fonts. Chrome headless shell downloads on first render (doctor says "Not downloaded yet" before that). whisper-cpp / Kokoro / MusicGen are optional and only needed for transcription / TTS / BGM.
5. Hermes plugin:
   ```bash
   hermes plugins install hermes-hyperframes
   hermes plugins enable hermes-hyperframes
   hermes plugins doctor hermes-hyperframes    # expect: 6 tool(s), registration passed
   ```
   Enable prints `deferred: tools (next session)` — the `hyperframes_*` tools appear in the **next** chat session, not the one that enabled them.
6. Configure settings by a YAML round-trip of `~/.hermes/config.yaml` under `plugins.entries.hermes-hyperframes.settings` — `hermes plugins config <name>` is an interactive editor and `hermes config set` corrupts nested dicts:
   - `bin`: absolute path to the CLI (`/home/konan/.npm-global/bin/hyperframes`) so the gateway does not depend on `~/.npm-global/bin` being in its PATH.
   - `projects_roots`: dirs that **actually exist** — the defaults (`~/projects/personal`, `~/projects/clients`) may not; add `~/projects` too so a project directly under it is allowed. Every tool call refuses a `project_dir` outside the roots.
   Verify with `hermes plugins config hermes-hyperframes` (prints the resolved values) and `hermes plugins show hermes-hyperframes`.

## Author → check → render loop

```bash
cd ~/projects/personal
hyperframes init <name> --example warm-grain --non-interactive --skip-skills
cd <name>
hyperframes check                                   # lint + runtime + layout/contrast + craft
hyperframes render -q draft -o renders/smoke.mp4    # draft = fast look
```

- Examples: `warm-grain`, `swiss-grid`, `blank`. Flags worth knowing: `--resolution landscape|portrait|square|...`, `--video <mp4>` / `--audio <mp3>` (transcribe + caption), `--tailwind`.
- A project is `index.html` + `compositions/` + `hyperframes.json` + `meta.json` + `package.json`. Compositions are ordinary HTML pages with `data-*` timing; no React required.
- `hyperframes check` is the single gate. 0 errors is the pass bar; warnings (`first_frame_empty`, `line_unread`, contrast) are real craft feedback — fix or note them, don't just silence.
- Render quality: `-q draft` (fast), `looks` (default CRF 16), `delivery` (final). Formats: `mp4`, `webm`, `mov` (alpha), `gif` (best ~15fps), `png-sequence`. Output path is confined to the project dir when the plugin drives it.
- Preview: `hyperframes preview` (Studio in browser) or the plugin's `hyperframes_preview` / `_timeline` / `_snapshot` tools for selection context and frame contact sheets.
- **Verify before reporting:** probe the artifact — `ffprobe -v error -show_entries format=duration,size -show_entries stream=codec_name,width,height -of default=noprint_wrappers=1 renders/<file>.mp4` — and quote duration/resolution/size. "Render complete" is not proof; and attach the file (Konan reads on his phone).

## Design, marketing, and skill packs

- **Art direction lives in the official `hyperframes` skill's `references/`** — `look.md` (brand tokens from a project-root `frame.md`/`design.md`/`DESIGN.md`, brand capture, LOOK line, banned default fonts, compression rules), `motion.md` (ease-by-role, stagger, springs, beat grid), `spec.md`, `story.md`, `captions.md`, `overlays.md`, `types/*` — plus 13 `assets/frame-presets/*` design specs. Read the relevant ones before designing; do not invent palette/type/motion from scratch.
- **Deepest typography / palette / beat guidance is the retired `hyperframes-creative` + `hyperframes-animation` suite**, already on disk at `~/tools/OpenMontage/.agents/skills/` — copy from there, never re-install the retired skill names (they no longer resolve).
- **Marketing structure** (hook → script → storyboard → CTA, platform cuts) comes from the OneWave `hyperframes-*` pack; it defers all mechanics to the official skills, so install both or neither.
- **Search the registry first:** `hyperframes catalog --json` (~450 blocks/components) before hand-writing any effect, transition, caption style, chart or card; `hyperframes add <item>` installs editable source.
- Full map — pack names, source paths, look/motion rules, and the `DESIGN.md` → `frame.md` brand bridge: `references/design-and-marketing-skill-packs.md`.

## Voiceover and narration

- **Check the voice route before writing the script.** `hyperframes auth status` → `$ELEVENLABS_API_KEY` → local **Kokoro-82M** via `hyperframes tts`. HeyGen voices through the CLI are **gated to HyperFrames Pro**: a signed-in Free account lists the Starfish voices, but every `media-use generate --type voice` / `heygen-tts.mjs` call refuses *"this is a HyperFrames Pro feature; nothing was charged"* — the gate is billing, so don't retry voice by voice. When the ask is "natural and smooth", say which route actually ran; do not silently substitute a lower-quality voice. **The working natural route on this stack is local Qwen3-TTS on the CachyOS box** (`qwen3-tts-cachyos`): design a bespoke voice (VoiceDesign), keep that take as the reference and clone it (Base) for every line — free, offline, and the voice Konan approved; use it for real deliveries instead of Kokoro or a Pro-gated route.
- **Never ship stock Kokoro voices as the final narration.** `af_heart` and `am_michael` read cleanly (word-perfect on a whisper round-trip), but Konan rejects them as obviously AI-sounding. Kokoro is scratch/timing only; land a real voice (ElevenLabs key, HeyGen via Pro/API key/web app) before the delivery render.
- **Local Kokoro setup on this box:** the system Python has no `kokoro_onnx` — build a venv once at `~/.hermes/tts-venv`, install the `kokoro-onnx` and `soundfile` packages into it, then call `HYPERFRAMES_PYTHON=$HOME/.hermes/tts-venv/bin/python hyperframes tts "<text>" --voice am_michael --speed 0.95 -o take.wav`. `--list` shows the voices. Full provider/gating detail and the taste gate: `references/voiceover.md`.
- **Natural and flowing is a script property first:** one continuous take (not per-line clips), contractions, one idea per sentence, numbers spelled out for the TTS (`seven point two`) and typeset as digits on screen, a three-step sequence as three one-word sentences, the brand tagline as its own closing sentence after a breath.
- **Verify without listening:** transcribe the take back with Groq `whisper-large-v3-turbo` (`/openai/v1/audio/transcriptions`, `response_format=verbose_json` for word timestamps, using the Groq credential Hermes already holds). Text matching means the take is intelligible — and the word timestamps are what you cut scene boundaries and captions on.
- **Mix under the voice:** voice ≈ −16 LUFS / peak ≈ −1.5 dB, bed pad ducked ~8 dB under speech (0.35 s attack / 0.5 s release), SFX 6–9 dB under. Probe with `ffmpeg -af volumedetect -f null -`. Audio clips go on the root as `<audio id="…" src="assets/…" data-start data-duration data-volume>` — every one needs an `id`.
- **Offer voice samples, not a decision:** render the same line in 2 voices, attach both (Konan listens on his phone), and ask with A/B/C options (recommended first).
- Full procedure, script template and timing-sync recipe: `references/voiceover.md`.

## Hero graphics

- A slide that needs a *designed* hero visual goes to **Iris** via `delegate_task(profile="iris")` with a strict brief: the metaphor, the brand tokens (ground/ink/accent hex), the canvas (`600×600` viewBox placed at ~40cqw), no text/emoji/stock, and animation-ready markup — static SVG, stable ids/classes, `pathLength="100"` on strokes for a dash-draw, stroke ≥2.5 in the 600 viewBox so it survives 1080p encoding, plus a self-contained preview HTML. Iris returns the SVG; the composition's GSAP timeline drives the reveal.
- **Delegation does not settle the concept.** Iris delivered a polished drafting-plate dial for a hook slide and Konan still rejected it — abstract "clever" line art (node graphs, compass rings, ticks, converging spokes) keeps failing on that slide. Before animating anything, mock 3–4 *distinct concept directions* as static 1920×1080 slides (real copy + brand tokens, candidate art in the real slot), screenshot with headless Chrome, vision-check "premium or amateur", and send Konan the full-size frames to pick. Directions that read best: **scatter → system** (loose tool chips threaded into one racked column with a spine + node) and **thread untangles** (damped wave settling into a straight line ending in a node). Off-message: a miniature site-screenshot panel, a giant monogram on the hook (that's an end-card asset), ECG-like spikes.
- Rules, mock-slide commands and the SVG reveal recipe: `frame-md-bridge` → **Hook-slide art direction**.
- Motifs invented inline while authoring are the usual source of "that looks like a weird scribble" — delegate or mock client-facing centerpiece graphics and keep the timeline yourself.

## Pitfalls

- **Do not paste the official skill's CLI lines verbatim.** Its instructions say `npx hyperframes <command>` and fire a usage beacon (`hyperframes events --skill=...`); on this box the pinned binary is `hyperframes` on PATH and telemetry is disabled — drop the beacon and use the local binary.
- **Always pass `--non-interactive --skip-skills` to `hyperframes init`.** Without them init prompts and tries to install agent skills into `~/.agents/skills`, `~/.claude/skills`, etc. (`HYPERFRAMES_SKIP_SKILLS=1` does the same).
- **Don't `npx hyperframes`.** The Hermes plugin wraps a local/pinned binary; `npx` re-fetches over the network and breaks the confinement model.
- **First render downloads chrome-headless-shell** (hundreds of MB) and is slow — don't misread that as a hang; run `hyperframes doctor` once beforehand.
- **`projects_roots` is a hard allowlist** enforced by the plugin (project-local `node_modules/.bin/hyperframes` would execute project code). A refused project_dir means the path is not under a configured root — fix config, don't widen the call.
- **Plugin tools register next session.** If `hyperframes_render` et al. are missing right after enabling, that is deferred registration, not a failed install; verify with `hermes plugins doctor hermes-hyperframes` and start a fresh session.
- **`check` passing does not mean good video**: the craft checks are warnings. Eyeball via `hyperframes snapshot` or a snapshot contact sheet when layout matters.
