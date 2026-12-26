---
name: mkt-social
description: "Generate platform-native social media content for LinkedIn and Facebook — hooks, formats, engagement strategies, and repurposing workflows."
version: 1.1.0
author: Kairos (adapted from coreyhaines31/marketingskills)
license: MIT
metadata:
  hermes:
    tags: [social, linkedin, facebook, content, kairos]
    related_skills: [mkt-copywriting, humanizer, mkt-content-strategy]
---

# Social Content Skill (mkt-social)

## When to Load

Load this skill when writing social media content for:
- Konan's personal LinkedIn
- TheoForge LinkedIn company page
- TheoForge Facebook company page

Also trigger when the user mentions: "LinkedIn post," "Facebook post," "social content," "post idea," "what should I post," "content calendar," "engagement post," "carousel," "Reel script," "video hook," **"need a graphic," "image for post," "social graphic," "visual spec," "FLUX prompt," "template for social."**

## Always Do First

### Step 1 — Load the correct brand KB (if available)

Before creating any content, attempt to load the correct brand KB:
- `brand-konan.md` — for Konan's personal LinkedIn
- `brand-theoforge-linkedin.md` — for TheoForge company LinkedIn
- `brand-theoforge-facebook.md` — for TheoForge Facebook

**If the KB file doesn't exist:** fall back to the inline voice guidelines below. Do not skip voice calibration entirely — use these self-sufficient fallbacks. Do not depend on the `social-content-pipeline` skill (it may not be installed).

**Where the KBs actually live:** this skill ships without a `references/` dir; the existing brand KBs are archived at `~/.hermes/profiles/kairos/skills/.archive/kairos-pipeline-references/references/` (`brand-konan.md`, `brand-theoforge-linkedin.md`). There is **no `brand-theoforge-facebook.md`**, so a TheoForge Facebook draft runs on the inline Facebook fallback below — and the missing KB gets reported in the output so Konan knows the gap is still open. A new KB is written from the template at `.archive/brand-kb-creation/references/brand-kb-template.md`.

  - **LinkedIn (Konan personal):** Thought-leader, professional, insight-driven. First-person experience, contrarian where earned. "Here's what I learned" — not "here's what you should do."
  - **LinkedIn (TheoForge company):** B2B professional, problem-first. Speaks to firm owners and operators. Focus on the business case, not the feature list.
  - **Facebook (TheoForge company):** Warm, community tone, small-business accessible. Benefits-first, conversational, less formal than LinkedIn. Think "fellow business owner sharing what works" not "expert dispensing wisdom."

Report which KB was missing in your output so Konan knows the gap exists and a brand KB can be created.

### Step 2 — Load link targets

Link targets define what product URLs are available for the current brand. Try in order:

1. **Brand KB** — may contain product links section
2. **User's instructions** — the user may specify link targets inline with the request
3. **Web scrape** — extract the main site URL and sub-pages from `theoforgesolutions.com` (or whatever domain the brand uses)
4. **`references/link-targets.md`** — if present (e.g., from a `social-content-pipeline` skill or local reference), use it as a catalog

Report which approach was used and any gaps found.

### Step 3 — Ad-specific add-on

If writing ad copy, also load `mkt-ads` and `mkt-ad-creative`.

### Step 4 — Load brand KB template if creating new KBs

If you need to create a brand KB that doesn't exist yet, load `kairos/mkt-social/references/brand-kb-template.md`. It defines the structure for a complete brand KB so you can ask Konan targeted questions rather than dumping a blank request.

### Step 5 — Calibrate on the last real draft for that surface

The brand KB states the voice; the newest draft is what it sounds like. Before writing, read the most recent `<surface>-<date>-draft.md` in `~/athenaeum/soulforge/rheta/output/` (e.g. `*-tli-*-draft.md` for TheoForge LinkedIn). It carries the sentence-case operator voice, the CTA shape and the platform-notes conventions, and matching it lands first try where re-deriving the voice from the KB alone does not.

**Tier outranks the brief's wording.** A `soft` post leads with value and never names the offer or shows a price, even when the brief's angle says to close by naming it — write the same move with the offer unnamed ("we map the week and name the one step to remove first"). Tier and CTA rules: `kairos/social-content-pipeline/references/consolidated-social-workflow.md` §3 and §5 where that skill is installed.

## Core Workflow

1. **Identify the presence** — Konan personal, TheoForge LinkedIn, or TheoForge Facebook
2. **Load the correct brand KB** — voice calibration
3. **Define the goal** — awareness, engagement, lead gen, thought leadership, community
4. **Choose the format** — text post, carousel, video, poll, document, image
   - **If format is image or carousel:** also load `references/social-visual-spec-pattern.md` for the template system, swap-zone layout, and FLUX prompt generation guidance.
   - For image-based posts, the deliverable expands to include: template variant (A-Dark Hero / B-Photo+Overlay / C-Light Card / D-Workflow), headline text on image, and FLUX-compatible prompts if generative image creation is in scope.
5. **Write the hook** — first 2 lines determine if people keep reading
6. **Write the body** — platform-appropriate length and structure
7. **Pass through mkt-copy-editing** — Seven Sweeps for social
8. **Pass through humanizer** — strip AI-isms, add natural voice
9. **Check against social-ai-tells** — platform-specific no-AI-tell rules
10. **Deliver** — draft + format recommendation + timing + hashtags + engagement plan
11. **If format is image or carousel: add visual spec to deliverable** — see `references/social-visual-spec-pattern.md`. Append to the output format: template variant, swap-zone content (headline text on image, subhead, tag), and FLUX prompts if generating images.

## Hook Formulas

### LinkedIn
- **Curiosity:** "I was wrong about [common belief]. Here's what I learned:"
- **Story:** "Last week, a client showed me their workflow. I counted 14 manual steps. There should have been 3."
- **Contrarian:** "Unpopular opinion: most AI solutions for accounting are overengineered. Here's what works:"
- **Question:** "What's the one task in your firm nobody questions because 'that's how it's always been'?"
- **Value:** "How to cut manual data entry by 80% without buying expensive software:"

### Facebook
- **Relatable:** "Running a business is 90% paperwork, 10% actually doing the work."
- **Quick win:** "One automation that saved a bookkeeper 8 hours a week:"
- **Curiosity:** "We asked 10 accounting firms their biggest time-waster. All said the same thing."
- **Observation/Reflection:** "What if [common assumption]? Somewhere along the way, the thing that was supposed to help became its own problem." Or: "[Number] tools your team logs into before 10am. That's not efficiency — that's overhead."

## Platform Rules

**LinkedIn:** External links reduce reach 60% — put in first comment. Dwell time is strongest signal. Best times Tue-Thu 7-9am. Always reply within the first hour.

**Facebook:** Pages get 1-6% organic reach. Native video highest reach. Link posts lowest — post natively. Reply within the first hour. Best Wed-Fri 9-11am.

**Sharing someone else's video on a Page:** link it in the body as a native Facebook link (`first_comment` stays empty — Facebook has no reach penalty worth hiding it for, and the phone drainer never posts a comment). Never re-upload a third party's video. Credit the source channel and attribute any figure the video itself attributes ("according to <publication>") to that publication, not to the video.

## Output Format

### For text/video/poll/document posts:

```
**Presence:** [Konan / TheoForge LinkedIn / TheoForge Facebook]
**Format:** [Text / Carousel / Video / Poll]
**Goal:** [Engagement / Awareness / Lead gen]

[Content]

**Timing:** [Day and time]
**Hashtags:** [#tag1 #tag2]
**Engagement plan:** [What to do after posting]
```

### For image / carousel posts (add visual spec block):

```
**Presence:** [Konan / TheoForge LinkedIn / TheoForge Facebook]
**Format:** Image [Template: A-Dark Hero / B-Photo+Overlay / C-Light Card / D-Workflow]
**Goal:** [Engagement / Awareness / Lead gen]

**Visual layout:**
- **Tag:** [category label]
- **Headline:** [text on image]
- **Subhead:** [text on image, or skip]
- **Background:** [photo / abstract texture / gradient / workflow diagram]

**FLUX prompt:** (if generating)
[prompt text, including brand HEX values]

[Content — post body text]

**Timing:** [Day and time]
**Hashtags:** [#tag1 #tag2]
**Engagement plan:** [What to do after posting]
```
