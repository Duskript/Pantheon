---
name: mkt-ad-creative
description: "Generate ad copy at scale — headlines, primary text, descriptions, RSA variations, creative iteration frameworks for Meta and LinkedIn."
version: 1.0.0
author: Kairos (adapted from coreyhaines31/marketingskills)
license: MIT
metadata:
  hermes:
    tags: [ads, creative, copy, ppc, kairos]
    related_skills: [mkt-ads, mkt-copywriting, humanizer]
---

# Ad Creative Skill (mkt-ad-creative)

## When to Load

When the user needs ad copy variations, RSA headlines, bulk ad copy, creative testing, or ad iterations. Always co-load with mkt-ads for campaign structure context.

## Platform Specs

| Platform | Element | Limit |
|----------|---------|-------|
| Meta | Primary text | 125 chars visible (2,200 max) |
| Meta | Headline | 40 chars |
| Meta | Description | 30 chars |
| LinkedIn | Intro text | 150 chars |
| LinkedIn | Headline | 70 chars |
| LinkedIn | Description | 100 chars |

## Creative Angle Framework

Generate 3-5 variants per audience segment from these angles:

1. **Pain Point** — "Stop wasting time on manual data entry"
2. **Outcome** — "Cut overhead 80% in 90 days"
3. **Social Proof** — "Join 50+ accounting firms already using it"
4. **Curiosity** — "The automation strategy most firms miss"
5. **Comparison** — "Manual vs automated — a real comparison"

## Copy Generation Process

1. Define 3-5 distinct angles
2. For each angle: vary word choice, specificity (numbers > general), tone (command vs question), structure
3. Ensure every headline works independently (RSA format)
4. Pass every variant through humanizer
5. Check against social-ai-tells reference

## Quality Standards

- Specific > Vague (use numbers, timeframes, outcomes)
- Benefits > Features
- Active voice > Passive
- Avoid: unfamiliar jargon, "Best/Leading/Top," all caps, clickbait
- Complement don't repeat (headline and description should add to each other)
