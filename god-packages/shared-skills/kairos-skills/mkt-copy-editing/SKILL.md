---
name: mkt-copy-editing
description: "Seven Sweeps editing framework for social-native copy — clarity, voice, so-what, prove-it, flow, structure, platform-fit."
version: 1.0.0
author: Kairos (adapted from coreyhaines31/marketingskills)
license: MIT
metadata:
  hermes:
    tags: [editing, copy, polish, social, kairos]
    related_skills: [mkt-copywriting, humanizer]
---

# Copy Editing Skill (mkt-copy-editing)

## When to Load

Always after mkt-copywriting generates a draft, before humanizer runs. This is the structured editing pass.

## The Seven Sweeps

Run these in order. After each sweep, if changes were needed, return to clarity and check downstream.

### Sweep 1: Clarity
Can the reader understand the point in 3 seconds?
- Front-load the important info
- One idea per sentence
- Cut jargon or define it immediately
- Check: "Would someone outside the industry get this?"

### Sweep 2: Voice
Does this sound like the right person (Konan / TheoForge)?
- Read it aloud — does it sound natural?
- Check against the brand KB tone dimensions
- Is it too formal? Too casual? Wrong register?

### Sweep 3: So What
Does every claim answer "why should I care?"
- For every benefit/feature, add "which means..."
- Example: "AI-powered analytics... which means you catch errors before they become problems"

### Sweep 4: Prove It
Are claims supported?
- "Trusted by" without numbers → cut or add proof
- Add specificity: timeframes, percentages, examples
- Remove unsubstantiated superlatives

### Sweep 5: Specificity
Is the language concrete?
- "Save time" → "Save 4 hours every week"
- "Many firms" → "47 accounting firms"
- "Better results" → "40% faster close"

### Sweep 6: Platform-Fit
Does this format work on the target platform?
- LinkedIn: 800-1500 chars, professional tone, substantive comments
- Facebook: shorter, warmer, more visual
- Check character limits, format constraints

### Sweep 7: AI-Tell Detection
Does this read like an LLM wrote it?
- Scan for: em dashes (max 1), forbidden words, balanced symmetry, numbered-list-as-default, confession hooks
- Check against social-ai-tells reference
- Pass through humanizer after this sweep
