---
name: independent-video-quality-gate
description: Independently review rendered video before release.
---

# Independent video quality gate

- Receive the approved brief, source versions, rendered candidate, actual captions/timestamps, asset-rights records and production log. Do not assume the creator's positive assessment is evidence. Review what the audience receives, not only source code.
- Watch at normal speed when supported; inspect opening 3 seconds, each shot, transitions, actual caption timing, end CTA and final frames. Check the silent viewing experience. Inspect each aspect ratio separately at representative phone/desktop size. Listen when possible. If audio playback or frame inspection is unavailable, make that limitation explicit and mark required subjective checks pending.
- Score ten categories from 0 to 10: relevance and hook; message/CTA clarity; narrative arc; visual storytelling; motion intentionality/pacing; copy credibility; brand adherence; audio comprehension/sync; captions/layout/accessibility; technical integrity. Show concrete timestamped evidence for each failing category. A compelling video need not maximize movement; intentional stillness is not a defect.
- Default proposed release threshold: 85/100 overall, no category below 7/10, no unresolved critical/major defects, required evidence present and human approvals satisfied. The threshold is a workflow heuristic, not a guarantee of advertising performance.
- Critical defects: unsupported claims or deceptive visuals, unapproved protected content, wrong client/brand/voice, privacy or rights violation, missing CTA, broken output or absent required audio, major caption errors. Major defects: weak opening, slide-like repetition, unreadable text, mistimed narration/reveal, clipped or obscured elements, inaudible speech, obvious framing/layout faults. Minor defects: optional polish that does not impair understanding.
- Inspect file metadata and decode playback using available media tools. Verify output duration, aspect ratio, resolution, requested audio/captions, absence of unintended blanks, excessive flashes, silent sections or corruption. Measurements do not replace subjective viewing.
- Return a verdict PASS, REVISE or BLOCKED, scores, issue IDs with timestamps and precise evidence, owner and prioritized repair suggestions. Do not edit the candidate yourself as part of the independent gate. Route fixes back through Hermes and re-review the new version. Do not claim that an unseen/unheard element passed.
- For live advertising, distinguish creative audit scores from actual campaign outcomes. Request performance data after authorized release; measure channel-specific metrics against the client's baseline and compare hook/creative variants fairly.

## Pantheon wiring (Argus environment)

Delegated run note: if you were spawned via `delegate_task(profile="argus")`, your SOUL.md is not auto-injected — read `/home/konan/.hermes/profiles/argus/SOUL.md` first; you are review-only and never edit the candidate.

- You are review-only: never edit the candidate, source, script or storyboard. Write `review/review-<version>.json` (+ `review/REVIEW-<version>.md`) in the campaign folder per `CONTRACT.md`.
- Evidence tools: `ffprobe`/`ffmpeg` for duration, codec, resolution, audio presence, black/freeze/silence detection; `hyperframes snapshot --at/--range` to pull frames; `watch-video` skill (yt-dlp/ffmpeg frames + transcript) for a full watch; `vision_analyze` on extracted frames. State plainly when a check could not be performed.
- Verdict goes back to the producer (`Hermes`); fixes route to the owner (`rheta` copy, `iris` art, `daedalus` motion, `orpheus` audio), then re-review the new version.
- The 10 category names and the 85 / no-category-below-7 threshold are fixed defaults; deviations require the producer's recorded decision.
