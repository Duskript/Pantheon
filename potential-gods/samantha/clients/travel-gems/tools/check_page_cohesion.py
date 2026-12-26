#!/usr/bin/env python3
"""Travel Gems — page cohesion checker.

Asserts that a page matches the live site system in ../DESIGN.md.
Accepts a URL or a local HTML file. Exit 0 = PASS, exit 1 = FAIL, exit 2 = ERROR.

    python3 check_page_cohesion.py https://travelgemid.com/guides/some-guide/
    python3 check_page_cohesion.py public/guides/index.html --type index
    python3 check_page_cohesion.py public/index.html --type home

Page types: home | index | article | utility | auto (default).
  utility  — noindex pages: header/footer checks downgraded to warnings.
  index    — second-level list pages: short footer allowed (warns, not fails).
"""
import argparse
import json
import os
import re
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = os.path.join(HERE, "site-spec.json")


def load_page(target: str) -> str:
    """Fetch a URL (http/https) or read a local HTML file."""
    if re.match(r"^https?://", target):
        req = urllib.request.Request(target, headers={"User-Agent": "travelgem-cohesion/1.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read().decode("utf-8", "replace")
    with open(target, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def norm_hex(value: str) -> str:
    """#abc -> #AABBCC, #a1a1a1 -> #A1A1A1."""
    value = value.upper()
    if len(value) == 4:
        value = "#" + "".join(ch * 2 for ch in value[1:])
    return value


def strip_comments(html: str) -> str:
    return re.sub(r"<!--.*?-->", "", html, flags=re.S)


def strip_binary_payloads(html: str) -> str:
    """Drop data: URIs and long base64 runs so they cannot trip text checks.

    The guide pages inline megabytes of base64 photos; random 'TODO'/'XXX'
    substrings inside them are not placeholder text.
    """
    html = re.sub(r"data:[a-z]+/[a-z0-9.+-]+;base64,[A-Za-z0-9+/=]+", "DATA", html)
    return re.sub(r"[A-Za-z0-9+/]{200,}={0,2}", "B64", html)


def detect_type(html: str, target: str) -> str:
    """Infer the archetype from the robots meta and the route shape.

    A local file path ends in .../index.html, so strip that first — otherwise every
    local build looks like an article.
    """
    if re.search(r'name="robots"[^>]*noindex', html):
        return "utility"
    path = target.split("?")[0].rstrip("/")
    if path.endswith("/index.html") or path == "index.html":
        path = path[: -len("index.html")].rstrip("/")
    if re.search(r"/guides/[^/]+$", path):
        return "article"
    if path.endswith("/guides") or "/guides/" in path:
        return "index"
    if "/demo/" in path or path.endswith("/demo"):
        return "index"
    return "home"


def primary_families(html: str) -> set:
    """The PRIMARY font family each declaration puts in play.

    The site drives everything through --sans / --serif, so a var() in font-family
    hides the real name; we read first-position families out of font-family values
    and font custom properties. Fallbacks (Georgia, Roboto, Helvetica) are ignored on
    purpose — only the face a page actually renders in is judged.
    """
    used = set()
    declarations = re.findall(r"font-family\s*:\s*([^;}\n]+)", html)
    for prop, value in re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;}\n]+)", html):
        if "font" in prop or prop in ("--sans", "--serif", "--mono", "--display"):
            declarations.append(value)
    for decl in declarations:
        first = decl.split(",")[0]
        used.add(first.strip().strip("'\""))
    return used


def check(target: str, forced_type: str) -> int:
    """Run the cohesion assertions against one page and print a verdict."""
    spec = json.load(open(SPEC, encoding="utf-8"))
    raw = load_page(target)
    html = strip_comments(raw)
    text_html = strip_binary_payloads(html)
    page_type = forced_type if forced_type != "auto" else detect_type(html, target)

    fails, warns, passes = [], [], []
    is_utility = page_type == "utility"
    is_index = page_type == "index"
    # root-relative asset + anchor paths are required on every sub-route; the site
    # root (the homepage, whether fetched as / or read from the web root) keeps its
    # original relative paths.
    root_relative = page_type != "home"

    def ok(name: str, cond: bool, detail: str = "", warn_only: bool = False) -> None:
        if cond:
            passes.append(name)
        elif warn_only or is_utility:
            warns.append(f"{name} — {detail}")
        else:
            fails.append(f"{name} — {detail}")

    # ---- document shell -------------------------------------------------
    ok("doctype", html.lstrip().lower().startswith("<!doctype html"), "missing <!DOCTYPE html>")
    ok("html lang", bool(re.search(r"<html[^>]+lang=", html)), "no lang attribute on <html>")
    ok("title", bool(re.search(r"<title>\s*\S", html)), "empty or missing <title>")
    ok("meta description",
       bool(re.search(r'<meta[^>]+name="description"[^>]+content="\s*\S', html)),
       "missing meta description")
    h1_count = len(re.findall(r"<h1[\s>]", html))
    ok("single h1", h1_count == 1, f"{h1_count} <h1> tags", warn_only=is_index)

    # ---- header ---------------------------------------------------------
    header = re.search(r"<header[^>]*class=\"[^\"]*\bsite\b[^\"]*\"[^>]*>(.*?)</header>", html, re.S)
    ok("header.site", bool(header), 'no <header class="site">')
    main_at = html.find("<main")
    ok("header before <main>", bool(header) and main_at > 0 and header.start() < main_at,
       "header missing or after <main>")
    if header:
        hdr = header.group(1)
        missing_nav = [lab for lab in spec["nav_labels"] if lab not in hdr]
        ok("nav labels", not missing_nav, "missing in header: " + ", ".join(missing_nav))
        ok("nav CTA", spec["nav_cta"] in hdr, f'header CTA "{spec["nav_cta"]}" not found')
        logo = re.search(r"<img[^>]+src=\"([^\"]*" + re.escape(spec["logo_marker"]) + r"[^\"]*)\"", hdr)
        ok("header logo", bool(logo), "logo image not found in header")
        if logo and root_relative:
            ok("root-relative logo", logo.group(1).startswith("/"),
               f"relative logo path: {logo.group(1)}")
    ok("burger id", 'id="burger"' in html, 'no id="burger"')
    ok("mobnav id", 'id="mobnav"' in html, 'no id="mobnav"')

    # ---- footer ---------------------------------------------------------
    footer = re.search(r"<footer[^>]*class=\"[^\"]*\bsite\b[^\"]*\"[^>]*>(.*?)</footer>", html, re.S)
    ok("footer.site", bool(footer), 'no <footer class="site">')
    if footer:
        ftr = footer.group(1)
        ok("compliance line", spec["compliance"] in ftr, "footer compliance line missing")
        phone = spec["contact"]["phone"]
        email_tokens = (spec["contact"]["email"], spec["contact"]["email_obfuscation"])
        contact_ok = (phone in html) or any(tok in html for tok in email_tokens)
        ok("contact details", contact_ok, "no phone and no email (or email-protection) on the page")
        missing_cols = [lab for lab in spec["footer_columns"] if lab not in ftr]
        ok("footer columns", not missing_cols,
           "short footer — missing: " + ", ".join(missing_cols) if missing_cols else "",
           warn_only=is_index)
        missing_heads = [h for h in spec["footer_headings"] if h not in ftr]
        ok("footer headings", not missing_heads, "missing: " + ", ".join(missing_heads),
           warn_only=is_index)
        credits = any(p in ftr for p in spec["credit_prefixes"])
        ok("photo credits", credits, "no photo credit line in footer", warn_only=True)

    # ---- typography -----------------------------------------------------
    # (a) both brand families must be declared, (b) nothing else may be primary,
    # (c) the legacy stylesheet (Playfair + Source Sans) must not be linked.
    faces = set(re.findall(r"@font-face\s*{[^}]*font-family\s*:\s*['\"]([^'\"]+)['\"]", html))
    for fam in spec["required_fonts"]:
        ok(f"font {fam}", fam in faces, "no @font-face for " + fam)
    used = primary_families(html)
    foreign = sorted(f for f in spec["forbidden_fonts"] if f in used)
    ok("no foreign font family", not foreign, "foreign font in use: " + ", ".join(foreign))
    for sheet in spec["forbidden_stylesheets"]:
        ok(f"no {sheet}", sheet not in html, "legacy stylesheet linked")

    # ---- tokens & palette ----------------------------------------------
    squashed = html.replace(" ", "").replace("\n", "")
    missing_tokens = [t for t in spec["required_tokens"] if t + ":" not in squashed]
    ok("palette tokens", not missing_tokens,
       "missing custom properties: " + ", ".join(missing_tokens))
    optional_missing = [t for t in spec["optional_tokens"] if t + ":" not in squashed]
    if optional_missing:
        warns.append("optional tokens not declared — " + ", ".join(optional_missing))

    css_hex = set()
    for block in re.findall(r"<style[^>]*>(.*?)</style>", html, re.S):
        css_hex |= {norm_hex(x) for x in re.findall(r"#[0-9a-fA-F]{3,6}\b", block)}
    allowed = {norm_hex(x) for x in spec["allowed_hex"]}
    banned = {norm_hex(x) for x in spec["forbidden_hex"]}
    foreign_hex = sorted(css_hex - allowed)
    hit_banned = sorted((css_hex & banned) - set(foreign_hex))
    ok("no colour outside the palette", not foreign_hex,
       "off-brand hex in CSS: " + ", ".join(foreign_hex + hit_banned))

    # ---- components & behaviours ---------------------------------------
    ok("btn / btn--primary",
       "btn--primary" in html and re.search(r"class=\"[^\"]*\bbtn\b", html) is not None,
       "no .btn--primary on the page")
    forms = re.findall(r"<form[^>]*>", html)
    if forms:
        ok("form posts to /api/contact", spec["contact_endpoint"] in html,
           "a <form> exists but no /api/contact call")
        bad_actions = [f for f in forms if re.search(r'action\s*=\s*["\']?mailto:', f, re.I)]
        ok("no mailto form action", not bad_actions, "form action=mailto:")

    # ---- placeholders ---------------------------------------------------
    lowered = text_html.lower()
    found_ph = [p for p in spec["placeholder_patterns"] if p.lower() in lowered]
    ok("no placeholder tokens", not found_ph,
       "placeholder text left in page: " + ", ".join(found_ph))

    # ---- report ---------------------------------------------------------
    print(f"cohesion: {target} [{page_type}]")
    for w in warns:
        print(f"  WARN  {w}")
    for f in fails:
        print(f"  FAIL  {f}")
    if fails:
        print(f"FAIL — {len(fails)} check(s) failed, {len(warns)} warning(s), {len(passes)} passed")
        return 1
    print(f"PASS — {len(passes)} checks passed, {len(warns)} warning(s)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Travel Gems page cohesion checker")
    ap.add_argument("target", help="URL or local HTML file")
    ap.add_argument("--type", dest="type", default="auto",
                    choices=["auto", "home", "index", "article", "utility"])
    args = ap.parse_args()
    try:
        return check(args.target, args.type)
    except Exception as exc:  # a network/file error must never look like a pass
        print(f"cohesion: {args.target} — ERROR {type(exc).__name__}: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
