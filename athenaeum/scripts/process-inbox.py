#!/usr/bin/env python3
"""
process-inbox.py — Athenaeum Inbox Processor.

Watches ~/athenaeum/inbox/ for new clip files and processes them:
  1. If file has a URL (source: frontmatter or first link) → fetch readable content
  2. Save full content alongside the clip
  3. Classify and file into the appropriate Codex
  4. Move to inbox/processed/ (or inbox/failed/ on error)

Designed to run as a cron job or called by Hades.
"""

import json
import logging
import os
import re
import time
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s | %(message)s",
)
logger = logging.getLogger("process-inbox")

_REAL_HOME = os.path.expanduser("~")
ATHENAEUM_ROOT = Path(f"{_REAL_HOME}/athenaeum")
INBOX_DIR = ATHENAEUM_ROOT / "inbox"
PROCESSED_DIR = INBOX_DIR / "processed"
FAILED_DIR = INBOX_DIR / "failed"

# Default codex mapping for common domains
DOMAIN_CODEX_MAP: Dict[str, str] = {
    # Tech & Development
    "github.com": "Codex-Forge",
    "gitlab.com": "Codex-Forge",
    "stackoverflow.com": "Codex-Forge",
    "developer.mozilla.org": "Codex-Forge",
    "docs.python.org": "Codex-Forge",
    "pypi.org": "Codex-Forge",
    "npmjs.com": "Codex-Forge",
    "crates.io": "Codex-Forge",
    "arxiv.org": "Codex-Forge",
    "news.ycombinator.com": "Codex-Forge",
    # Music / SKC
    "suno.com": "Codex-SKC",
    "suno.ai": "Codex-SKC",
    "soundcloud.com": "Codex-SKC",
    "spotify.com": "Codex-SKC",
    "music.": "Codex-SKC",
    "lyrics": "Codex-SKC",
    # Infrastructure
    "proxmox.com": "Codex-Infrastructure",
    "docker.com": "Codex-Infrastructure",
    "kubernetes.io": "Codex-Infrastructure",
    "nginx.com": "Codex-Infrastructure",
    "tailscale.com": "Codex-Infrastructure",
    # Health
    "mayoclinic": "Codex-Asclepius",
    "webmd.com": "Codex-Asclepius",
    "pubmed": "Codex-Asclepius",
    "nih.gov": "Codex-Asclepius",
    # AI/ML
    "huggingface.co": "Codex-Forge",
    "replicate.com": "Codex-Forge",
    "openai.com": "Codex-Forge",
    "anthropic.com": "Codex-Forge",
    # Work
    "jira": "Codex-Work",
    "atlassian": "Codex-Work",
    "linear.app": "Codex-Work",
    "notion.so": "Codex-Work",
    # Reference / Docs
    "wikipedia.org": "Codex-General",
    "medium.com": "Codex-General",
    "substack.com": "Codex-General",
}


def _classify_url(url: str, title: str) -> str:
    """Classify a URL into the best Codex based on domain + title keywords."""
    domain = urlparse(url).netloc.lower()
    title_lower = title.lower()

    # Check domain-based mapping
    for pattern, codex in DOMAIN_CODEX_MAP.items():
        if pattern in domain or pattern in url:
            return codex

    # Check title keywords
    title_keywords = {
        "Codex-Forge": ["code", "api", "python", "javascript", "github", "tutorial",
                        "documentation", "library", "framework", "cli"],
        "Codex-SKC": ["music", "song", "lyric", "album", "artist", "vocal", "melody"],
        "Codex-Asclepius": ["health", "medical", "symptom", "treatment", "disease",
                           "diagnosis", "therapy"],
        "Codex-Infrastructure": ["server", "deploy", "infrastructure", "network",
                                 "hosting", "devops", "kubernetes", "docker"],
        "Codex-Work": ["productivity", "jira", "sprint", "agile", "standup"],
    }

    for codex, keywords in title_keywords.items():
        for kw in keywords:
            if kw in title_lower:
                return codex

    return "Codex-General"


def _fetch_readable_content(url: str, timeout: int = 15) -> Optional[str]:
    """Try to fetch readable article content from a URL.

    Uses jina.ai reader API first (no API key needed for basic usage),
    falls back to raw fetch with readability-style extraction.
    """
    import urllib.request
    import urllib.error

    # Try jina reader (no auth needed for basic usage)
    jina_url = f"https://r.jina.ai/{url}"
    try:
        req = urllib.request.Request(
            jina_url,
            headers={
                "User-Agent": "Pantheon-Athenaeum/1.0 (knowledge ingestion)",
                "Accept": "text/plain",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            content = resp.read().decode("utf-8", errors="replace")
            if len(content) > 200:
                return content
    except Exception as exc:
        logger.debug("  → jina reader failed: %s", exc)

    # Fallback: raw fetch + extract text from HTML
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; Pantheon-Athenaeum/1.0)",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            html = resp.read().decode("utf-8", errors="replace")

        # Simple text extraction: strip tags, keep meaningful text
        text = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"\s+", " ", text).strip()

        # Only keep if we got something meaningful
        if len(text) > 500:
            return text[:50000]  # Cap at 50K chars
    except Exception as exc:
        logger.debug("  → raw fetch failed: %s", exc)

    return None


def _parse_clip_file(filepath: Path) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Parse a clip markdown file. Returns (url, title, text)."""
    try:
        content = filepath.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None, None, None

    url = None
    title = None
    text = None

    # Try to parse YAML frontmatter
    fm_match = re.match(r"^---\s*\n(.*?)\n---", content, re.DOTALL)
    if fm_match:
        fm_text = fm_match.group(1)
        source_match = re.search(r'^source:\s*["\']?(.+?)["\']?\s*$', fm_text, re.MULTILINE)
        if source_match:
            url = source_match.group(1).strip().strip("'\"")
        title_match = re.search(r'^title:\s*["\']?(.+?)["\']?\s*$', fm_text, re.MULTILINE)
        if title_match:
            title = title_match.group(1).strip().strip("'\"")

    # Fallback: extract first URL from content
    if not url:
        url_match = re.search(r"https?://[^\s\)\]\>]+", content)
        if url_match:
            url = url_match.group(0)

    # Fallback: use filename as title
    if not title:
        title = filepath.stem.replace("-", " ").replace("_", " ").title()

    # Get any highlighted text (after > or in body before the URL)
    body = content
    if fm_match:
        body = content[fm_match.end():].strip()
    # Remove the URL line from body if it's the only thing
    body_lines = [l for l in body.split("\n") if l.strip() and not l.strip().startswith("http")]
    if body_lines:
        text = "\n".join(body_lines).strip()[:2000]

    return url, title, text


def _write_clip_file(
    url: str,
    title: str,
    text: Optional[str],
    fetched_content: Optional[str],
    codex: str,
    inbox_path: Path,
) -> Path:
    """Write a fully processed clip to the inbox as a markdown file."""
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    safe_name = re.sub(r"[^a-z0-9]+", "-", title.lower())[:60].strip("-")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    filename = f"{timestamp}--{safe_name}.md" if safe_name else f"{timestamp}--clip.md"
    dest = inbox_path / filename

    lines = [
        "---",
        f"title: \"{title}\"",
        f"source: \"{url}\"",
        f"clipped_at: \"{now_iso}\"",
    ]
    if codex:
        lines.append(f"codex: \"{codex}\"")
    if text:
        lines.append(f"note: \"{text[:200]}\"")
    lines.append("---")
    lines.append("")
    lines.append(f"# {title}")
    lines.append("")
    lines.append(f"Source: {url}")
    lines.append("")

    if text:
        lines.append("> " + text.replace("\n", "\n> "))
        lines.append("")

    if fetched_content:
        lines.append("## Fetched Content")
        lines.append("")
        lines.append(fetched_content)

    dest.write_text("\n".join(lines), encoding="utf-8")
    logger.info("  → Wrote: %s", dest.name)
    return dest


def process_file(filepath: Path) -> bool:
    """Process a single clip file. Returns True on success."""
    logger.info("Processing: %s", filepath.name)

    url, title, text = _parse_clip_file(filepath)
    if not url and not title:
        logger.warning("  → No URL or title found, moving to failed")
        return False

    # Classify
    codex = _classify_url(url or "", title or "")
    logger.info("  → Classified as: %s", codex)

    # Fetch content if we have a URL
    fetched = None
    if url:
        logger.info("  → Fetching: %s", url)
        fetched = _fetch_readable_content(url)

    # Write enhanced file back to processed/ (or to the target codex directly)
    _write_clip_file(
        url=url or "",
        title=title or "Untitled Clip",
        text=text,
        fetched_content=fetched,
        codex=codex,
        inbox_path=PROCESSED_DIR,
    )

    return True


def scan_inbox() -> int:
    """Scan inbox directory and process all pending files.

    Returns number of files processed.
    """
    if not INBOX_DIR.is_dir():
        logger.warning("Inbox directory not found: %s", INBOX_DIR)
        return 0

    processed = 0
    for f in sorted(INBOX_DIR.glob("*.md")):
        if f.name.startswith("INDEX") or f.parent != INBOX_DIR:
            continue

        try:
            success = process_file(f)
            if success:
                # Remove the original inbox file
                f.unlink()
                processed += 1
            else:
                # Move to failed
                FAILED_DIR.mkdir(parents=True, exist_ok=True)
                f.rename(FAILED_DIR / f.name)
        except Exception as exc:
            logger.exception("Error processing %s: %s", f.name, exc)
            FAILED_DIR.mkdir(parents=True, exist_ok=True)
            try:
                f.rename(FAILED_DIR / f.name)
            except Exception:
                pass

    return processed


def main():
    """CLI entry point."""
    count = scan_inbox()
    if count:
        print(f"Processed {count} clips from inbox")
    else:
        print("No clips to process")


if __name__ == "__main__":
    main()
