---
name: mkt-copywriting
description: "Write social-native marketing copy for LinkedIn and Facebook — hooks, frameworks, short-form structures, CTAs."
version: 1.0.0
author: Kairos (adapted from coreyhaines31/marketingskills)
license: MIT
metadata:
  hermes:
    tags: [copywriting, hooks, social, linkedin, facebook, kairos]
    related_skills: [mkt-social, mkt-copy-editing, humanizer]
---

# Copywriting Skill (mkt-copywriting)

## When to Load

When writing any social post, ad copy, or short-form content. For long-form landing page copy, defer to Rheta.

## Always Do First

Load the correct brand KB for voice calibration. Load mkt-product-marketing first if positioning context is needed.

Brand KBs live in the global `kairos/mkt-social` skill's references folder (`brand-konan.md`, `brand-theoforge-linkedin.md`, `brand-theoforge-facebook.md`, `link-targets.md`), found with `find ~/.hermes -path '*mkt-social*' -name 'brand-*.md'`; the profile copy may not carry those files.

## Social Copy Frameworks

### Hook-Stack Framework (Short Form)
1. **Hook** — First 2 lines, stops the scroll
2. **Context** — 1-2 sentences setting up the situation
3. **Insight** — The actual point
4. **Proof** — Specific example, number, or story
5. **CTA** — What to do next

### Problem-Agitation-Solution (PAS)
1. **Problem:** "Most accounting firms waste 40+ hours on manual data entry every month."
2. **Agitation:** "That's time you could spend on client relationships. Instead, you're chasing spreadsheets."
3. **Solution:** "We build automations that handle the data so you can handle the people."

### Curiosity Gap
1. **Statement:** "I cut 80% of my manual workflow."
2. **Gap:** "Not with AI. Not with a bigger team. With something most people overlook."
3. **Reveal:** "An audit. Before automating anything, we found 14 steps that shouldn't exist."

## LinkedIn-Specific Frameworks

### The Lesson Post
"I learned [something] the hard way. Here's what happened: [story]. Here's what I'd do differently: [lesson]. What would you add?"

### The Question Post
"[Provocative question]? I've been thinking about this because [context]. My take: [opinion]. Curious what others think."

### The Observation Post
"I keep seeing [pattern] in [industry]. Most people react by [common response]. But I think the real issue is [deeper insight]. Here's why: [explanation]."

## Facebook-Specific Frameworks

### The Quick Win
"One thing that saved us [time] this week: [specific tactic]. Try it."

### The Conversation Starter
"[Relatable pain point]. Who else deals with this?"

## Anti-Patterns (Do Not Use)
- "In today's [X] landscape" — ever
- "Let me share [N] strategies" — default structure
- Balanced 3-bullet symmetry — vary the list
- "I almost didn't post this" — just post it
- Overly perfect story arcs — real life is messier

## Headline & CTA Rules

- **Don't coin a unit the reader has to define first.** A made-up unit name spends the headline on a definition and reads gimmicky; use the plain descriptive phrase and let a one-line definition name its parts. A word the page already uses for the problem can carry the concept without a new noun.
- **Echo the reader's own number in the CTA** when the page just computed one ("Get those 6.2 hours back →"); a generic "Ask us how we can help" is the one string that ignores what they just did. Below a meaningful threshold, fall back to the generic label.
- **Fit the CTA to the result tier.** A high result that implies the offer can hand that time back is a promise it can't keep — that lead gets a different next step and its own label.
- **A footnote must not contradict the offer card below it** — if the assessment is paid, don't write a line that implies it's free.
- **Copy that computes must be exact** — if the page shows arithmetic, the lines sum to the total and an integer never renders as `1.0`.
- **Tier `none` outranks the brand KB's "we" voice.** On a community surface whose KB says use "we/us", a tier-`none` free-tool or awareness post carries no company mention at all — write it as a peer sharing a find: credit the author in the first two lines ("Found this, not mine"), name the tradeoff honestly, and let the native link close the body on Facebook.

## Post-Humanization

Every piece passes through mkt-copy-editing then humanizer before delivery.
