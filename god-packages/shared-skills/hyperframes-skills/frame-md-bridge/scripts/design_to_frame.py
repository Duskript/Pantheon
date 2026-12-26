#!/usr/bin/env python3
"""Convert a web DESIGN.md (Google design.md spec) into a HyperFrames `frame.md`.

frame.md is the frame-scale (video) companion to design.md:
  - frontmatter stays normative: colors, typography, spacing, components
  - brand atoms are copied verbatim (hex, families, weights)
  - layout numbers are rescaled for the frame: px -> cqw (px / 1920 * 100),
    multiplied by a video legibility factor and floored so load-bearing text
    reads at distance.

Usage:
    python3 design_to_frame.py <DESIGN.md> [-o frame.md] [--scale 1.9]
                                [--width 1920] [--name NAME]

Default output: `frame.md` next to the source file (lowercase, as HyperFrames
resolves frame.md -> design.md -> DESIGN.md and frame.md wins).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

FRAME_W, FRAME_H = 1920, 1080
FLOOR_CQW = 1.6          # reading floor: craft check measures 2.6% of the 1080 short side (28px);
                         # 1.46cqw still measured 25px in the rendered check, 1.6cqw clears it
TEXT_FLOOR_CQW = 1.6     # load-bearing line floor (craft check: text_below_floor)
MAX_CQW = 14.0


def px_to_cqw(value: str | int | float, width: int = FRAME_W, scale: float = 1.0,
              floor: float = 0.0, cap: float = MAX_CQW) -> str | None:
    """Convert a px / rem length to cqw scaled for video."""
    if value is None:
        return None
    m = re.match(r"^\s*(-?[\d.]+)\s*(px|rem|em)?\s*$", str(value))
    if not m:
        return None
    n = float(m.group(1))
    unit = m.group(2) or "px"
    if unit == "rem":
        n *= 16.0
    elif unit == "em":
        return None  # relative, keep as-is at the call site
    cqw = n / width * 100.0 * scale
    cqw = max(cqw, floor)
    cqw = min(cqw, cap)
    return f"{round(cqw, 2)}cqw"


def guess_roles(colors: dict) -> dict:
    """Pick semantic frame roles out of arbitrary brand token names."""
    keys = list(colors.keys())

    def find(*cands, exclude=()):
        for c in cands:
            for k in keys:
                if k == c or k.lower() == c.lower():
                    if k not in exclude:
                        return k
        for c in cands:
            for k in keys:
                if c in k.lower() and k not in exclude:
                    return k
        return None

    bg = find("canvas", "bg", "background", "surface-base", "paper", "base")
    dark = find("canvas-dark", "surface-dark", "bg-dark", "ink-dark")
    text = find("ink", "text", "fg", "foreground", "body-strong", "body")
    muted = find("ink-secondary", "text-muted", "muted", "body", "text-secondary", "ink-mute")
    accent = find("primary", "accent", "brand", "tertiary", "primary-bright")
    accent_soft = find("accent-light", "primary-soft", "accent-soft", "surface-card")
    border = find("hairline", "border", "line", "divider")
    card = find("surface-card", "card-bg", "surface-soft", "canvas-dark-raise", "surface")
    positive = find("positive", "success")
    negative = find("negative", "danger", "error")

    roles = {
        "ground": bg, "ground-dark": dark, "text": text, "text-muted": muted,
        "accent": accent, "accent-soft": accent_soft, "border": border,
        "card": card, "positive": positive, "negative": negative,
    }
    return {k: v for k, v in roles.items() if v}


def convert_typography(src: dict, scale: float, width: int) -> dict:
    out = {}
    for role, spec in (src or {}).items():
        if not isinstance(spec, dict):
            out[role] = spec
            continue
        new = {}
        for k in ("fontFamily", "fontWeight", "lineHeight"):
            if k in spec:
                new[k] = spec[k]
        size = spec.get("fontSize")
        if size is not None:
            cqw = px_to_cqw(size, width, scale, floor=FLOOR_CQW)
            if cqw:
                new["cqw"] = float(cqw.replace("cqw", ""))
                new["web_size"] = str(size)
            else:
                new["web_size"] = str(size)
        ls = spec.get("letterSpacing")
        if ls is not None:
            # px tracking -> em (relative to the web size, keeps proportions at video scale)
            m = re.match(r"^\s*(-?[\d.]+)px\s*$", str(ls))
            sm = re.match(r"^\s*(-?[\d.]+)\s*(px|rem)?\s*$", str(size or ""))
            if m and sm:
                px = float(m.group(1))
                base = float(sm.group(1)) * (16 if sm.group(2) == "rem" else 1)
                if base:
                    new["tracking"] = f"{round(px / base, 3)}em"
            else:
                new["tracking"] = str(ls)
        if spec.get("textTransform"):
            new["transform"] = spec["textTransform"]
        for k, v in spec.items():
            if k not in {"fontFamily", "fontSize", "fontWeight", "lineHeight",
                         "letterSpacing", "textTransform"}:
                new[k] = v
        out[role] = new
    return out


def convert_spacing(src: dict, width: int) -> dict:
    out = {}
    for k, v in (src or {}).items():
        cqw = px_to_cqw(v, width, 1.0, floor=0.0, cap=12.0)
        out[k] = cqw if cqw else v
    return out


def bump_borders(spec: str) -> str:
    """Web hairline borders (<1.5px) vanish on screen; raise them to 1.5px."""
    def repl(m):
        w = float(m.group(1))
        if 0 < w < 1.5:
            return "1.5px"
        return m.group(0)
    return re.sub(r"(\d*\.?\d+)px", repl, spec)


def convert_components(src: dict) -> dict:
    out = {}
    for name, spec in (src or {}).items():
        if not isinstance(spec, dict):
            out[name] = spec
            continue
        new = {}
        for k, v in spec.items():
            if isinstance(v, str) and k in ("border", "borderLeft", "borderTop", "borderRight",
                                            "borderBottom", "outline"):
                new[k] = bump_borders(v)
            else:
                new[k] = v
        out[name] = new
    return out


def extract_section(body: str, title: str) -> str:
    """Return the markdown body of a '## <title>' section (fuzzy title match)."""
    sections = re.split(r"(?m)^##\s+", body)
    for sec in sections[1:]:
        head, _, rest = sec.partition("\n")
        if title.lower() in head.strip().lower():
            return rest.strip()
    return ""


def build_frame(src_path: Path, scale: float = 1.9, width: int = FRAME_W,
                name: str | None = None) -> str:
    text = src_path.read_text(encoding="utf-8")
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.S)
    if not m:
        raise SystemExit(f"{src_path} has no YAML frontmatter")
    fm = yaml.safe_load(m.group(1)) or {}
    body = m.group(2) or ""

    src_name = fm.get("name", src_path.parent.name)
    src_desc = " ".join(str(fm.get("description", "")).split())
    frame_name = name or f"{src_name} — Frame (video / frame layer)"

    colors = dict(fm.get("colors") or {})
    roles = guess_roles(colors)
    typography = convert_typography(fm.get("typography") or {}, scale, width)
    spacing = convert_spacing(fm.get("spacing") or {}, width)
    radii = dict(fm.get("rounded") or fm.get("radii") or {})
    components = convert_components(fm.get("components") or {})

    front = {
        "version": fm.get("version", "alpha"),
        "name": frame_name,
        "description": (
            f"Video-first companion to {src_path.name}. The unit is the frame ({width}×{FRAME_H}). "
            f"Brand atoms (hex, families, weights) are copied verbatim from the source spec; "
            f"layout numbers are rescaled for the frame (px ÷ {width} × 100 = cqw, ×{scale} video "
            f"legibility factor). {src_desc}"
        ).strip(),
        "unit": f"the frame — {width}×{FRAME_H} primary; 9:16 and 1:1 derived",
        "principle": "atoms are sacred · composition is free · numbers come from the script",
        "source_spec": str(src_path.resolve()),
        "colors": colors,
        "frame_roles": roles,
        "radii": radii,
        "typography": typography,
        "spacing": spacing,
        "components": components,
    }

    fm_yaml = yaml.safe_dump(front, sort_keys=False, allow_unicode=True, width=100,
                             default_flow_style=False)
    # indent flow-style typography leaves (yaml.dump already nests correctly)

    family_counts: dict[str, int] = {}
    for spec in typography.values():
        if isinstance(spec, dict) and spec.get("fontFamily"):
            fam = str(spec["fontFamily"]).split(",")[0].strip().strip("'\"")
            family_counts[fam] = family_counts.get(fam, 0) + 1

    dos = extract_section(body, "Do's and Don'ts") or extract_section(body, "Do’s and Don’ts")
    colors_prose = extract_section(body, "Colors")
    typo_prose = extract_section(body, "Typography")

    def short(txt: str, limit: int = 1200) -> str:
        txt = txt.strip()
        if len(txt) <= limit:
            return txt
        cut = txt[:limit].rsplit("\n", 1)[0]
        return cut + f"\n\n…(continued in the source spec: {src_path.name})"

    roles_md = "\n".join(f"- `{role}` → `{colors[key]}` (`{key}`)" for role, key in roles.items())

    parts = [
        "---",
        fm_yaml.rstrip(),
        "---",
        "",
        f"# {src_name} — Frame (video / frame layer)",
        "",
        "## Overview",
        "",
        src_desc or f"Frame-scale conversion of {src_path.name}.",
        "",
        f"Generated from `{src_path.name}` by `frame-md-bridge` "
        f"(`scripts/design_to_frame.py`). **Brand atoms (colors, font families, weights, "
        f"Do's/Don'ts) are strict — quote them verbatim. Layout numbers are rescaled for the "
        f"frame and may be re-sized to fit the shot.**",
        "",
        "## The Frame",
        "",
        f"- **Primary:** {width}×{FRAME_H} (16:9). **Vertical:** {FRAME_H}×{width} (9:16). "
        f"**Square:** 1080×1080 (1:1).",
        f"- **Units:** authored in `cqw` — `px ÷ {width} × 100 × {scale}` (video legibility "
        f"factor). Every frame ground sets `container-type: size`; never `vw`.",
        f"- **Legibility floor:** any load-bearing line ≥ **{TEXT_FLOOR_CQW}cqw** (~{round(TEXT_FLOOR_CQW * width / 100)}px at {width}w; the checker's floor is 28px on the 1080 short side). "
        f"Display type is set at 3–6× its neighbour on the hero moment.",
        "- **Safe areas:** content inside the 90% action-safe box; captions and key text inside "
        "the 80% title-safe box.",
        "- **Radii and borders stay in px** (borders raised to ≥1.5px — a web 1px hairline vanishes on screen).",
        "",
        "## Colors",
        "",
        "Semantic roles resolved from the brand tokens:",
        "",
        roles_md or "- (no role heuristics matched — use the `colors` keys directly)",
        "",
        short(colors_prose) if colors_prose else "",
        "",
        "## Typography",
        "",
        "Family usage across roles: "
        + ", ".join(f"**{k}** ({v})" for k, v in sorted(family_counts.items(), key=lambda x: -x[1]))
        + ".",
        "",
        "Every role carries its video size as `cqw` plus the original web size in `web_size`. "
        "Tracking is converted to `em` so proportions hold at frame scale.",
        "",
        short(typo_prose) if typo_prose else "",
        "",
        "## Video facts (from the HyperFrames look contract)",
        "",
        "- **No full-screen linear gradients on dark grounds** — they band under H.264. Use a "
        "radial gradient, a solid fill, or a solid plus a local glow.",
        "- **An accent at 5% opacity disappears in compression** — 15–25% for atmosphere, full "
        "saturation for the focal element.",
        "- **Shadows under ~6% opacity and hairlines under 1.5px vanish** — raise them or drop them.",
        "- Declare palette and fonts as `data-composition-variables` on the root `<html>` and "
        "reference them as `var(--color-accent)` etc. so the piece stays re-brandable in Studio.",
        "",
        "## Brand — Do's and Don'ts",
        "",
        short(dos, 2400) if dos else "_Carried in the source spec's prose; read it before judgment calls._",
        "",
        "## Source",
        "",
        f"- `{src_path.resolve()}` — the full web design spec (prose intent, iteration guide).",
        "- Precedence in HyperFrames: `frame.md` → `design.md` → `DESIGN.md` (first found wins).",
        "",
    ]
    return "\n".join(parts)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("source", help="DESIGN.md / design.md path")
    ap.add_argument("-o", "--output", help="output path (default: frame.md next to the source)")
    ap.add_argument("--scale", type=float, default=1.9,
                    help="video legibility multiplier applied to px->cqw (default 1.9)")
    ap.add_argument("--width", type=int, default=FRAME_W, help="frame width in px (default 1920)")
    ap.add_argument("--name", help="frame.md name field (default derived)")
    args = ap.parse_args()

    src = Path(args.source).expanduser().resolve()
    if not src.exists():
        raise SystemExit(f"not found: {src}")
    out = Path(args.output).expanduser().resolve() if args.output else src.parent / "frame.md"

    frame_md = build_frame(src, scale=args.scale, width=args.width, name=args.name)

    # validate: frontmatter must parse back cleanly
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", frame_md, re.S)
    parsed = yaml.safe_load(m.group(1))
    for key in ("colors", "typography", "spacing", "components"):
        if key not in parsed or not parsed[key]:
            raise SystemExit(f"conversion missing frontmatter key: {key}")

    out.write_text(frame_md, encoding="utf-8")
    print(f"wrote {out} ({len(frame_md)} chars, {len(parsed['colors'])} colors, "
          f"{len(parsed['typography'])} typography roles, {len(parsed['components'])} components)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
