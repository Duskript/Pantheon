# Voiceover for HyperFrames films

A voiceover changes the whole production: script first, one continuous take, scenes cut on the
spoken words, bed/SFX ducked under the voice.

## 1. Pick the voice route (check, don't guess)

| Order | Route | How to check | Notes |
|---|---|---|---|
| 1 | **Qwen3-TTS on the CachyOS box** | `ssh cachyos-konan` + `qwen3-tts-cachyos` skill | **The approved route**: free, offline, bespoke voice from a prose description (VoiceDesign) then cloned (Base) for the whole script; ~45 s per take on the RTX 3060 |
| 2 | **HeyGen Voice Turbo** | `hyperframes auth status` | Best naturalness + **word timestamps**; **CLI path is gated to HyperFrames Pro** — see below |
| 3 | **ElevenLabs** | `$ELEVENLABS_API_KEY` present | Widely rated the most natural, non-AI-sounding; needs a key; no word timestamps |
| 4 | **Kokoro-82M (local)** | always available | Free, offline, fast; **scratch/timing only — not shippable** (see taste gate) |

**Qwen3-TTS is the default for any real delivery.** Design a bespoke voice once (VoiceDesign), keep
that take as the reference clip and clone it (Base) for every line so the timbre never changes; see
the `qwen3-tts-cachyos` skill for the install, the GPU-conflict window and the clone spec.

`hyperframes tts` only runs Kokoro; it takes no `--provider` and no `--words`. If HeyGen is not
usable and the user wants max naturalness, say so in one line and let them pick — do not silently
fall through to a different voice.

### Voice taste gate (Konan)

Stock Kokoro voices are **not acceptable as the final narration**. Konan's reaction to both
`am_michael` and `af_heart` on a real take: the most common TTS voices, they "automatically scream
AI". So:

- Never ship a Kokoro take as the voiceover; use it for timing/scratch only, and say so.
- **The approved voice: the Qwen3-TTS "design-warm-male"** — warm, grounded American male, late 30s,
  slightly raspy, conversational ("founder across a table, no announcer polish"). VoiceDesign samples
  a fresh timbre per call, so keep a good design take as the reference and clone it for the script.
- Before a delivery render, land a real voice and let him hear the provider's take: Qwen3-TTS
  (default), ElevenLabs (free-tier key), HeyGen Voice Turbo, or another natural provider.
- When proposing voices, name the provider and the specific voice, and attach audible samples.

### When the wanted voice is HeyGen

A signed-in Free account (device flow: `hyperframes auth login --device`, approve at
`https://app.heygen.com/oauth/device`) lists 60+ Starfish / Voice-Turbo voices, but **every
generation call is refused**: `hyperframes media-use generate --type voice …` and
`node <media-use>/audio/scripts/heygen-tts.mjs …` both return *"this is a HyperFrames Pro feature;
nothing was charged"*. The gate is the plan, not the voice — don't retry other voice ids; check
`hyperframes media-use voices` (clones) once in case the workspace has one.

Ways to actually get a HeyGen voice, cheapest first:

1. **HeyGen web app** — the person generates the take in their own signed-in account (the free plan
   includes a small monthly Voice Turbo allowance on the website) and hands back the MP3; drop it in
   `assets/` and treat it as a supplied recording.
2. **HeyGen API key** — `hyperframes auth logout`, then `echo $HEYGEN_API_KEY | hyperframes auth
   login --api-key`; explicit keys bill API credits instead of the HyperFrames plan.
3. **HyperFrames Pro** — `hyperframes billing subscribe` (hyperframes.studio/pricing); unlocks CLI
   voice generation plus credits. Only when the person chooses to pay.

Once a route is open the CLI shape is
`hyperframes media-use generate --type voice --script "…" --voice <id|English> --out assets/voice/x.mp3`
(`--voice` takes a voice id or a language name and never swaps voices on error).

### Local Kokoro setup (one-time)

```bash
python3 -m venv ~/.hermes/tts-venv
~/.hermes/tts-venv/bin/python -m pip install --upgrade pip
~/.hermes/tts-venv/bin/python -m pip install kokoro-onnx soundfile
```

- Every `hyperframes tts` call then needs the venv interpreter:
  `HYPERFRAMES_PYTHON=$HOME/.hermes/tts-venv/bin/python hyperframes tts "<text>" --voice am_michael --speed 0.95 -o take.wav`.
- Without `HYPERFRAMES_PYTHON` the CLI fails with *"The kokoro-onnx package is not installed… point
  HYPERFRAMES_PYTHON at a venv python that has them"*.
- Every voice in `hyperframes tts --list` (`af_heart`, `af_nova`, `af_sky`, `am_adam`, `am_michael`,
  `bm_george`, `bf_emma`, …) is stock Kokoro — intelligible and clean, but **scratch use only**
  (see the voice taste gate above).
- Speed **0.95** (0.9–1.0) gives a relaxed editorial pace; 1.0+ starts to sound rushed for narration.
- Kokoro returns no word timings and no caption data.

## 2. Write for the ear (this is what makes it smooth)

Konan's bar is *natural, smooth and flowing* — that is a writing property before a TTS setting.

- **One continuous take**, not one clip per scene: prosody carries across sentences. Place scene
  boundaries from the audio afterwards.
- Contractions everywhere (`doesn't`, `It's`, `We'll`); a TTS reading full forms sounds like a
  newsreader.
- One idea per sentence, ~12 words or fewer; use em dashes and commas where the breath should run
  on instead of a full stop.
- Spell numbers and symbols the way they are spoken (`seven point two hours a week`, `nearly four
  working days`) even though the screen shows `7.2`.
- When the film has a 3-step sequence, give the three words their own full stops — a deliberate
  rhythm break in the middle of an otherwise flowing read.
- Close on the brand tagline as its own short sentence after a breath (TheoForge: **From Ask to
  Done**), then hold that end card long enough to read (≥2 s on screen).
- Draft lives with the project (`vo-script.md`): narration + a beat map of spoken anchor → scene.

## 3. Verify and time the take (no ears needed)

Transcribe the take back with Groq `whisper-large-v3-turbo` through the OpenAI-compatible
`/audio/transcriptions` endpoint (multipart: `file`, `model`, `response_format=verbose_json` or
`word` granularity), signing with the Groq credential Hermes already holds in its env — read it via
the tool's normal env lookup, never hard-code or echo it.

- If the transcript matches the script, the take is intelligible — quote that as the check.
- `verbose_json` returns per-word `start`/`end`: use it to place every scene cut on the spoken word
  and to drive a captions track. Kokoro has no timings of its own.
- Quick level check: `ffmpeg -hide_banner -i take.wav -af volumedetect -f null -` (expect mean around
  −22 dB, peak ≈ −1.5 dB before mixing).
- Deliver voice samples to Konan as audible files (MEDIA path), in two voices, with an A/B/C ask
  (recommended option first).

## 4. Re-time the film to the voice

1. Generate the full narration first; note per-sentence durations from the word timestamps.
2. Set each scene host's `data-start` / `data-duration` from the spoken anchors (leave 0.3–0.6 s
   after a sentence lands before the next cut; add breathing room before the tagline).
3. Update the root `data-duration` to the new total and re-cut the bed: a stale bed WAV ends early
   and the film goes silent — regenerate it at the new length (deterministic stdlib generator) or
   loop/pad it in the generator.
4. Move the SFX cues (whoosh on the cut, hit on the landed word, tick run on the counter) to the
   new timestamps.
5. Keep every line's on-screen hold ≥ 0.5 s + 0.3 s per word, last line ≥2 s — `line_unread` reads
   the *visual* text timing, independent of the VO.

## 5. Mix rules

| Layer | Level | Notes |
|---|---|---|
| Voice | ≈ −16 LUFS integrated, peak ≈ −1.5 dB | the loudness anchor |
| Bed / music | ~8 dB below voice, ducked under speech | duck envelope 0.35 s attack / 0.5 s release |
| Hits / whooshes / ticks | 6–9 dB under voice | never mask consonants |

- Audio clips sit on the root: `<audio id="snd-…" src="assets/voice/…" data-start="…" data-duration="…" data-volume="1"></audio>` — the `id` is mandatory (an `<audio>` without one is dropped from the mix).
- A placed voice file counts as media in the project; `hyperframes media-use` / `hyperframes transcribe`
  or the audio engine can build captions from it, but a straight `hyperframes tts` take + whisper
  timestamps needs no extra install.
- After rendering, probe the result (`ffprobe` for the audio stream + `ffmpeg -af volumedetect`) and
  state the measured levels.

## Pitfalls

- **Don't synthesize scene-by-scene clips** then butt them together — the prosody resets every cut
  and it sounds robotic. One take, then cut the picture to it.
- **Don't ask Konan to "listen and tell me if it's good" as the only check** — transcribe it back
  first and report that it matched.
- **A changed film length invalidates the bed/SFX cues** — regenerate the bed and re-place every
  cue before rendering; a stale bed leaves the tail silent.
- **Kokoro speed is the only pacing knob in the CLI** — if a scene's VO runs long, rewrite the line
  (shorter clause), not the speed, unless the whole film feels rushed.
