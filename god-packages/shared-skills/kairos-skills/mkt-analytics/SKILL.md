---
name: mkt-analytics
description: "Free-tier social media analytics — GA4 setup, UTM tracking, engagement scoring, reporting frameworks for LinkedIn and Facebook."
version: 1.0.0
author: Kairos (adapted from coreyhaines31/marketingskills)
license: MIT
metadata:
  hermes:
    tags: [analytics, reporting, measurement, ga4, social, kairos]
    related_skills: [mkt-social, mkt-ads]
---

# Analytics Skill (mkt-analytics)

## When to Load

When asked about performance measurement, reporting, analytics setup, ROI tracking, or content performance scoring. Also when the user asks "how are my posts doing?"

## Constraint

All analytics on free tiers only. GA4 free, native platform analytics, Looker Studio free, manual spreadsheets.

## Free Analytics Stack

| Tool | Free Features |
|------|---------------|
| LinkedIn native analytics | Post-level engagement, impressions, demographics |
| Meta Business Suite | Page insights, 90-day history, audience data |
| Google Analytics 4 | Website traffic attribution, conversions, UTM tracking |
| Google Looker Studio | Custom dashboards connecting GA4 + manual data |
| Manual spreadsheets | Content scoring, benchmarks, trend tracking |

## UTM Parameter Strategy

Every social post with a link MUST use:
```
?utm_source=linkedin|facebook
&utm_medium=social|organic|paid
&utm_campaign=theoforge-awareness|konan-thought-leadership
&utm_content=post-title-short
&utm_term=topic-category
```

## Key Metrics

### LinkedIn
- Engagement rate: 2-4% good for B2B tech
- Save rate: >1% is strong
- Dwell time: 15+ seconds = excellent

### Facebook
- Organic reach: 1-6% of followers is normal for Pages
- Engagement rate: 1-3% good for B2B Pages
- Video retention: >30% at 15s mark

## Content Performance Scoring

Score = (Weighted Engagement / Impressions) x 100

| Action | Weight |
|--------|--------|
| Save/Bookmark | 5x |
| Share | 4x |
| Substantive comment | 4x |
| Link click | 3x |
| Like/React | 1x |

## Measuring On-Site Lead Magnets (calculators, counters, assessments)

See `mkt-lead-magnets` for the tool itself; this is the measurement side.

- Check for an existing measurement ID before promising a tag: `grep -rhoE 'G-[A-Z0-9]{8,12}'` across the site repo and live pages. No GA4 property means the tag silently no-ops — say so plainly and tell the user what access you need to create one (a Google login; vault/API creds rarely exist). Do not report events as "installed" when they only push to `dataLayer`.
- Bind click/input events to a stable `data-track` attribute, never to the button label. Result-driven CTAs change wording per tier, and keying on text splits one funnel into a fake cliff.
- Minimum event set for a number-revealing tool: `<tool>_total_change` (debounced ~600ms, carries value + tier) and `<tool>_cta_click` (track_id, value, tier, label, section). Dispatch to both `gtag` and `dataLayer.push` so the tag can be added later without rework.
- Ride the derived tier (`hours_tier` etc.) with the lead alongside the raw number so the follow-up email branches the same way the page did.
- UTM capture: read `utm_*`, `gclid`, `referrer` from the URL into hidden inputs on the canonical form so the existing modal serializer picks them up. Don't patch a shared `modal.js` to do this for a preview-only page — live pages load it too. Capture at page level until promotion, then move the map into `modal.js` in one place.
- GA4 sets cookies. On a privacy-first brand site, a cookieless path (post events to the existing lead webhook with an `event_type` field, or Cloudflare Web Analytics for pageviews only) can be the honest fit. Present the options and let the user choose; never install a cookie-setting tag silently.
- Attribution is not blocked when the tag is: UTM + value + tier already in the lead payload means leads are attributable even while on-page completion rate is still blind. Say which one is missing instead of treating both as one gap.
- The anonymous event stream is the population dataset: carry the bucket/answer array alongside the total, not just the total, so you can rank buckets across everyone who computed and compare submitters vs bailers. Never call a population question answerable until a record has been read back from the sink — a dispatcher pushing to `dataLayer` with no listener is no data.
- Don't reuse the lead form handler as the analytics sink: it typically validates name/email/message and may email on each submission, so a debounced input event becomes an email per keystroke. A separate path (e.g. `/events`) appending JSONL and returning 204 is the cookieless pattern, and it needs CORS for the site origin (or `text/plain` body to skip preflight).

## Reporting Cadence

- **Weekly:** Top 3 posts, follower growth, 1 insight
- **Monthly:** Deep dive — best formats, themes, engagement benchmarks, platform comparison
- **Quarterly:** Strategic review — longer trends, channel mix, goal progress
