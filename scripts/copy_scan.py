#!/usr/bin/env python3
"""Mechanical humanizer scan for outbound copy (dashes + AI-isms + word count).

## Purpose

Run on every prospect-facing draft before it is sent (the humanizer skill's
rules, mechanically). The humanizer skill says: zero em dashes or en dashes in
public-facing copy, no AI-ism vocabulary, report word count.

    copy_scan.py draft.md
    echo "hey..." | copy_scan.py -
    copy_scan.py draft.md --max-words 120

## Exit codes

0 = clean, 1 = em/en dash or AI-ism found, 2 = usage/read error.

## Why no em dash

The humanizer skill treats an em dash (U+2014) or en dash (U+2013) in
prospect-facing copy as a hard fail: zero tolerance, including in titles.
Hyphens (-) are fine.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

DASHES = {"em dash": "\u2014", "en dash": "\u2013"}

AI_ISMS = [
    "delve", "delving", "landscape", "leverage", "leveraging", "unlock",
    "unlocking", "seamless", "seamlessly", "testament", "pivotal", "foster",
    "fostering", "enhance", "enhancing", "elevate", "elevating", "revolutionize",
    "revolutionizing", "groundbreaking", "game-changer", "game changer",
    "in today's fast-paced world", "in the realm of", "it's important to note",
    "it's worth noting", "at the end of the day", "more than just a",
    "not just a", "unleash", "robust", "cutting-edge", "state-of-the-art",
    "synergy", "empower", "empowering", "transformative", "holistic",
    "comprehensive", "journey", "navigate the", "tapestry", "beacon",
    "double-edged sword", "paradigm shift", "let me know what you think",
    "thoughts?", "what do you think?",
]


def scan(text: str) -> dict:
    words = re.findall(r"[A-Za-z0-9'’-]+", text)
    dash_hits = {name: text.count(char) for name, char in DASHES.items()}
    low = text.lower()
    ism_hits: list[tuple[str, int]] = []
    for term in AI_ISMS:
        count = low.count(term.lower())
        if count:
            ism_hits.append((term, count))
    return {
        "words": len(words),
        "lines": len(text.splitlines()),
        "dashes": dash_hits,
        "isms": ism_hits,
        "ok": not any(dash_hits.values()) and not ism_hits,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Humanizer mechanical scan (dashes, AI-isms, word count)")
    parser.add_argument("path", help="file to scan, or '-' for stdin")
    parser.add_argument("--max-words", type=int, default=0, help="fail if word count exceeds this")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    try:
        text = sys.stdin.read() if args.path == "-" else Path(args.path).read_text(encoding="utf-8")
    except OSError as e:
        print(f"copy_scan: {e}", file=sys.stderr)
        return 2

    result = scan(text)
    too_long = bool(args.max_words) and result["words"] > args.max_words
    result["over_max_words"] = too_long
    if args.json:
        import json
        print(json.dumps(result, indent=2))
    else:
        print(f"words={result['words']}  em_dash={result['dashes']['em dash']}  "
              f"en_dash={result['dashes']['en dash']}")
        if result["isms"]:
            print("AI-isms:", ", ".join(f"{t} x{c}" for t, c in result["isms"]))
        if too_long:
            print(f"over --max-words ({result['words']} > {args.max_words})")
        print("CLEAN" if result["ok"] and not too_long else "FAIL")
    return 0 if result["ok"] and not too_long else 1


if __name__ == "__main__":
    raise SystemExit(main())
