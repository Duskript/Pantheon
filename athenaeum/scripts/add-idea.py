#!/usr/bin/env python3
"""
Add an entry to Codex-Pantheon/projects.md
Path: ~/athenaeum/scripts/add-idea.py

Usage:
    python3 add-idea.py "Title" "Description"
    python3 add-idea.py --section heph-suggestions "Suggestion" "Notes" "high|medium|low"
"""

import os
import sys, re, os
from datetime import datetime

ATHENAEUM = os.path.expanduser("~/athenaeum")
PROJECTS_PATH = os.path.join(ATHENAEUM, "Codex-Pantheon/projects.md")

SECTIONS = {
    "ideas": {
        "header": r'^## Ideas\s*\n',
        "row_template": '| {title} | 💡 | {desc} |\n',
        "dedup_col": 0,  # check column 0 (title) for dupes
    },
    "heph-suggestions": {
        "header": r'^## Hephaestus Suggestions\s*\n',
        "row_template": '| {title} | {priority} | {desc} |\n',
        "dedup_col": 0,
    },
}


def find_insert_position(content, section_header):
    """Find position after the table separator in a section."""
    m = re.search(section_header, content, re.MULTILINE)
    if not m:
        return None, "Section not found"
    after = content[m.end():]
    sep = re.search(r'^\|[- ]+\|[- ]+\|[- ]+\|', after, re.MULTILINE)
    
    # Also try 3-column table with different widths
    if not sep:
        sep = re.search(r'^\|[- ]+\|[- ]+\|[- ]+\|[- ]+\|', after, re.MULTILINE)
    if not sep:
        # Try to find the next section header and insert before it
        next_section = re.search(r'^\n## ', after[m.end():], re.MULTILINE)
        if next_section:
            return m.end() + m.end() + next_section.start(), None
        return None, "Table not found"
    return m.end() + sep.end() + 1, None


def main():
    section = "ideas"
    args = sys.argv[1:]

    if "--section" in args:
        idx = args.index("--section")
        section = args[idx + 1]
        args = args[:idx] + args[idx + 2:]

    if section not in SECTIONS:
        print(f"Error: Unknown section '{section}'. Options: {', '.join(SECTIONS.keys())}")
        sys.exit(1)

    cfg = SECTIONS[section]

    if section == "heph-suggestions" and len(args) >= 3:
        title = args[0].strip()
        desc = args[1].strip()
        priority = args[2].strip().upper()
        if priority not in ("HIGH", "MEDIUM", "LOW"):
            print(f"Error: Priority must be HIGH, MEDIUM, or LOW (got '{priority}')")
            sys.exit(1)
        # Ensure only first letter capitalized for display
        priority = priority.capitalize()
    elif len(args) >= 2:
        title = args[0].strip()
        desc = args[1].strip()
        priority = "💡"  # default status for ideas section (unused template-wise)
    else:
        print(f"Usage:")
        print(f"  python3 {__file__} \"Title\" \"Description\"")
        print(f"  python3 {__file__} --section heph-suggestions \"Suggestion\" \"Notes\" \"high|medium|low\"")
        sys.exit(1)

    if not os.path.exists(PROJECTS_PATH):
        print(f"Error: {PROJECTS_PATH} not found")
        sys.exit(1)

    with open(PROJECTS_PATH) as f:
        content = f.read()

    # Build row
    if section == "heph-suggestions":
        new_row = cfg["row_template"].format(title=title, desc=desc, priority=priority)
    else:
        new_row = cfg["row_template"].format(title=title, desc=desc)

    # Find insert position
    insert_pos, err = find_insert_position(content, cfg["header"])
    if err:
        print(f"Error: {err}")
        sys.exit(1)

    # Dedup check
    lines_after = content[insert_pos:]
    # Find the next section header or end of file
    next_section = re.search(r'^\n## ', lines_after, re.MULTILINE)
    if next_section:
        table_area = lines_after[:next_section.start()]
    else:
        table_area = lines_after

    if re.search(rf'^\|\s*{re.escape(title)}\s*\|', table_area, re.MULTILINE):
        print(f"'{title}' already exists in {section} — skipping")
        sys.exit(0)

    updated = content[:insert_pos] + new_row + content[insert_pos:]

    # Update timestamp
    today = datetime.now().strftime("%Y-%m-%d")
    updated = re.sub(r'(\*Last updated: )[\d-]+', rf'\1{today}', updated)

    with open(PROJECTS_PATH, 'w') as f:
        f.write(updated)

    print(f"✅ Added to {section}: {title}")
    if section == "heph-suggestions":
        print(f"   [{priority}] {desc}")
    else:
        print(f"   {desc}")


if __name__ == "__main__":
    main()
