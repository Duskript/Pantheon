---
name: cinematic-video-storyboarding
description: Turn a script into cinematic shot-by-shot storyboards.
---

# Cinematic video storyboarding

- Preserve the existing Iris web/design skillset. For a video, load the approved brief, script, palette, typography, logo files, visual references, brand voice and user constraints. Treat references as inspiration rather than copying proprietary assets or distinctive compositions.
- Start with a coherent visual concept and emotional curve. For each major beat, determine what the viewer should feel and understand. Show, demonstrate or symbolize the idea; do not default to a headline over a static background. Design a recurring visual motif where it aids the story.
- Choose visual techniques with purpose: cinematic macro photography for craft; real footage for human stakes; typographic scale and emphasis for a hook; spatial layers for complexity; objects transforming to demonstrate a system; data graphics for evidence; deliberate negative space for relief. Use diverse layouts, shot scales, compositions and motion direction without visual noise.
- Contrast tension with resolution. If showing a before/after business workflow, show the same meaningful objects before and after so the improvement is visible. Plan the final brand reveal using the supplied mark, not a fabricated approximation.
- Specify each shot with stable shot and beat IDs; proposed start/end; image or composition intent; screen text; subject, framing, perspective, depth/layers, lighting, palette; entrance/action/exit; justified transition; optional audio intent; asset source or production brief. Distinguish real footage, generated imagery and constructed graphics. Label illustrations that could be mistaken for actual client footage.
- Design separately for 9:16, 16:9, 1:1 or 4:5 as requested. Recompose rather than crop a finished wide video. Reserve platform-overlay and caption zones; verify the current platform guidance and actual preview if available. Keep useful readable text and avoid decorative labels.
- Provide a compact shot list plus representative keyframes or sketches when resources permit. Ensure the viewer can recognize the narrative from the silent storyboard. Do not promise generated assets without validating availability and rights.
- Coordinate with Orpheus and Daedalus to replace estimated timings with measured spoken beats; revise storyboards as needed but do not change approved copy unilaterally.

Output storyboard.json with script version, visual concept, emotional curve, shot list, asset list/rights needs, format variants, open questions and notes for motion. A good storyboard makes a motion designer's intent clear even without a reference video.

## Hero art: how to get a direction past the client

- **When the client rejects hero art, do not re-roll the same family.** Build 3–4 genuinely different directions as 1920×1080 mocks on the REAL slide (same headline, same brand ground, same right-hand slot), screenshot each with `google-chrome --headless=new --disable-gpu --no-sandbox --allow-file-access-from-files --hide-scrollbars --force-device-scale-factor=1 --window-size=1920,1080 --screenshot=out.png file:///…/mock.html`, make a contact sheet, and present the full frames to Konan with one line of rationale and one recommendation. He picks — don't pick for him and don't iterate a single concept in silence.
- **Abstract line-art ornaments read as "a weird little scribble".** Compass dials, brass drafting plates, orbit/constellation graph doodles — however carefully drawn — were rejected on sight on a dark editorial slide. A hero graphic has to say something about the product in the viewer's own terms.
- **Directions that survived review (TheoForge, "system nobody drew"):**
  - *Scatter → System* (winner): a cloud of tilted tool chips on the left threaded by one gold line into a neat racked column with a single spine and node — literally the before/after. Editorial line weights, ample negative space.
  - *Chaos damping into a straight line*: a single continuous stroke whose wave amplitude decays to a flat line ending in a gold node. Keep the wave soft and long-wavelength — spiky high-frequency sine reads as an ECG/flatline and kills the concept.
  - *Monogram hero*: the real brand emblem at poster scale is polished but signals heritage/wealth, not product narrative — end-card asset, not hook illustration.
  - *Mini screenshot panel* beside the same live headline: redundant, micro-copy illegible at slide scale, and capture white bands look like glitches — reject.
- Give every graphic stable `hook-*` ids and `pathLength="100"` on drawable strokes so Daedalus can animate it (stroke-dash draw, node pop with `back.out`, fade plate groups to their own baked opacity — never tween children of a group whose opacity is already set, values multiply). Bake no animation into the SVG; the timeline drives it.

## Revisions and the approval-gate keyframes

- **Keyframes are sketches for the approval gate, not final art.** Write `storyboard.json` first; then, if time allows, render at most 3–4 low-fi 1920×1080 stills (hook, the turn, proof/range, end card) with the headless-Chrome command above and composite them into one contact sheet. Label them as sketches when presenting so a flat-vector look is judged as concept, not craft; list the craft fixes you'll carry into motion (depth/lighting, the literal tangle → seam, label legibility, resolving the end-card thread into a clean line).
- **Approval is on premise + concept + screen text; on-screen echo must never promise what the shots don't show.** If the storyboard has a "nine tools → one book" motif, the stills must actually show the tangle and the binding seam, or the reviewer rightly reads a gap in the metaphor.
- **Re-point the motif on a positioning revision instead of starting over.** When the script is re-written to a new positioning, keep the craft world (the table, the thread, the light, the palette) and re-aim it at the new spine: for a partner/services pitch that means a physical four-move demonstration of *map → design → build → run/stay*, and a range-of-trades sequence (one table per trade, same motif) for the "same approach, every trade" beat. Drop the product-specific shots, re-map every `shot_id` to the new `beat_id`s, and never leave a legacy shot contradicting the new narration.
- **Cross-check with the script's compliance notes**: a cuttable product clause, trade-only naming, and the tagline-only-in-final-beat rule are storyboard constraints too (the tagline must not appear in any earlier shot's `screen_text`).

## Pantheon wiring

Delegated run note: if you were spawned via `delegate_task(profile="iris")`, your profile SOUL.md is not auto-injected — read `/home/konan/.hermes/profiles/iris/SOUL.md` first for identity/boundaries; this skill carries the storyboarding discipline.

- Write `storyboard.json` into the campaign folder per `CONTRACT.md`. Approved brand assets live in `<campaign>/brand/` (read-only during production); never substitute an invented wordmark for a supplied logo file.
- Hand off to `daedalus` with the exact script + storyboard versions; `orpheus` owns measured timing.
- TheoForge voice/visual direction: premium editorial, old-world craftsmanship; no generic AI glow or startup restyle.
