---
name: cinematic-motion-production
description: Build and render HyperFrames motion from a timed storyboard.
---

# Cinematic motion production

- Load the approved brief, script, storyboard, exact brand assets and measured audio timing. Check that dependencies and versions match. Keep the source editable and deterministic; never destroy existing project versions.
- For HyperFrames jobs, load upstream hyperframes and hyperframes-cli skills from the verified installed release before implementing. Read relevant registry/media references. Follow the real framework's timeline and seeking contract. Inspect CLI help and pin the approved version; verify environment with the installed diagnostic command. Do not assume undocumented syntax. Respect local-only requirements and telemetry/asset permissions.
- Assign each shot one primary motion idea and subordinate accents. Select from restrained kinetic typography, motivated match cuts, mask reveals, camera parallax, depth via layered assets, shape morphs, progressive line drawing, spatial compression, deliberate hard cuts, purposeful counters, or before/after transformations. Use only if they clarify narrative or establish rhythm.
- Couple entry, accent and release to the exact narration beats and meaningful events. Use varied easing, anticipation and follow-through as appropriate. Avoid repetitive fades, default per-word blur reveals, static bullet-list scenes, constant ornamental movement, generic HUD visuals and purposeless logo intros. Some intentional still holds are valuable.
- Use original or authorized visual assets. Never approximate a supplied wordmark when the actual asset is available. Provide fallback for missing fonts or assets only after reporting the deviation. Avoid fake product UI and unsupported performance numbers.
- Include composition-level motion, not just element entrances. Ensure smooth travel and deliberate framing; avoid accidental intersections, crops, jitter, unreadable type, flash risk or too much simultaneous movement. Make the destination frame readable before animating into it.
- Build with approved actual voice/mix reference. Allow room for captions; separate intentional on-screen editorial text from accessibility captions. Produce required aspect ratios with responsive/recomposed layouts and correct export settings.
- Run the upstream lint/check workflow (when the verified version provides it), inspect multiple frames including entrances, exits, midpoints and every CTA, then watch a rough cut at normal speed. Fix actual defects, not just warnings. Render a final candidate only after creative gates are met. Verify decoded frames, codecs, dimensions, runtime, audio presence, file size and that the video actually plays; do not claim success based on exit code alone.
- Handoff editable source, pinned dependency information, assets and rights references, render settings/log, review candidate, any caption/clean output and known defects. Ask Argus for independent review before release.

## Timing authority: the measured audio package

- The film length is `audio/mix.json → mix.duration_s`, not the last spoken word — the bed/SFX tail outlasts the voice. Set the root timeline/`data-duration` to the mix length, place `audio/mix.wav` as the master audio, and verify with `ffprobe` that render runtime matches the mix duration with the audio stream present.
- Cut on `audio/voice-timing.json` beats and per-word `words[]`, never on storyboard estimate times — estimates drift several seconds past the measured take. When a beat compresses (e.g. four trade stations inside ~4.5 s), cut on each station's first spoken word and keep each hold long enough for its keyword to read; do not shrink display type below the legibility floor to squeeze it in.
- Word-synced on-screen lines: one span per word, collected into an array with `querySelectorAll` (no template literals in GSAP selectors), revealed at each word's measured start. Brief overlaps are intended — `overlapping_gsap_tweens` lint warnings on word reveals are expected and not defects. Deeper recipe: `frame-md-bridge`.
- Storyboard keyframes are opinion sketches, not art to reproduce: strip guide/annotation layers, lift dark-on-dark props with rim light or lighter graphite so edges survive, and give every working element a visible artifact before its hold ends.
- `hyperframes snapshot` exactly on a cut lands mid-transition (blurred/masked) by design — sample inside each hold (beat start + 0.6–1.0 s) to judge composition and the settled, readable end state; check every CTA and the end card that way before rendering.
- **Narration captions own the top layer.** Caption spans render above every graphic/object layer; where art crosses the caption band, move or simplify the art or lay a subtle charcoal scrim behind the text. Verify each settled word frame of every captioned beat at 1080p — a caption sinking behind props is a client-visible defect, not a polish item.
- **Audio-only revisions need no re-timing.** When the mix changes but duration and `voice-timing.json` do not (new SFX/jingle, bed tweak), swap `audio/mix.wav`/stems in as master, keep the timing map, time any musical cue to the line's measured word starts, and re-verify the rendered audio against `audio/mix.wav`.
- Render the master at delivery settings — H.264 High profile, yuv420p, crf ≤ 18 or ≥ 6–8 Mb/s, AAC 48 kHz stereo ≥ 192 kb/s, 1920×1080 30 fps — plus a lightweight crf≈22 preview mp4 (~4 MB) for the client's by-ear/by-eye call. A Constrained-Baseline draft preset is a review draft, never the master.

Build a curated reusable motion component library from successful approved originals. Include configurable timings, direction, scale, easing, color and layout. Do not overuse one component or apply another client's assets by default.

## Pantheon wiring (Daedalus environment)

Delegated run note: if you were spawned via `delegate_task(profile="daedalus")`, your SOUL.md is not auto-injected — read `/home/konan/.hermes/profiles/daedalus/SOUL.md` first; you are Daedalus, and you do not edit copy, storyboard or mix.

- CLI: `/home/konan/.npm-global/bin/hyperframes` (v0.10.71, run in-project, telemetry off — never `npx hyperframes`). `hyperframes doctor --json` before render work; `hyperframes check --json` before snapshot/render.
- Skills to load first: `hyperframes`, `hyperframes-core`, `hyperframes-cli`, `hyperframes-animation`, `hyperframes-registry`, `media-use`, `frame-md-bridge`, `html-video-production`.
- New projects: `/home/konan/projects/<client-or-personal>/<project>`; `hyperframes init <dir> --skip-skills --skill=hyperframes`. Existing reference build: `/home/konan/projects/personal/theo-pitch-promo`.
- Read `motion_plan.json`/`storyboard.json`/`audio/voice-timing.json` from the campaign folder; write editable source under `<campaign>/motion/` and draft/final renders under `<campaign>/renders/` (never overwrite an earlier version — suffix `-v2`, `-v3`).
- Report rendered facts back to the producer (duration, dimensions, fps, audio present, file path) and hand the candidate path to `argus`.
