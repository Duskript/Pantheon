---
version: alpha
name: Travel Gems
description: "A warm editorial travel-advisory system: ivory paper (#FBF8F4) canvas with sand (#F2EAE1) section bands, ink (#1A1714) type, and one rose accent (#D98A9E decorative, #9E4A5F for accent text) pulled from the pink gem in the Travel Gem logo. Display is Fraunces (variable serif, roman + italic) over Public Sans for every UI surface. Cards are white or ivory with 12-16px corners, hairline #E7DED3 borders and a soft long shadow; buttons are pill-shaped, uppercase, tracked. One large rose band (Group travel) and one ink band per page at most. The voice is Erica in first person: plain numbers, no pressure, no hype. Every page ends at the same five-field inquiry."

colors:
  canvas: "#FBF8F4"
  canvas-alt: "#F2EAE1"
  canvas-alt-2: "#EDE3D8"
  ink: "#1A1714"
  ink-body: "#3B342C"
  ink-nav: "#2C261F"
  ink-quote: "#241F1A"
  ink-on-rose: "#2A231D"
  ink-on-dark: "#C9C2B8"
  ink-on-dark-placeholder: "#9A9288"
  ink-muted: "#6E655B"
  ink-faint: "#9C9184"
  accent: "#D98A9E"
  accent-600: "#9E4A5F"
  accent-500: "#B25C72"
  line: "#E7DED3"
  surface: "#FFFFFF"
  success-bg: "#EDF6EF"
  success-border: "#BFE0C6"
  success-ink: "#1E4A2A"

typography:
  display-xl:
    fontFamily: Fraunces
    fontSize: 62px
    fontWeight: 400
    lineHeight: 1.04
    letterSpacing: -0.025em
  display-l:
    fontFamily: Fraunces
    fontSize: 42px
    fontWeight: 400
    lineHeight: 1.10
    letterSpacing: -0.02em
  headline:
    fontFamily: Fraunces
    fontSize: 1.5rem
    fontWeight: 400
    lineHeight: 1.25
    letterSpacing: -0.01em
  lede:
    fontFamily: Fraunces
    fontSize: 21px
    fontWeight: 400
    lineHeight: 1.55
    letterSpacing: 0em
  body:
    fontFamily: Public Sans
    fontSize: 16px
    fontWeight: 400
    lineHeight: 1.65
    letterSpacing: 0em
  body-sm:
    fontFamily: Public Sans
    fontSize: 14px
    fontWeight: 400
    lineHeight: 1.50
    letterSpacing: 0em
  label:
    fontFamily: Public Sans
    fontSize: 12.5px
    fontWeight: 600
    lineHeight: 1.30
    letterSpacing: 0.06em
  eyebrow:
    fontFamily: Public Sans
    fontSize: 12px
    fontWeight: 600
    lineHeight: 1.30
    letterSpacing: 0.14em
  nav-link:
    fontFamily: Public Sans
    fontSize: 13px
    fontWeight: 500
    lineHeight: 1.20
    letterSpacing: 0.05em
  button:
    fontFamily: Public Sans
    fontSize: 14px
    fontWeight: 600
    lineHeight: 1
    letterSpacing: 0.02em
  footer-heading:
    fontFamily: Public Sans
    fontSize: 12px
    fontWeight: 700
    lineHeight: 1.20
    letterSpacing: 0.10em
  tag:
    fontFamily: Public Sans
    fontSize: 11.5px
    fontWeight: 600
    lineHeight: 1.30
    letterSpacing: 0.08em
  caption:
    fontFamily: Public Sans
    fontSize: 12px
    fontWeight: 400
    lineHeight: 1.50
    letterSpacing: 0em
  numeral:
    fontFamily: Fraunces
    fontSize: 2.4rem
    fontWeight: 400
    lineHeight: 1
    letterSpacing: -0.01em

rounded:
  sm: 4px
  input: 10px
  md: 12px
  lg: 14px
  xl: 16px
  pill: 9999px

spacing:
  xs: 4px
  sm: 8px
  md: 16px
  lg: 24px
  xl: 40px
  xxl: 44px
  section: clamp(56px, 7vw, 104px)

components:
  button-primary:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.canvas}"
    typography: "{typography.button}"
    rounded: "{rounded.pill}"
    padding: 15px 30px
    border: 1.5px solid transparent
  button-primary-hover:
    backgroundColor: "{colors.accent-500}"
    textColor: "{colors.canvas}"
    typography: "{typography.button}"
    rounded: "{rounded.pill}"
  button-ghost:
    backgroundColor: "transparent"
    textColor: "{colors.ink}"
    typography: "{typography.button}"
    rounded: "{rounded.pill}"
    border: 1.5px solid {colors.ink}
  button-ghost-hover:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.canvas}"
    typography: "{typography.button}"
    rounded: "{rounded.pill}"
  button-on-rose:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    typography: "{typography.button}"
    rounded: "{rounded.pill}"
  eyebrow-rule:
    backgroundColor: "{colors.accent}"
    height: 1px
    width: 22px
  review-card:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.md}"
    padding: 26px
    border: 1px solid {colors.line}
  guide-card:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.md}"
    padding: 20px 22px 24px
    border: 1px solid {colors.line}
  form-card:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.xl}"
    padding: clamp(22px, 3.4vw, 36px)
    border: 1px solid {colors.line}
  callout-reassure:
    backgroundColor: "{colors.canvas-alt}"
    textColor: "{colors.ink-body}"
    typography: "{typography.body}"
    rounded: 0 12px 12px 0
    padding: 20px 22px
    borderLeft: 3px solid {colors.accent-500}
  text-input:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
    rounded: "{rounded.input}"
    padding: 14px 16px
    border: 1.5px solid {colors.line}
  text-input-focus:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink}"
    border: 1.5px solid {colors.accent-500}
  chip:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink-muted}"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
    padding: 7px 14px
    border: 1.5px solid {colors.line}
  chip-pressed:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.canvas}"
    rounded: "{rounded.pill}"
  step:
    backgroundColor: "transparent"
    textColor: "{colors.ink-muted}"
    borderTop: 2px solid {colors.ink}
    paddingTop: 22px
  fee-card:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink-body}"
    typography: "{typography.body}"
    rounded: "{rounded.lg}"
    padding: clamp(24px, 4vw, 40px)
    border: 1px solid {colors.line}
  band-rose:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.ink}"
    typography: "{typography.body}"
  band-ink:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.canvas}"
    typography: "{typography.body}"
  header-sticky:
    backgroundColor: "{colors.canvas}"
    minHeight: 128px
    borderBottom: 1px solid transparent
  header-scrolled:
    backgroundColor: "rgba(251,248,244,0.86)"
    borderBottom: 1px solid {colors.line}
  footer:
    backgroundColor: "{colors.canvas}"
    textColor: "{colors.ink-muted}"
    typography: "{typography.body-sm}"
    padding: clamp(48px, 6vw, 80px) 0 40px
    borderTop: 1px solid {colors.line}
  success-banner:
    backgroundColor: "{colors.success-bg}"
    textColor: "{colors.success-ink}"
    border: 1px solid {colors.success-border}
    rounded: "{rounded.md}"
    padding: 18px 20px

shadows:
  sm: "0 1px 2px rgba(26,23,20,.04), 0 12px 34px -18px rgba(26,23,20,.22)"
  lg: "0 2px 6px rgba(26,23,20,.05), 0 30px 60px -28px rgba(26,23,20,.30)"

motion:
  ease: "cubic-bezier(.22,.61,.36,1)"
  reveal: "opacity 0 → 1, translateY(12px) → 0, 0.2s"
  button-hover: "translateY(-1px)"
  card-hover: "translateY(-4px)"
  slideshow: "opacity crossfade 1.2s, advance every 4200ms"
  reduced-motion: "all transitions and animations off; slides advance disabled"
---

# Travel Gems — Website Design Standard

**What this file is.** The page-level contract for travelgemid.com. Any new page — guide, destination, promo, landing, legal or utility — is built from this document so it looks and reads like the live site, not like a neighbour of it. It satisfies two jobs:

1. **Look & feel** — same tokens, same components, same header and footer, byte-for-byte.
2. **Positioning** — same voice, same promise, same one action (the five-field inquiry).

**Source of truth.** `https://travelgemid.com/` — the homepage is the reference implementation, and its CSS (`<style>` block in `public/index.html`) is the token source. **Refresh this file whenever the live header, nav or palette changes.** If this document and the live homepage disagree, the live homepage wins and this file gets patched.

**Companions.** `brand-book.md` (why: logo, colour, voice, positioning, compliance) · `tools/check_page_cohesion.py` (the machine gate) · `tools/site-spec.json` (its spec).

---

## 1. Visual Theme & Atmosphere

Warm paper, ink, one rose. The site reads like a stationery set, not a travel portal: ivory ground, Fraunces serif headlines with tight negative tracking, Public Sans doing every functional job, hairline sand borders, generous section rhythm (`clamp(56px,7vw,104px)`), and a single soft gold-tinted shadow. Photos carry the colour; the interface stays quiet.

Two loud moments are available — one **rose band** (Group travel) and one **ink band** (newsletter/lead-magnet context) per page, never two of the same. Everything else is ivory or sand. Motion is small: a 12px rise-fade on scroll, a 1px hover rule under nav links, a 1px lift on buttons, a slow crossfade on photo slideshows. Nothing bounces, nothing spins.

## 2. Color Palette & Roles

| Token | Hex | Use |
|---|---|---|
| `--ivory` | `#FBF8F4` | Canvas. Body background. Header background. |
| `--sand` | `#F2EAE1` | Alternating section band, callout fill, recessed panels |
| `--sand-2` | `#EDE3D8` | Deeper sand — rare |
| `--ink` | `#1A1714` | Headlines, body, primary button, hairline-thick dividers |
| `--muted` | `#6E655B` | Secondary copy, form labels, footer links (5.4 : 1 ✓) |
| `--faint` | `#9C9184` | Credits, form notes, meta (2.9 : 1 — small print only, never meaning) |
| `--rose` | `#D98A9E` | Decorative accent: eyebrow rule, dot, stars, the Group band, 1px hairlines |
| `--rose-500` | `#B25C72` | Hover / focus partner: button hover, input focus border, callout left border |
| `--rose-600` | `#9E4A5F` | Accent **text**: eyebrows, tags, links, focus ring (5.5 : 1 ✓) |
| `--line` | `#E7DED3` | Card borders, dividers, nav mobile rules |
| `--white` | `#FFFFFF` | Card faces, chips |

Supporting inks: `#3B342C` lede/body-on-sand · `#2C261F` nav links · `#241F1A` pull quotes · `#2A231D` body on the rose band · `#C9C2B8` body on ink · `#9A9288` placeholder on ink. Success banner `#EDF6EF` / `#BFE0C6` / `#1E4A2A`.

**Ratio:** ivory+sand ≈ 70%, white ≈ 20%, ink ≈ 8%, rose ≤ 3%.

**Rules**
- No colour outside this table. A page that "needs" a new colour needs a new layout.
- Rose is never behind body copy except on the Group band (ink `#2A231D`, 6.0 : 1 ✓).
- `--faint` never carries information; promote it to `--muted` if it does.
- Teal `#0FA3A3`, sand-and-gold CTAs and the green `#14432f` used by the Paris guide are **not** brand colours.

## 3. Typography Rules

- **Display = Fraunces** (`/assets/fonts/Fraunces-{normal,italic}.woff2`, variable 300–700). Weights 400 only; italic for emphasis inside a serif line. Headings, `.lede`, pull quotes, step numerals, the one "big" statement in a fees panel.
- **UI + body = Public Sans** (`/assets/fonts/PublicSans-{normal,italic}.woff2`, variable 300–800). Nav 500, labels/buttons/eyebrows/tags 600, footer headings 700, body 400.
- Headings always `letter-spacing` negative (`-0.01em` → `-0.025em`); uppercase labels always positive (`0.05em` → `0.14em`).
- The frontmatter lists the **ceiling** of each fluid size. In CSS they are `clamp()`s — `display-xl` `clamp(2.5rem,1.35rem + 4.6vw,3.9rem)`, `display-l` `clamp(1.95rem,1.3rem + 2.5vw,2.6rem)`, `lede` `clamp(1.12rem,1rem + .5vw,1.3rem)`. Copy the live declaration, not a fixed px.
- **The eyebrow always precedes the heading** and carries the 22px rose rule (`::before`). One eyebrow per section.
- One `display-l` per section. Never `display-xl` below the page's `<h1>`.
- Measure: headings and lede cap at 760px; a hero copy column caps at 600px.
- No third typeface. `Playfair Display`, `Source Sans 3`, `Montserrat` and `Lato` are legacy references — never load or use them.
- The script wordmark is artwork. Never set "Travel Gem" in a script font.

## 4. Component Stylings

- **Buttons** — `.btn` is a pill (`9999px`), 14px / 600 / uppercase / `0.02em`, `15px 30px`, 1.5px transparent border, arrow glyph `<span aria-hidden="true">→</span>` optional. `.btn--primary` ink fill → `--rose-500` on hover, lifts 1px. `.btn--ghost` ink outline → ink fill. `.btn--onrose` ivory fill on the rose band → ink fill. **One primary button per viewport.**
- **Link** — `.link`, 14px / 600, arrow `.arw` slides 3px on hover, `--rose-600` + underline on hover.
- **Cards** — white surface + hairline + shadow (review), or ivory (guide card). Radius 12px (small), 14px (panel/cover), 16px (form card, portrait). Padding 20–26px. Hover lift −4px on clickable cards only.
- **Form** — the inquiry form is always a white 16px-radius `.card` with a `.field` per input: 12.5px uppercase 600 `--muted` label above a `--ivory` input with a 1.5px `--line` border, radius 10px, padding `14px 16px`. Focus = `--rose-500` border + `0 0 0 3px rgba(178,92,114,.16)`. Groups of two use `.row2` (collapses under 560px). Submission button is full width, `.formnote` sits under it, and the `.ok` banner (`role="status"`) is shown inline — no alerts, no page change.
- **Callout** (`.reassure`) — sand fill, 3px `--rose-500` left border, radius `0 12px 12px 0`: the "no pressure" reassurance block beside a form.
- **Chips** — pill, 1.5px `--line` border, label style; pressed = ink fill / ivory text. `.topic` chips (About) are white with a 1px border and pre-fill the inquiry form (`data-topic` → `#q-topic`; state chips also fill `#q-where`).
- **Steps** — 4 columns, each with a 2px ink top rule, a Fraunces numeral in `--rose-600` (2.4rem), an h3 and a muted paragraph.
- **Fees panel** — ivory card, radius 14px, 0.9fr/1.1fr split, `◆` rose bullets, one serif "big" statement with one italic rose word.
- **Rose band** (`.group`) — background `--rose`, ink text, rising h2 `clamp(2rem,...,2.9rem)`, a 16:9 photo carousel with `.group-cap` pill caption, stat row (`One / One / Zero`) with Fraunces figures. Eyebrow switches to ink with an ink rule.
- **Ink band** (`.news`) — background `--ink`, ivory heading, `#C9C2B8` body, pill input on `rgba(255,255,255,.07)`, primary button becomes `--rose-500`.
- **Hero postcard** — 4:5 photo panel, radius 14px, `--shadow-lg`, a 1.2s crossfade slideshow, an ivory `94%` stamp card bottom-left (italic rose serif line + uppercase caption), a rotated script-note in ivory top-right.
- **Header** — see §10.
- **Footer** — see §10.

## 5. Layout Principles

- `--maxw: 1200px`, gutter `clamp(20px,5vw,48px)`, `.wrap` on every section, `.narrow` (760px) for prose.
- Sections: `padding: clamp(56px,7vw,104px) 0`. Alternating `.sand` bands, never two sand sections in a row.
- Section header block (`.sec-head`): eyebrow → `display-l` h2 → muted paragraph, max 760px. `.sec-foot` centres a single trailing CTA.
- Grid splits in use: hero `1.08fr / .92fr` · reviews 2-col · steps 4-col · about `minmax(200px,260px) / 1.25fr / 1fr` · fees `.9fr / 1.1fr` · inquiry `.85fr / 1.15fr` · footer `1.4fr / 1fr / 1fr` · guides index 2-col cards.
- Sticky header height is part of the layout: 128px desktop, 104px mobile. Anchor targets need `scroll-margin-top` ≈ 120px (in-page nav uses `#reviews`, `#about`, `#guide`, `#how`, `#group`, `#plan`).
- Images: `max-width:100%`, `display:block`, first hero slide `loading="eager"`, everything else `loading="lazy" decoding="async"`, real `alt` text naming the place.

## 6. Depth & Elevation

Only two shadows exist: `--shadow` (cards, stamps, small panels) and `--shadow-lg` (form card, postcard, fees panel, carousel). Elevation on hover is a 1–4px translate, never a bigger shadow. Structural separations use 1px `--line` borders, not shadows. Photo panels get a radial darkening overlay (`rgba(26,23,20,.22–.30)`) so captions stay legible.

## 7. Do's and Don'ts

**Do**
- Copy the live `<header class="site">` and `<footer class="site">` markup verbatim, then rewrite only the asset prefixes.
- Put real content inside `<main id="main">` using the site's own classes.
- Keep exactly one primary CTA per viewport and one path back to `#plan` (or `/#plan` from a sub-route).
- Quote Erica and the Fora reviews verbatim.
- Carry the compliance line in the footer of every page.

**Don't**
- Don't design a new header, footer or wordmark treatment — a floating brand pill reads as a different website.
- Don't introduce a second accent or a second typeface, and don't set copy straight onto a dark or
  photographic ground — a guide's photographic backdrop (§11, guide variant) is the one exception,
  and it only works because every word still sits in a white `.art-panel`.
- Don't ship a page without the mobile nav script; the Menu button does nothing without it.
- Don't use `mailto:` form actions; forms post JSON to `/api/contact`.
- Don't use AI-generated destination imagery, or a stock photo without its credit line.
- Don't promise prices, availability or "guaranteed" perks.

## 8. Responsive Behavior

Breakpoints already in the CSS (use these, don't invent new ones): **980** (about grid), **900** (desktop nav → burger; guides grid 3→2), **880** (hero to one column), **860** (ebook grid), **820** (fees, group, inquiry grids), **760** (reviews 2→1, footer 3→2, ink band), **640** (about → 1 col), **620** (header CTA hidden; guides 2→1), **560** (steps 1 col, `.row2` → 1 col).

Mobile header: nav hidden, `100px` logo, burger pill "Menu" opens `#mobnav` (`.open`, `aria-expanded`). Tap targets ≥ 44px. No horizontal scroll at 390px — `html,body{overflow-x:clip}` is already set, so a real overflow means a real bug. `prefers-reduced-motion` disables reveals, transitions and slideshow advance.

## 9. Agent Prompt Guide

To build a new page for Travel Gems:

> Build `<route>` on the Travel Gems system. Start from the live homepage `/home/konan/builds/travel-gem-site/public/index.html` (or `https://travelgemid.com/`): copy its `<header class="site">`, `<footer class="site">`, the `:root` token block, the `@font-face` rules and the header/footer/burger/reveal script **unchanged** except for root-relative asset paths (`/assets/...`), root-relative anchors (`/#reviews`) and the logo `href="/"`. Content goes in `<main id="main">` using only classes already in this document: `.wrap`, `.narrow`, `.eyebrow`, `.display-l`, `.lede`, `.muted`, `.small`, `.btn .btn--primary` / `.btn--ghost`, `.card`, `.field`, `.row2`, `.formnote`, `.ok`, `.sec-head`, `.sec-foot`, `.sand`. Headline in Fraunces, everything functional in Public Sans, rose only as accent. At most one rose band and one ink band. End the page with a CTA to the inquiry form. Run `tools/check_page_cohesion.py <file-or-url>` and require PASS before publishing.

## 10. Page Shell Contract

Everything below is **byte-identical** to the live homepage except where marked ⟨path⟩.

**`<head>`**
```html
<!DOCTYPE html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>⟨Page title — ends with "— Travel Gem" on sub-pages⟩</title>
<meta name="description" content="⟨≤155 chars, Erica's voice⟩">
<link rel="canonical" href="https://travelgemid.com/⟨route⟩">
<link rel="icon" href="/assets/img/favicon-32.png?v=2" sizes="32x32" type="image/png">
<link rel="apple-touch-icon" href="/assets/img/apple-touch-icon.png?v=2">
```
Reference the homepage for `og:` tags (there is no OG image yet — don't invent one).

**Fonts + tokens** — the 4 `@font-face` rules (Fraunces roman/italic, Public Sans roman/italic, `/assets/fonts/*.woff2`) and the `:root` token block from the homepage `<style>`. Do not link `/assets/css-fonts.css` (Playfair + Source Sans — legacy).

**Header (on every page)**
```html
<a class="skip" href="#main">Skip to content</a>
<header class="site" id="top">
  <div class="wrap hbar">
    <a class="brand" href="⟨/⟩" aria-label="Travel Gems — home">
      <img src="/assets/travel-gem-logo-700w-v2.png"
           srcset="/assets/travel-gem-logo-360w-v2.png 360w, /assets/travel-gem-logo-700w-v2.png 700w, /assets/travel-gem-logo-1400w-v2.png 1400w"
           sizes="120px" alt="Travel Gem">
    </a>
    <nav class="hnav" aria-label="Primary">
      <a href="⟨/#reviews⟩">Reviews</a>
      <a href="⟨/#about⟩">About</a>
      <a href="⟨/#guide⟩">Free guide</a><a href="⟨/guides/⟩">Guides</a>
      <a href="⟨/#how⟩">How it works</a>
      <a href="⟨/#group⟩">Group travel</a>
      <a href="⟨/#plan⟩">Contact</a>
    </nav>
    <a class="btn btn--primary hcta" href="⟨/#plan⟩">Plan my trip</a>
    <button class="burger" id="burger" aria-expanded="false" aria-controls="mobnav">Menu</button>
  </div>
  <div class="wrap mobnav" id="mobnav"> ⟨same 7 links, last one "Plan my trip"⟩ </div>
</header>
```
Nav labels, order and the CTA text are fixed. Root-relative everywhere (a bare `#reviews` on `/guides/x/` scrolls nowhere).

**Footer (on every page)**
```html
<footer class="site">
  <div class="wrap">
    <div class="foot-grid">
      <div class="foot-brand">
        <img src="/assets/travel-gem-logo-360w-v2.png" alt="Travel Gem">
        <p>Travel Gems is a boutique travel advisory in Pocatello, Idaho — helping individuals, families and groups plan trips worth remembering.</p>
      </div>
      <div><h4>Explore</h4><ul> ⟨About Erica · Free travel guide · All travel guides · Group travel · Reviews · How it works⟩ </ul></div>
      <div><h4>Get in touch</h4><ul>
        <li><a href="⟨/#plan⟩">Start planning a trip</a></li>
        <li><a href="mailto:erica.barrus@fora.travel">erica.barrus@fora.travel</a></li>
        <li><a href="tel:+120****7998">(208) 589-7998</a></li>
        <li><a href="⟨/#plan⟩">Pocatello, Idaho</a></li>
      </ul></div>
    </div>
    <div class="foot-bottom">
      <p class="compliance">Travel Gems is an affiliate of Fora Travel.</p>
      <p class="tiny">© 2026 Travel Gems. All rights reserved.</p>
      ⟨destination photo credits⟩
      ⟨group photo credits⟩
    </div>
  </div>
</footer>
```
The three columns, the compliance line and the photo credit lines are mandatory. Cloudflare rewrites the literal address to `/cdn-cgi/l/email-protection` in production — that's expected; the checker accepts either.

**Scripts** — copy the homepage `<script>`: (1) sticky header `.scrolled` at `scrollY > 12`, (2) burger → `#mobnav.open` + `aria-expanded`, (3) `IntersectionObserver` reveal for `.reveal`, (4) `wireForm(formId, okId, formType)` which POSTs JSON to `/api/contact`. A page with a slideshow adds the `.slides` loop; a page with topic chips adds the `data-topic` handler.

**Forms** — always fields → `/api/contact` (JSON, `Accept: application/json`), with a hidden honeypot input named `website`, a `.formnote`, and an inline `.ok[role=status]` success banner. Field vocabulary: `name`, `email`, `where`, `when`, `howMany`, `budget`, `phone`, `topic`, `form` (`inquiry` | `ebook`). Never `action="mailto:"`.

**Assets** — root-relative (`/assets/...`), logo set `-{360,700,1400}w-v2.png` at 120px (header), 100px (<900px), 116px (footer). Photos live under `/assets/img/{hero,group,guides}/`.

## 11. Page Archetypes

| Archetype | Route | Structure |
|---|---|---|
| **A · Home** | `/` | hero (copy + postcard) → reviews (sand) → about → free guide (sand) → how it works (sand) → group travel (rose) → inquiry → footer |
| **B · Index** | `/guides/` | hero (eyebrow + h1 + lede) → 2-col card list, newest pinned → full footer |
| **C · Article** | `/guides/<slug>/` | eyebrow + h1 + lede → prose/content sections, max 760px → inline CTA to the inquiry → full footer |
| **D · Utility** | `/thanks.html` | centred message, `meta robots noindex`, one link back — no header nav |

### Guide variant — the photographic backdrop (archetype C, feature presentation)

**Guides may look like a film, not a brochure.** A guide article can carry a fixed, full-bleed
photographic backdrop that crossfades between scenes as the reader scrolls — while the shell
and the boxes stay canonical:

- **Markup:** `<div class="backdrop" aria-hidden="true">` immediately after `<body>`, holding one
  `<div class="layer">` per scene. The first layer carries a real `src` and `class="layer active"`;
  every other layer carries only `data-src` so nothing loads until it is needed.
- **Sections opt into a scene** with `data-bg="N"` on each `<section>` (hero is `0`, then one per
  section in order). The script picks the last section whose top has crossed the viewport midline,
  loads that layer plus the next one, and toggles `.active` — a 1.15s opacity crossfade with a
  slow 1.02 → 1.08 scale drift on the active image. `prefers-reduced-motion` pins layer 0.
- **Scrim, not colour:** the whole stack is darkened with the ink tint only —
  `linear-gradient(180deg, rgba(26,23,20,.62) … rgba(26,23,20,.60))` plus a radial vignette. No
  second hue, no green/black tint.
- **The boxes stay boxes.** Section backgrounds go transparent on the backdrop (`.art-sec.sand`
  → transparent), every block of copy sits in a white `.art-panel`, and the hero copy is a panel
  too. Nothing is ever placed directly on the photograph.
- **The shell stays on top:** `header.site` (z-index 100, ivory) and `footer.site`
  (z-index 2, ivory) — a guide's header and footer look exactly like the homepage's.
- **Room to breathe:** sections move to `min-height: 86svh`, hero `88svh`, and
  `@media print{.backdrop{display:none}}`.
- **Assets:** `/assets/img/guides/<slug>/scene-NN.jpg`, ≤1600 px wide, q70 progressive. Put the
  list in `content/guides.json` as `"backdrop": [...]`; `tools/build_guides.py` emits the
  markup, CSS and script.
- **Home, index and utility pages do not use the backdrop.** Type, palette, components, voice
  and the five-field form are unchanged: this is a presentation variant, not a second system.

**B and C must not build a second design system.** Content for an article is one of: a `.card`-style panel on ivory/sand, a plain prose column (`.narrow`), a table with `--line` rules and tabular numerals, or an accordion (`<details>`). Numbers and comparisons are the house style — plain figures, a source line under them, "figures are examples, not a quote".

### Known drift — live pages that do not match this standard

Approve and fix in this order. Do **not** copy any of these patterns into new work.

| Page | Drift | Fix |
|---|---|---|
| `/guides/paris-travel-insurance/` | **FIXED 2026-12-25.** Body ran a second system: green `#14432f` / `#1d5c41`, wine `#7c2d3a`, `Lato` (declared, never loaded), 20px cards, dark full-bleed photo backdrop, `mailto:` form, 3.5 MB inline base64 images. | Rebuilt by `tools/build_guides.py` from `src/guides/paris-travel-insurance.body.html` on the canonical shell: Fraunces + Public Sans, ivory/sand, ink headings at 400, rose-600 as the only accent, `.art-panel` cards, canonical `#inqForm` → `/api/contact`, hero photo as a `/assets` file. Page 3.5 MB → 35 KB. Checker: PASS (29 checks). |
| `/guides/` | **FIXED 2026-12-25.** Short footer (compliance + back link only), local header copy, `--maxw: 1100px`, linked the legacy `/assets/css-fonts.css` (Playfair + Source Sans). | Now built by `tools/build_guides.py` on the same shell: canonical three-column footer, 1200px wrap, no legacy stylesheet, cards on [`--white`] with 14px radius. Checker: PASS (27 checks). |
| `thanks.html` | Legacy `/assets/css/site.css` stylesheet, no header/footer, own class names (`.contact-title`, `.contact-rule`) | Either accept as the archetype-D utility page (noindex, quiet) and restyle to tokens, or bring it onto the shell |
| Homepage `<style>` | Dead CSS carried from earlier builds: `.news`, `.filters`, `.chip`, `.guides`, `.art-*` placeholder gradients, `.art-*` / `.hero-art` | Leave until the next template edit, then delete — do not reuse them as if they were live components |
| Server `/assets/fonts/` | `PlayfairDisplay-*`, `SourceSans3-*`, `Montserrat-*` and `/assets/css-fonts.css` ship but are unused by the canonical system | Remove from the next deploy |
| Sub-page titles | `<title>` uses "Travel Gem" (singular) | Keep — sub-page title suffix is "— Travel Gem"; the business name in body copy is "Travel Gems" |

## 12. Positioning & Copy Contract

Every page carries the brand's positioning, not just its palette.

1. **Voice** — Erica, first person, to one traveler. Short declaratives, contractions, em dashes, plain numbers. See `brand-book.md` §6 for the do/don't word list.
2. **Structure** — eyebrow (what this section is) → a headline that names the traveler's outcome → one short paragraph → proof (a number, a review, a named trip) → one action.
3. **Promise** — "someone who actually knows you", "no pressure and no obligation", "real prices". At least one of the three appears on every page.
4. **CTA vocabulary** — from the traveler's side: *Plan my trip* (header, always), *Start planning →*, *Start with five fields →*, *Plan our group trip →*, *Send my trip request →*, *Read the guide →*, *Read all reviews on Fora Travel →*. Never "Book now", "Buy", "Get a quote", "Learn more", "Submit".
5. **Honesty lines** — keep them where the page makes a number or a promise: "If a trip isn't worth your money, I'll tell you before you spend it." · "Figures are examples, not a quote." · "Change anything; it's a draft, not a contract."
6. **Compliance** — footer affiliate line on every page; no guaranteed pricing/availability; no net rates or commission talk; testimonials and client photos only with permission on file; photo credits for anything not Erica's.
7. **One conversion path** — every page has at least one path to the inquiry (`#plan` on the homepage, `/#plan` elsewhere) and, where a form exists, the five fields the form asks: name · where · when · how many · budget · email (+ optional phone), with the same option labels ("Just me", "2", "3–5", "6–10", "11–25", "26+ (group)" and "Under $1,500", "$1,500–$3,000", "$3,000–$6,000", "$6,000+", "Not sure yet").
8. **Page-level SEO** — `<title>` pattern "`⟨Topic⟩ — Travel Gem`" on sub-pages, homepage keeps "Travel Gems — Fora travel advisor in Pocatello, Idaho"; description ≤155 chars with a Pocatello/Idaho or service signal; add the route to `sitemap.xml`.

## 13. Verification

**Machine gate**

```bash
python3 tools/check_page_cohesion.py https://travelgemid.com/guides/<slug>/        # or a local file
python3 tools/check_page_cohesion.py public/guides/index.html --type index
```

Exit 0 = PASS, exit 1 = FAIL with the failed checks listed. The checker asserts: doctype + `lang`, `header.site` before `<main>`, every nav label + the "Plan my trip" CTA, logo + root-relative `/assets/` paths, `burger`/`mobnav` ids, `footer.site` + compliance line + contact + footer columns, both families declared (Fraunces + Public Sans) and **no foreign font family**, every palette token present, **no colour outside the approved set**, `.btn`/`.btn--primary` present, no `mailto:` form action, no placeholder tokens / lorem ipsum, no second-instance `<h1>` issues. Page-type `index` downgrades the missing-columns footer to a warning (known drift, §11).

**Before publishing, also check by eye** (the checker can't judge taste):

1. 390px and 1440px in a real browser — no horizontal scroll, header 105px/129px, logo sharp, burger opens, Fraunces and Public Sans actually render (not Georgia/Arial).
2. One primary button per viewport; one rose band or one ink band, not two.
3. Every number on the page has a source or an honesty line.
4. The footer's compliance line and contact block are present and correct.
5. `tools/check_page_cohesion.py` on the live URL after deploy — 200, right `<title>`, checker PASS.

### Where this standard lives, and who enforces it

| Layer | Where | What it does |
|---|---|---|
| The standard | `~/athenaeum/Codex-Samantha/brand/DESIGN.md` (this file) + `brand-book.md` / `.pdf` beside it, on the Travel Gems box | the contract every page and document is built from |
| The skill | Samantha's `travelgem-site-publishing` skill — `SKILL.md` "Design standard", `templates/site-page-shell.html`, `references/site-shell.md`, `scripts/check_page_cohesion.py` + `scripts/site-spec.json` | how a page gets built and the gate that proves it |
| The publisher | `travelgem-demo publish` runs the checker on the source file and **refuses to install a page that fails** | no non-cohesive page reaches `/demo/<slug>/` |
| The rule in the god | SOUL "Brand & Website — Every Page Matches the Site, End to End" + persona rule 8 + the anti-pattern bullet | applies to every page, guide, demo itinerary, proposal or PDF, not only the website |
| Documents | `trip-quote-economics/templates/proposal.html` rebuilt on the brand book (ivory, Fraunces + Public Sans, rose accent, logo on ivory, affiliate line in the page footer) | proposals carry the same brand as the site |

When the live homepage changes, refresh `DESIGN.md`, the shell template and `site-spec.json` together — the checker's palette whitelist is generated from the homepage CSS.
