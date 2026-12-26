---
name: mkt-product-marketing
description: "Generate positioning docs from brand KBs — audience definition, ICP, customer language, competitive differentiation."
version: 1.0.0
author: Kairos (adapted from coreyhaines31/marketingskills)
license: MIT
metadata:
  hermes:
    tags: [positioning, audience, icp, marketing, kairos]
    related_skills: [mkt-copywriting, mkt-social, mkt-competitors]
---

# Product Marketing Skill (mkt-product-marketing)

## When to Load

Before writing any content or ads. Establishes positioning, audience, and customer language. All other marketing skills read the output of this skill first.

## Always Do First

Load the relevant brand KB from `~/athenaeum/soulforge/kairos/knowledge/` — it contains the positioning, voice, and audience data needed.

## What This Skill Produces

A positioning document covering:

1. **Target Audience / ICP**
   - Industry, firm size, role/title
   - Primary pain points
   - Decision-making style (accounting professionals: skeptical, risk-averse, evidence-based)
   - Where they spend time (LinkedIn, industry associations, conferences)

2. **Key Differentiators**
   - Automation-first, not AI-first
   - Audit-driven approach (find inefficiencies before automating)
   - Privacy-first infrastructure
   - Built by someone who actually uses the system

3. **Customer Language**
   - Words they use to describe their problems
   - Phrases they respond to
   - Words that trigger skepticism (overpromising, tech jargon, "AI-powered")

4. **Competitive Positioning**
   - What alternatives exist (doing nothing, hiring more staff, generic automation tools)
   - Why TheoForge's approach is different

## Output

Deliver as a brief positioning brief (200-400 words) that other marketing skills reference when creating content.
