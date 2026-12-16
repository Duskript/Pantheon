#!/usr/bin/env python3
"""File the 2026-12-14 tech-debt run's net-new findings on Duskript/Pantheon.

Three findings survived reconciliation (522 feat + 315 main findings; 519 feat
already tracked by the live backlog). Per the skill's aggregation rule (<=5
findings per category -> file individually) each is filed on its own.

Usage: tds_file_20261214.py [--dry-run]
"""
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPORTS = Path('/home/konan/pantheon/reports')
RUN = '2026-12-14'
REPO = 'Duskript/Pantheon'
MILESTONE = 'tech-debt'
WT = Path('/home/konan/tds-worktrees/2026-12-14/head')
DRY_RUN = '--dry-run' in sys.argv

FINDINGS = [
    ('dead-code/unused-import', 'client-kit/connect_accounts.py', 50,
     '`socketserver` imported but unused', 'medium', 'Konan',
     'Remove the import. `ruff check --fix --select F401 client-kit/connect_accounts.py` '
     'clears it mechanically; the module serves the Composio OAuth callback over a '
     'hand-rolled HTTP handler, so nothing else in the file depended on it.'),
    ('dead-code/unused-import', 'client-kit/mcp_oauth_connect.py', 31,
     '`html` imported but unused', 'medium', 'Konan',
     'Remove the import (or use `html.escape()` on the interpolated label in the '
     'callback page). `ruff check --fix --select F401 client-kit/mcp_oauth_connect.py`'),
    ('duplication/function', 'tests/test_connect_accounts.py', 29,
     '`_load()` body duplicated across 2 files', 'medium', 'Konan',
     'Same `importlib` module-loader helper as #166 (`tests/test_client_kit_roster.py`, '
     '`tests/test_provision_composio_project.py`). Factor one `_load()` into a shared '
     '`tests/conftest.py` helper (or `conftest` fixture) and import it from all four call sites.'),
]

RECS = {}


def snippet(file, line, ctx=7):
    p = WT / file
    if not p.exists():
        return '(file not present in worktree)'
    lines = p.read_text(encoding='utf-8', errors='ignore').splitlines()
    lo = max(0, line - 1 - ctx)
    hi = min(len(lines), line + ctx)
    out = []
    for i in range(lo, hi):
        mark = '>>' if (i + 1) == line else '  '
        out.append(f'{mark} {i + 1:5d} | {lines[i]}')
    return '\n'.join(out)


def build_body(category, file, line, desc, severity, author, rec):
    return f"""## [tech-debt] {category}

| Field | Value |
|-------|-------|
| **File** | `{file}` |
| **Line** | {line} |
| **Severity** | {severity} |
| **Detected** | {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} |
| **Author** | {author} |
| **Target** | `feat/recursive-loop-phase0-1-and-l2-drainer` @ `2553958` (absent from frozen `main` @ `4130286`) |

### Context

```
{snippet(file, line)}
```

### Recommendation

{rec}

### Labels

`tech-debt`, `category:{category.split('/')[0]}`, `severity:{severity}`
"""


def existing_titles():
    out = subprocess.run(
        ['gh', 'issue', 'list', '--repo', REPO, '--state', 'all', '--limit', '500',
         '--json', 'title'], capture_output=True, text=True, check=True)
    return {i['title'] for i in json.loads(out.stdout)}


def main():
    titles = existing_titles()
    prepared, filed, skipped, errors = [], [], [], []
    for category, file, line, desc, severity, author, rec in FINDINGS:
        title = f'[tech-debt] {category}: {file}:{line} — {desc}'
        body = build_body(category, file, line, desc, severity, author, rec)
        rec_entry = {'title': title, 'body': body, 'category': category,
                     'file': file, 'line': line, 'severity': severity}
        prepared.append(rec_entry)
        if title in titles:
            skipped.append({'title': title, 'reason': 'duplicate title'})
            print(f'SKIP (duplicate): {title}')
            continue
        if DRY_RUN:
            print(f'[DRY-RUN] would file: {title}')
            continue
        cmd = ['gh', 'issue', 'create', '--repo', REPO, '--title', title,
               '--body', body, '--label', 'tech-debt',
               '--label', f'category:{category.split("/")[0]}',
               '--label', f'severity:{severity}', '--milestone', MILESTONE]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            errors.append({'title': title, 'stderr': r.stderr.strip()[:400]})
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
                    'prepared_issues': prepared}, indent=2), encoding='utf-8')
    (REPORTS / f'tech-debt-{RUN}-filed.json').write_text(
        json.dumps({'run': RUN, 'dry_run': DRY_RUN, 'repo': REPO,
                    'filed': filed, 'skipped_dedup': skipped, 'errors': errors},
                   indent=2), encoding='utf-8')
    print(f'\n=== filed={len(filed)} skipped={len(skipped)} errors={len(errors)} dry_run={DRY_RUN} ===')
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
