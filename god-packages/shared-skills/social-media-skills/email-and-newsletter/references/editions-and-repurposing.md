# Editions, repurposing + two worked examples

## Edition structure (scannable, mobile-first)
```
SUBJECT: short, specific, honest (A/B test it)
HOOK: 1-2 lines — why this edition matters now
BODY: one core idea, digestible chunks, subheads + short paragraphs (70% value)
PERSONAL: a short story/POV (20%) — the personality moat
ONE CTA: reply, click, or a soft offer (10%) — not three asks
P.S.: an extra hook / reply prompt (often the most-read line)
```
Win **edition 2** (the weeks 2–3 churn window): make it your single most valuable send.

## Week-ahead modules: sourcing and calendar links
1. **Prove regional coverage and extract one real week.** Open the event source, identify the actual geographic footprint, and check a sample date window in that region’s local timezone. If a readable extract shows only a lineup heading, inspect the raw HTML before calling the calendar empty: fetch it with `urllib.request.urlopen`, extract `<script type="application/ld+json">` blocks, decode with `json.loads`, and walk top-level lists and nested objects such as `@graph` for `Event` records. [ZooBuzz’s Pocatello lineup](https://strategyzoo.com/community/pocatello-business-events/) publishes this markup for Southeast Idaho. Check `name`, `startDate`, `endDate`, `location`, `eventStatus`, and `url`; do not assume all fields are populated.
2. **Verify with the organizer and credit the listing source.** Use organizer pages for current dates, time, venue, eligibility, and RSVP. Treat recurring listings as leads, especially around holidays. Rewrite short factual summaries in your own words and link to both the source and organizer where useful.
3. **Separate RSVP from adding to a calendar.** Offer Google Calendar and a downloadable `.ics` for verified schedule details, with a separate organizer registration link when available. Preserve the source timezone; do not invent a start time or duration. A date-only entry is not evidence of an all-day event: surface on-demand training as a resource, not a scheduled meeting. Omit links that would require guessing schedule details.
4. **Make the other modules actionable.** For grants, bids, or vendor calls, give eligibility and the application deadline with the official link. For deadlines, filter by jurisdiction and business type. For templates, give the reader something usable immediately. Before sending, preview the base issue and a customized edition; check that irrelevant or empty blocks are absent and the preference, booking, and unsubscribe links still work.

## Welcome sequence (retention)
1. Deliver the lead magnet + set the promise (what/when they'll get). 2. Edition 2 = your best work.
3. Milestone recognition + subscriber spotlights turn readers into participants. Respond to every reply.

## The social ↔ email repurposing engine (both ways)
- **Edition → social (1 → a week):** core idea → a short video (`reels-script`/`ai-video`), 3–5
  carousels (`carousel-writer`), 8–10 captions/hooks (`caption-writer`/`hook-writer`), a LinkedIn post.
  Route via `cross-platform-repurposing`; evergreen ones via `content-recycling`.
- **Social → edition:** your best-performing posts/themes (from `analytics-and-reporting`) become the
  next edition's spine. The newsletter is both a **destination and a content hub.**

## Platform cheat-sheet (advisory; choose by goal)
| Goal | Pick | Note |
|---|---|---|
| Newsletter as a business | **beehiiv** | growth + monetization stack; free to 2,500; Stripe-only fee |
| Quick start + discovery | **Substack** | easy, network effects; ~10% cut on paid |
| B2B / personal brand | **LinkedIn native** | discovery + profile integration; pair with an ESP |
| Automation / commerce | **Kit / MailerLite / ActiveCampaign** | tagging, sequences, CRM |
Own your **domain + list** for portability.

## Worked example 1 — signup-driving social + edition (blunt indie-founder voice)
```
SOCIAL (drives signups): "I save freelancers ~30% on tax. Free 1-page checklist + a weekly note. Link in bio." 
EDITION 1 subject: "The 30% rule" -> hook -> the rule + 2 steps (value) -> a short founder aside -> CTA: "reply with your setup".
WELCOME: deliver the checklist; edition 2 = the full system. MEASURE: signups + clicks from the ESP. -> link-in-bio-and-traffic
```

## Worked example 2 — repurpose one edition into a week (warm studio voice)
```
EDITION: "Calm bookkeeping: the one rule we give every client."
-> Reel (the rule, 20s), 1 carousel (the steps), 3 captions, 1 LinkedIn post, 1 Story poll.
SCHEDULE: stagger over the week via scheduling-and-queue -> WoopSocial. BEST POST -> seed next edition.
```

Both: read brand/voice/pillars first; one problem/one reader; capture from social; 70-20-10; loop both
ways; measured by clicks/replies/signups from the ESP (never opens-as-vanity, never fabricated).
