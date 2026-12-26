# Travel Gems — Brand Book

**Version** 1.0 · 2026-12-25
**Owner** Erica Barrus, Travel Gems (affiliate of Fora Travel)
**Built from** the live site `https://travelgemid.com` (home, `/guides/`, `/guides/paris-travel-insurance/`, fetched 2026-12-25) + the delivered logo artwork + Erica's own brand email (Oct 2026).
**Companion doc** `DESIGN.md` — the page-level build spec that enforces this book on every new page.

> Rule of the book: **the live site is the source of truth.** Where a written note and the live site disagree, the live site wins and the note gets corrected here.

---

## 1. Brand at a glance

| | |
|---|---|
| **Business** | Travel Gems — boutique travel advisory in Pocatello, Idaho |
| **Person** | Erica Barrus, Fora Certified Travel Advisor |
| **Affiliation** | Affiliate of Fora Travel (never "Fora Travel" itself) |
| **Domain** | travelgemid.com |
| **Phone** | (208) 589-7998 |
| **Email** | erica.barrus@fora.travel |
| **Fora profile** | foratravel.com/advisor/erica-barrus |
| **Review standing** | 5.0 average · 5 reviews on Fora Travel (pulled 2026-12-16) |
| **Site tagline (title tag)** | *Travel Gems — Fora travel advisor in Pocatello, Idaho* |

**One-line positioning (verbatim from the live homepage):**

> Your next trip, planned by someone who actually knows you.

**The promise, in Erica's own voice (live hero lede):**

> I'm Erica. I help families, couples and groups travel further with less hassle — real recommendations, real prices, and a person who picks up the phone when a flight goes sideways.

**The three lanes (live hero anchor):** `Couples · All-inclusive · Group travel`

**What the brand is for:** turning curiosity into a *conversation*. Every page earns one action — a five-field inquiry into Erica's inbox. The site is not a booking engine, not a brochure, not a blog with a logo on it. Nothing is booked or charged on the site.

---

## 2. Name, mark and naming rules

Two forms exist on purpose — do not "fix" either:

| Form | Where it appears |
|---|---|
| **Travel Gem** (singular) | The logo wordmark, page `<title>` suffix on sub-pages ("Travel Guides — Travel Gem"), `thanks.html` |
| **Travel Gems** (plural) | The written business name: homepage `<title>`, meta description, footer, compliance line, email signature |

Rules:

1. **Written copy uses "Travel Gems."** The mark itself says "Travel Gem" — that's the artwork, leave it.
2. **Never shorten to "TG" or "TravelGem"** in copy or filenames meant for a reader. Domain stays `travelgemid.com`, one word, lowercase.
3. **Never call it a travel agency.** It is a *travel advisory* / Erica is a *Fora Certified Travel Advisor* — she is affiliated with Fora, she is not Fora, and she does not sell as a tour operator.
4. **The Fora relationship is always stated, never implied.** See §9.

---

## 3. Logo system

### 3.1 The mark (client-supplied colour artwork — `logo_color.jpg`, 3695 × 2994)

A vertical lockup in three tiers, on white, light-ground only:

1. **Emblem** — two tapered black crescent arcs forming a broken circle (a globe/horizon opening outward). Inside: a black palm silhouette, a yellow half-sun with seven rays, two black gull silhouettes, a black passenger jet breaking out of the ring at the upper right, a royal-blue → sky-blue → aqua ribbon sweeping like a wave or coastline, and a large faceted **pink diamond** anchoring the bottom (white negative-space facets over a pink-to-magenta gradient).
2. **Wordmark** — "Travel Gem" in a high-contrast calligraphic script with looped capitals (T with a left swash; G with a long descender loop), filled with a plum → magenta gradient.
3. **Compliance line** — "an Affiliate of Fora Travel", set in a small black sans, wide tracking.

**Measured artwork colours** (sampled from the file, not described):

| Role | Value | Notes |
|---|---|---|
| Signature pink | `#F8A0F0` / `#F888F0` | the gem facets and the light end of the wordmark; *"a midway soft pink, but not as bold as a hot pink"* — Erica |
| Plum | `#682B6A` | wordmark gradient, dark end |
| Lavender gray | `#7A6A94` | transition tone in the wordmark |
| Aqua | `#88F8E8` | wave ribbon tip |
| Ribbon blues | `#0611FF` / `#63B4F2` | royal blue lower ribbon, sky blue upper ribbon |
| Yellow | `#F8F800` | sun + rays |
| Black | `#181818` | silhouettes, arcs, compliance line |
| Ground | `#FFFFFF` | white, baked into the artwork |

**This is the brand's own colour family.** The earlier teal `#0FA3A3` in the website brief is retired — it came from an internal draft, not from Erica.

### 3.2 The web mark (what the site actually serves)

`/assets/travel-gem-logo-{360,700,1400}w(-v2).png`

- Same emblem + wordmark, **re-cut with true transparency and the "an Affiliate of Fora Travel" line removed.** The compliance statement is carried by the footer text instead ("Travel Gems is an affiliate of Fora Travel."), so the mark stays legible at 120 px.
- The affiliate line remains part of the *source* artwork: for print, PDFs, vendor handoff, email signatures and anything where the footer text isn't guaranteed, use the full lockup.

### 3.3 Usage rules (verified against the artwork)

| Rule | Why |
|---|---|
| **Light grounds only** — ivory `#FBF8F4`, sand `#F2EAE1`, or white | The black line art, the birds and the compliance line vanish on ink `#1A1714`. No reversed version exists. Never place the lockup on the rose band, the ink band, or a photo. |
| **Minimum width 120 px desktop / 100 px mobile** (116 px in the footer) | Fine facet lines, sun rays and the tagline break down below that. |
| **Never crop, recolour, outline, shadow or re-typeset** the wordmark | It's artwork, not a font. |
| **Never set "Travel Gem" in a script font** to imitate the logo | The site's own serif (Fraunces) is the display face. |
| Clear space ≥ ¼ of the diamond's height on every side | Protects the tapered arcs and the plane's wingtip. |
| On the ivory ground keep it flush left in the header, with the nav right | That's the live header lockup. |

**File inventory**

| File | Use |
|---|---|
| `~/erica-logos/logo_color.jpg` (and `~/erica-logos/travel gem/`) | Client's colour lockup, full compliance line — master for print/PDF |
| `~/pantheon/shared/clients/travel-gem/logo6.{ai,eps,pdf,svg,png,jpg}` | **Monochrome grey `#A1A1A1` placeholder** — the only vector file. Print only, and only if a vector colour file is still missing |
| `~/athenaeum/Codex-God-Iris/concepts/travel-gems/assets/travel-gem-logo-{1400,700,360}w.png` | Transparent web crops (emblem + wordmark, no tagline) |
| `/assets/travel-gem-logo-{360,700,1400}w-v2.png` (site) | What the live header and footer load |

**Still open:** a **vector colour lockup** (AI/EPS/SVG) has never been received; everything colour is JPEG/PNG. Request it before any print or signage job.

---

## 4. Colour

### 4.1 The system

Warm paper, ink type, one rose accent pulled from the gem. No blue, no teal, no green, no second accent — the logo's sun-yellow and aqua exist only inside the artwork.

| Token | Hex | Role | Contrast on ivory |
|---|---|---|---|
| `--ivory` | `#FBF8F4` | Page canvas (70% of every screen) | — |
| `--sand` | `#F2EAE1` | Alternating section band, recessed cards | — |
| `--sand-2` | `#EDE3D8` | Deeper sand, rare | — |
| `--ink` | `#1A1714` | Headlines, body, primary button fill | **16.9 : 1** ✓ |
| `--muted` | `#6E655B` | Secondary copy, footer links, form labels | **5.4 : 1** ✓ |
| `--faint` | `#9C9184` | Meta, form notes, credits | 2.9 : 1 ✗ — small print only |
| `--rose` | `#D98A9E` | The accent: decorative rules, the 1px eyebrow rule, the Group-travel band, stars | 2.5 : 1 — never body text |
| `--rose-500` | `#B25C72` | Hover/focus partner (button hover, input focus, callout border) | 4.3 : 1 — large text/hover only |
| `--rose-600` | `#9E4A5F` | Accent text: eyebrows, tags, links, focus ring | **5.5 : 1** ✓ |
| `--line` | `#E7DED3` | Hairline borders, dividers | 1.3 : 1 (structural only) |
| `--white` | `#FFFFFF` | Card faces, chips | — |

Supporting inks already in use: `#3B342C` (lede / body on sand — 11.6 : 1), `#2C261F` (nav links), `#241F1A` (pull quotes), `#2A231D` (body on the rose band — 6.0 : 1), `#C9C2B8` (body on ink), `#9A9288` (placeholder on ink). Form success: surface `#EDF6EF`, border `#BFE0C6`, text `#1E4A2A`.

### 4.2 Ratio

Paper 70% · white card faces 20% · ink 8% · rose ≤ 3%. Rose is a spice: an eyebrow, a rule, a dot, a star row — and exactly **one** large rose moment per page (the Group travel band on the home page). Same for the ink band (newsletter). A page with two loud bands has broken the system.

### 4.3 Rules

1. **No new colours.** A new page uses the tokens above. If a page seems to need a new colour, it doesn't — it needs a different layout.
2. **Rose never sits under body copy**, except on the Group-travel band where the ink is `#2A231D`.
3. **`--faint` is for non-essential print**; if it carries meaning, use `--muted`.
4. The older **teal** `#0FA3A3`, sand-and-gold proposal in `website-brief.md` is dead — do not resurrect it.

---

## 5. Typography

| Role | Face | Weights | Notes |
|---|---|---|---|
| **Display / editorial** | **Fraunces** (variable serif, roman + italic, 300–700) | 400, italic 400 | Headings, the `.lede`, pull quotes, the step numerals, the fees headline. `letter-spacing: -0.01em` to `-0.025em`. Self-hosted woff2 at `/assets/fonts/`. |
| **UI / body** | **Public Sans** (variable sans, roman + italic, 300–800) | 400 body · 500 nav · 600 labels/buttons/eyebrows · 700 footer heads | Everything functional: nav, buttons, labels, eyebrows, tags, body, meta. |
| **Logo only** | the script wordmark | — | Never a text face. |

Fallbacks: `Georgia, 'Times New Roman', serif` and `'Helvetica Neue', Arial, sans-serif`.

**Scale (as shipped):**

| Token | Size | Line-height | Tracking |
|---|---|---|---|
| `display-xl` | `clamp(2.5rem, 1.35rem + 4.6vw, 3.9rem)` | 1.04 | -0.025em |
| `display-l` | `clamp(1.95rem, 1.3rem + 2.5vw, 2.6rem)` | 1.10 | -0.02em |
| `h3` | 1.5rem | 1.25 | -0.01em |
| `lede` (Fraunces) | `clamp(1.12rem, 1rem + .5vw, 1.3rem)` | 1.55 | 0 |
| body | 16px | 1.65 | 0 |
| small | 14px | 1.5 | 0 |
| eyebrow | 12px, 600, uppercase | — | 0.14em · `--rose-600` · preceded by a 22px rose rule |
| nav link | 13px, 500, uppercase | — | 0.05em · `#2C261F` |
| button | 14px, 600, uppercase | 1 | 0.02em |
| footer heading | 12px, 700, uppercase | — | 0.10em |
| tag / chip | 11.5–13px, 600, uppercase | — | 0.08em |

**Rules:** one `display-l` per section, never two; the eyebrow always sits above the heading, never below; body copy never exceeds ~65 characters a line (`.sec-head` and `.lede` cap at 760px / 600px); no third typeface — the stale `Playfair Display`, `Source Sans 3`, `Montserrat` and `Lato` references on the server are legacy and must not be used.

---

## 6. Voice & tone

Erica is the brand. Write as her, first person, to one traveler.

**Do**

- **Plain numbers.** "five fields", "20–30 minute call", "3–10 days", "the 2 a.m. flight-delay texts", "$10,000 week in Paris".
- **Short declaratives with a human edge.** "You pack." · "That's my favorite kind of hard."
- **Em dashes and contractions**, the way she talks.
- **Honesty as a feature.** "If a trip isn't worth your money, I'll tell you before you spend it." · "Change anything; it's a draft, not a contract."
- **Name the traveler's feeling, then the fix.** "Traveling as a group? That's my favorite kind of hard." · "none of the group-chat chaos."
- **Say no in plain words.** "No pressure and no obligation."

**Don't**

- No corporate or agency-speak: *solutions, curated journeys, bespoke experiences, leverage, seamless, elevate*. (Live copy says "custom", "real prices", "planned".)
- No hype punctuation in site-written copy. Erica's own bio paragraphs carry a few exclamation marks — leave those as her voice; do not add more.
- No travel-cliché filler: *wanderlust, unforgettable, bucket-list* (one "bucket-list journey" survives in her bio — don't multiply it).
- No claims that can't be kept: never "guaranteed", "best price", "cheapest", "always", "we'll beat any quote".
- Never speak as Fora; never speak as a booking site.
- Never ask the reader to "book now" — the invitation is to *start planning*.

**Sample lines that define the voice**

> "Real trips. Unfiltered notes."
> "A Fora Certified Travel Advisor — and a real person on the other end."
> "What happens after you reach out."
> "Tell me the dream." · "A real conversation." · "Your custom plan." · "Book & go."
> "One *honest* conversation first."
> "Traveling as a group? That's my favorite kind of hard."
> "I read every message myself."

---

## 7. Positioning & message architecture

**Positioning statement**

> For couples, families and groups who want a real trip without the hassle, Travel Gems is the Fora-affiliated travel advisory where the plan comes from a person who knows you — real recommendations, real prices, and someone who picks up the phone when a flight goes sideways.

**Message pillars (in priority order — every page should carry at least one)**

| # | Pillar | Proof line from live |
|---|---|---|
| 1 | **A person, not a portal** | "planned by someone who actually knows you" · "a real person on the other end" · "I read every message myself" |
| 2 | **Zero pressure, zero obligation** | "No obligation, no pressure — just a conversation." · "nothing gets booked until you love the plan" |
| 3 | **Honest prices** | "real recommendations, real prices" · "If a trip isn't worth your money, I'll tell you before you spend it." |
| 4 | **Group travel is the specialty** | "Traveling as a group? That's my favorite kind of hard." · "One point of contact · One itinerary for everyone · Zero group-chat chaos" |
| 5 | **She stays on duty** | "I handle the bookings, the changes and the 2 a.m. flight-delay texts." |

**Service menu (as the site names it)**

- Couples travel · All-inclusive getaways · Group travel
- Family reunions · milestone birthdays · church & team retreats · destination weddings · stay-and-play golf trips
- African safaris · Disney family vacations · cruises · quick weekend getaways · bucket-list trips abroad · regional US trips (Idaho, Montana, Wyoming)

**The process (canonical, 4 steps — same wording everywhere)**

| 01 | 02 | 03 | 04 |
|---|---|---|---|
| **Tell me the dream** — five fields, two minutes | **A real conversation** — 20–30 min call or a long email thread | **Your custom plan** — day-by-day, real prices, 3–10 days | **Book & go** — bookings, changes and the 2 a.m. texts handled |

**Social proof:** the five Fora reviews, quoted verbatim (Sheila B., Bryan D., Calob M., Joanna Y., Jessica M.) with the source line "Reviews from Erica's Fora Travel profile." Never edit a review's words; never invent one; never show a review without permission on file.

**Audience:** couples and families (driven by referral and Instagram), plus group organisers — the one person who ends up herding everyone. Local roots in Pocatello, Idaho matter to them.

---

## 8. Imagery

- **Real photography only.** No AI-generated destinations, ever. A synthetic beach destroys the credibility play.
- **Two image families:** (a) **destination** — wide, warm, one iconic subject, 4:5 postcard crop in the hero and 16:9 in cards; (b) **group** — people together, unposed, real.
- **The portrait is the trust asset.** Erica's Fora advisor photo appears in About at 2:3, `object-position: 50% 20%`, in a rounded 16px frame with a hairline border.
- **Treatment:** rounded corners (14–16px), a soft radial darkening on the edges (`radial-gradient` overlay), the site shadow — never filters, never duotone, never the rose overlay.
- **Credits are mandatory** when the photo is not Erica's: the footer carries a `Destination photos:` and `Group travel photos:` line naming each author and licence (currently Wikimedia Commons CC BY / CC BY-SA). A new photo without a credit line does not ship.
- **Placeholder gradient "art" panels** (`.art-amalfi`, `.art-iceland`, `.hero-art` …) exist in the CSS from the pre-photo build. Accepted for internal mockups only — never on a public page.

---

## 9. Compliance & legal (non-negotiable)

1. **Affiliate disclosure, in the footer of every page:** *"Travel Gems is an affiliate of Fora Travel."* Never "Travel Gems Travel" or "Fora Travel" as the business name; never present as Fora itself.
2. **The lockup's affiliate line stays legible** wherever the full lockup is used — do not crop it.
3. **Never state or imply guaranteed pricing or availability** unless it was pulled live for that trip. Practical examples on the live site: *"Figures are examples, not a quote."* · *"Your premium depends on your trip cost, dates and ages, and is confirmed in writing before you pay."* · *"Prices live as of 23 December 2026."*
4. **No net rates, commission splits or supplier contract terms** in public copy.
5. **Testimonials and client photos need written permission on file.** No client names in case studies without it.
6. **Photo licences honoured** (CC BY / CC BY-SA require the author + licence + source; the footer line is the mechanism).
7. **Never quote a supplier's perks as guaranteed** unless the partner agreement allows it.
8. **The site sells the conversation, not the booking.** No payments, no live availability, no checkout.

---

## 10. What good looks like

- **Home page** — the reference implementation: ivory ground, one rose band (Group travel), one ink band (newsletter/free guide contexts), sticky ivory header with the mark at 120 px and "Plan my trip" as the only solid button.
- **Guides index** (`/guides/`) — same shell, same type, cards on ivory, the newest guide pinned with the rose border, full three-column footer (rebuilt on the canonical shell 2026-12-25).
- **Guide article** (`/guides/paris-travel-insurance/`) — the reference implementation for article pages since 2026-12-25 (rebuilt on the canonical shell: Fraunces/Public Sans, ivory ground, rose accent, `.art-panel` cards, the site's own five-field inquiry form). It used to run a second design system; `DESIGN.md` §11 records the remediation.
- **Utility pages** (`thanks.html`) — quiet, centred, noindex, an immediate way back.

---

## 11. Open items — needs Erica

| # | Item | Why it matters |
|---|---|---|
| 1 | Approve the **rose accent** (`#D98A9E` / `#9E4A5F`) as the single brand accent | The artwork carries six colours; a page can only echo one. The site has been using rose since Nov 2026 |
| 2 | Send a **vector colour lockup** (AI / EPS / SVG) | Everything colour arrived as JPEG/PNG; print and signage need vectors |
| 3 | Confirm the **review pull cadence** (currently manual `tools/fetch_fora_reviews.py`) | Reviews are quoted verbatim and dated ("8 days ago") — they age |
| 4 | Real **trip photos** from Erica's own travels | Licenced Wikimedia photos are credited and legitimate, but her own photos are the credibility asset |
| 5 | Sign off the **voice rules** in §6 (esp. "no exclamation marks in site copy") | Her bio paragraphs have a few; the site-written copy doesn't |

---

## 12. Asset index

| Asset | Path |
|---|---|
| Brand facts archive | `~/pantheon/shared/clients/travel-gem/brand-facts.md` |
| Colour lockup (client) | `~/erica-logos/logo_color.jpg` · `~/erica-logos/travel gem/` |
| Grey vector placeholder | `~/pantheon/shared/clients/travel-gem/logo6.{ai,eps,pdf,svg,png,jpg}` |
| Web mark (transparent) | `~/athenaeum/Codex-God-Iris/concepts/travel-gems/assets/` · served from `/assets/travel-gem-logo-{360,700,1400}w-v2.png` |
| Fonts | `/assets/fonts/Fraunces-{normal,italic}.woff2`, `/assets/fonts/PublicSans-{normal,italic}.woff2` |
| Site source (this machine) | `~/builds/travel-gem-site/` — `src/index.template.html`, `content/*.json`, `tools/build_site.py` |
| Design concepts (not live) | `~/builds/travel-gem-site/public/next/` (Ivory Letter / Facet / Driftline) — `/next/` is `noindex` and not canonical |
| Design-language research | `~/athenaeum/Codex-God-Iris/research/travel-advisor-design-language/` |
| Page build spec | `DESIGN.md` (this folder) |
| Cohesion checker | `tools/check_page_cohesion.py` + `tools/site-spec.json` (this folder) |
