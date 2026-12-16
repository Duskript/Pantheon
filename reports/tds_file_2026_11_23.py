#!/usr/bin/env python3
"""File net-new tech-debt findings for the 2026-11-23 run.

Findings are the 11 untracked rows on the feat branch, minus the 6
scanner-self-reference false positives (the scanner's own DEPRECATIONS literal
and docstring bullet lines). 6 genuine findings remain.
"""
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPORTS = Path('/home/konan/pantheon/reports')
RUN = '2026-11-23'
REPO = 'Duskript/Pantheon'
MILESTONE = 'tech-debt'
DRY_RUN = '--dry-run' in sys.argv
WT = Path('/home/konan/tds-worktrees/2026-11-23/feat')

FINDINGS = [
    ('dead-code/unused-import', 'client-kit/conductor_onboard.py', 49,
     '`yaml` imported but unused', 'medium', 'Konan'),
    ('dead-code/unused-import', 'scripts/suno-meter-probe.py', 3,
     '`sys` imported but unused', 'medium', 'Konan'),
    ('dead-code/unused-import', 'scripts/suno-pull.py', 33,
     '`subprocess` imported but unused', 'medium', 'Konan'),
    ('dead-code/unused-import', 'webui/api/integrations_bridge.py', 34,
     '`bad` imported but unused', 'medium', 'Konan'),
    ('dead-code/unused-import', 'scripts/tech-debt-scan.py', 24,
     '`datetime.timedelta` imported but unused', 'medium', 'Konan'),
    ('duplication/function', 'tests/test_client_kit_roster.py', 30,
     '`_load()` body duplicated across 3 files', 'medium', 'Konan'),
]

RECS = {
    'dead-code/unused-import': 'Remove the unused import (or use it). '
        '`ruff check --fix --select F401 <file>` clears it mechanically.',
    'duplication/function': 'Factor the duplicated helper body into a shared '
        'test utility module and import it from all call sites.',
}


def snippet(file, line, ctx=6):
    p = WT / file
    if not p.exists():
        return '(file not present in worktree)'
    lines = p.read_text(encoding='utf-8', errors='ignore').splitlines()
    lo = max(0, line - 1 - ctx)
    hi = min(len(lines), line + ctx)
    out = []
    for i in range(lo, hi):
        mark = '>>' if (i + 1) == line else '  '
        out.append(f'{mark} {i+1:5d} | {lines[i]}')
    return '\n'.join(out)


def build_body(category, file, line, desc, severity, author):
    return f"""## [tech-debt] {category}

| Field | Value |
|-------|-------|
| **File** | `{file}` |
| **Line** | {line} |
| **Severity** | {severity} |
| **Detected** | {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} |
| **Author** | {author} |
| **Target** | `feat/recursive-loop-phase0-1-and-l2-drainer` @ `b06251e` (not present on frozen `main`) |

### Context

```
{snippet(file, line)}
```

### Recommendation

{RECS.get(category, 'See scan rule matching category `' + category + '`.')}

### Labels

`tech-debt`, `category:{category.split('/')[0]}`, `severity:{severity}`
"""


def existing_titles():
    out = subprocess.run(
        ['gh', 'issue', 'list', '--repo', REPO, '--state', 'all', '--limit', '500',
         '--json', 'title'], capture_output=True, text=True)
    return {i['title'] for i in json.loads(out.stdout)}


def main():
    titles = existing_titles()
    filed, skipped, errors = [], [], []
    prepared = []
    for category, file, line, desc, severity, author in FINDINGS:
        title = f'[tech-debt] {category}: {file}:{line} — {desc}'
        body = build_body(category, file, line, desc, severity, author)
        prepared.append({'title': title, 'body': body, 'category': category,
                         'file': file, 'line': line, 'severity': severity})
        if title in titles:
            skipped.append({'title': title, 'reason': 'duplicate title'})
            continue
        if DRY_RUN:
            print(f'[DRY-RUN] would file: {title}')
            continue
        cat_label = f'category:{category.split("/")[0]}'
        sev_label = f'severity:{severity}'
        cmd = ['gh', 'issue', 'create', '--repo', REPO, '--title', title,
               '--body', body, '--label', 'tech-debt', '--label', cat_label,
               '--label', sev_label, '--milestone', MILESTONE]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            errors.append({'title': title, 'stderr': r.stderr.strip()[:300]})
            print(f'ERROR filing {title}: {r.stderr.strip()[:200]}')
            continue
        url = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ''
        num = url.rstrip('/').split('/')[-1] if url else ''
        filed.append({'issue_number': num, 'title': title, 'url': url,
                      'category': category, 'file': file, 'line': line,
                      'severity': severity})
        print(f'filed #{num}: {title}')

    (REPORTS / f'tech-debt-{RUN}-issues.json').write_text(
        json.dumps({'run': RUN, 'generated': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                    'prepared_issues': prepared}, indent=2))
    (REPORTS / f'tech-debt-{RUN}-filed.json').write_text(
        json.dumps({'filed': filed, 'skipped_dedup': skipped, 'errors': errors,
                    'dry_run': DRY_RUN, 'run': RUN,
                    'note': 'filed 6 net-new findings on feat; 6 scanner-self-ref '
                            'false positives deliberately not filed (see summary)',
                    }, indent=2))
    print(f'\n=== filed={len(filed)} skipped={len(skipped)} errors={len(errors)} dry_run={DRY_RUN} ===')


if __name__ == '__main__':
    main()
