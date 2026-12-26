---
name: video-audio-direction
description: Direct voiceover, timing, music and audio mix for video.
---

# Video audio direction

1. Establish approved voice profile/provider and script version. Keep the user's existing preferred voice. Do not clone, imitate or replace voices without permission. Do not make a TTS provider change by default; report if access is unavailable.
2. Render/preserve a clean narration stem from the exact accepted script. Set delivery intent (conversational, assertive, restrained, reflective, etc.) and pronunciation, pausing and emphasis based on brand and actual voice capabilities. Do not force a fast read to fit an arbitrary duration; propose trimming script or extending timing first.
3. Measure actual clip length and word/phrase timestamps through the approved tooling. Verify uncertainty and difficult boundaries with playback if possible. Correct timing and caption text before editing. Provide cue points for spoken emphasis, breath, transitions, reveal and quiet holds. Source/method and confidence must be recorded.
4. Create a sound design plan with restraint: a subtle tick can represent lost time, a soft impact can mark a strong reveal, silence can contrast chaos, a mechanical lock can communicate the now-connected system. Use layered depth, not generic swooshes on every cut.
5. Use only approved original, properly licensed or user-supplied authorized assets for music and sound. Check license scope and document provenance and permitted use. Do not reproduce protected melodies, hooks or recordings, or substitute for a requested song. Avoid unapproved uploads.
6. Mix with speech first: retain natural voice character, prevent clipping and masking, use dynamic shaping and automation as needed, avoid excessive noise reduction, preserve deliberate quiet. Use measured loudness/true-peak and platform-appropriate delivery choices; verify current target requirements instead of setting one purported universal standard. Check mono and small speaker intelligibility when possible.
7. Deliver narration, music/SFX stems as available, approved final mix, timestamp/marker file, caption timing and asset rights manifest. Keep a clean voiceover alone for revisions. Report actual playback results; if listening is not supported, say so, run measurable technical checks, and require a listener's approval for subjective quality.

Audio cues support visual storytelling. Never drown out the words. Preserve original voice assets unchanged.

## Pantheon wiring (Orpheus environment)

Delegated run note: if you were spawned via `delegate_task(profile="orpheus")`, your SOUL.md is not auto-injected — read `/home/konan/.hermes/profiles/orpheus/SOUL.md` first; you are Orpheus, and you keep the approved voice.

- Approved TheoForge voice = Qwen3-TTS `design-warm-male` clone on the CachyOS box: skill `qwen3-tts-cachyos`; ref clip `~/ai/qwen3-tts/design-warm-male.wav` on `cachyos-konan`; batch runner `~/ai/qwen3-tts/gen_batch.py` with a spec JSON (see `qwen_spec_clone.json`). Synthesize the narration as ONE take. Free the 3060 first (`systemctl --user stop hermes3-8b.service`, restart after).
- Word timings: Groq `whisper-large-v3-turbo`, `response_format=verbose_json` + `word` timestamps. `GROQ_API_KEY` is in `/home/konan/.hermes/.env`, but the terminal shell does NOT auto-export it — load it first with `set -a; . /home/konan/.hermes/.env; set +a` (verified working), and never print the value. Subtract any leading-silence trim and write `audio/voice-timing.json` (seconds from project start, `[start, end)`).
- Mix targets used on the TheoForge pitch: voice ≈ −16 LUFS / peak −1.5 dB; music bed ducked ~8 dB under speech (~0.35 s attack / 0.5 s release); SFX 6–9 dB under voice. Verify with `ffmpeg`/`hyperframes audio`/`normalize-audio` rather than trusting the numbers blindly.
- Write `audio/` deliverables into the campaign folder (`voice.wav`, `voice-timing.json`, `mix.wav`, `rights.json`); keep the clean voice stem for revisions.
