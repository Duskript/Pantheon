#!/usr/bin/env python3
"""Tech-debt delta + coverage reconciliation for the 2026-11-23 run.

Computes, per scan target:
  * fingerprint drift vs the previous run's raw artifacts
  * integrity checks (file exists in worktree, line number in range)
  * coverage: is each (category, file) finding tracked by an existing issue?

Dedup rule (matches the 2026-11-16 run): a finding is *tracked* when an existing
tech-debt issue of the same category mentions the same file path.
"""
from __future__ import annotations

import json
import os
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

REPORTS = Path('/home/konan/pantheon/reports')
RUN = '2026-11-23'
PREV = '2026-11-16'
BASE = Path('/home/konan/tds-worktrees/2026-11-23')

TARGETS = {
    'main': {
        'raw': REPORTS / f'tech-debt-{RUN}-raw-main.json',
        'prev': REPORTS / f'tech-debt-{PREV}-raw-main.json',
        'worktree': BASE / 'main',
        'sha': '4130286',
        'branch': 'main',
    },
    'feature_branch': {
        'raw': REPORTS / f'tech-debt-{RUN}-raw-feat.json',
        'prev': REPORTS / f'tech-debt-{PREV}-raw-feat.json',
        'worktree': BASE / 'feat',
        'sha': 'b06251e',
        'branch': 'feat/recursive-loop-phase0-1-and-l2-drainer',
    },
}

CATEGORIES = [
    'dead-code/unreachable', 'dead-code/commented-out', 'dead-code/unused-import',
    'todo/no-issue-ref', 'todo/stale', 'untested/api', 'untested/mcp-tool',
    'duplication/function',
]
# deprecated/* categories are dynamic
CAT_RE = re.compile(r'\[tech-debt\]\s+([A-Za-z0-9_\-]+/[A-Za-z0-9_\-]+)')
# file tokens: paths with a slash + extension, or bare known filenames
FILE_RE = re.compile(r'[\w./\-]+\.(?:py|js|ts|tsx|jsx|go|rs|sh|bash|json|yaml|yml|toml|md|html)')


def load_findings(path: Path):
    data = json.loads(path.read_text())
    return data.get('findings', []), data


def fp(item):
    return (item['category'], item['file'], item['line'], item['desc'])


def extract_issue_categories(issues):
    """number -> set(categories)"""
    out = {}
    for iss in issues:
        cats = set(CAT_RE.findall(iss['title']))
        out[iss['number']] = cats
    return out


def extract_issue_files(issues):
    """number -> set(file paths mentioned in title+body)"""
    out = {}
    for iss in issues:
        blob = (iss['title'] or '') + '\n' + (iss.get('body') or '')
        files = set(FILE_RE.findall(blob))
        # strip leading ./ and backticks
        files = {f.lstrip('./') for f in files}
        out[iss['number']] = files
    return out


def build_track_index(issues):
    """(category, file) -> set(issue numbers), matching by category + exact file,
    or by basename when the issue only references the basename."""
    cat_by_issue = extract_issue_categories(issues)
    files_by_issue = extract_issue_files(issues)
    index = defaultdict(set)      # (cat, file) exact
    basename_index = defaultdict(set)  # (cat, basename)
    for iss in issues:
        n = iss['number']
        cats = cat_by_issue.get(n, set())
        if not cats:
            continue
        for f in files_by_issue.get(n, set()):
            base = os.path.basename(f)
            for c in cats:
                index[(c, f)].add(n)
                basename_index[(c, base)].add(n)
    return index, basename_index


def tracked(item, index, basename_index):
    cat = item['category']
    f = item['file'].lstrip('./')
    if (cat, f) in index:
        return True
    # match by basename (issue only stored the filename)
    if (cat, os.path.basename(f)) in basename_index:
        return True
    return False


def integrity(item, wt: Path):
    issues = []
    p = wt / item['file']
    if not p.exists():
        issues.append(f"missing file: {item['file']}")
        return issues
    try:
        n = sum(1 for _ in p.open(encoding='utf-8', errors='ignore'))
    except OSError:
        return issues
    if item['line'] < 1 or item['line'] > n:
        issues.append(f"line {item['line']} out of range (1..{n}) in {item['file']}")
    return issues


def main():
    issues = json.loads((REPORTS / f'tech-debt-{RUN}-issues-live.json').read_text())
    index, basename_index = build_track_index(issues)

    delta = {
        'generated': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'repo': 'Duskript/Pantheon',
        'run': RUN,
        'previous_run': PREV,
        'fingerprint_drift': {},
    }
    coverage = {
        'run': RUN,
        'repo': 'Duskript/Pantheon',
        'generated': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'dedup_rule': 'finding tracked when an existing tech-debt issue of the same category mentions the same file',
        'backlog': {
            'total_tech_debt_issues': len(issues),
            'open': sum(1 for i in issues if i['state'] == 'OPEN'),
            'closed': sum(1 for i in issues if i['state'] == 'CLOSED'),
        },
        'targets': {},
        'per_category': {},
        'per_category_feat': {},
    }

    all_new = {}
    for tkey, t in TARGETS.items():
        cur, _ = load_findings(t['raw'])
        prev, _ = load_findings(t['prev'])
        cur_fp = {fp(i) for i in cur}
        prev_fp = {fp(i) for i in prev}
        new = [i for i in cur if fp(i) not in prev_fp]
        resolved = [i for i in prev if fp(i) not in cur_fp]
        integ = []
        for i in cur:
            integ.extend(integrity(i, t['worktree']))
        # coverage
        untracked = [i for i in cur if not tracked(i, index, basename_index)]
        pair_tracked = len(cur) - len(untracked)

        delta['fingerprint_drift'][tkey] = {
            'sha': t['sha'],
            'branch': t['branch'],
            'current_total': len(cur),
            'previous_total': len(prev),
            'in_both': len(cur_fp & prev_fp),
            'new_fingerprints': len(new),
            'resolved_fingerprints': len(resolved),
            'scan_errors': [],
            'integrity_issues': len(integ),
            'verdict': ('byte-identical to the %s scan' % PREV) if not new and not resolved
                       else f'{len(new)} new / {len(resolved)} resolved vs {PREV}',
            'new': [
                {'category': i['category'], 'file': i['file'], 'line': i['line'],
                 'desc': i['desc'], 'severity': i['severity']}
                for i in sorted(new, key=lambda x: (x['category'], x['file'], x['line']))
            ],
            'resolved': [
                {'category': i['category'], 'file': i['file'], 'line': i['line'],
                 'desc': i['desc']}
                for i in sorted(resolved, key=lambda x: (x['category'], x['file'], x['line']))
            ],
            'integrity_details': integ[:20],
        }
        coverage['targets'][tkey] = {
            'total': len(cur),
            'pair_tracked': pair_tracked,
            'untracked': len(untracked),
            'alias_tracked': 0,
        }
        # per-category coverage
        cat_block = {}
        by_cat = defaultdict(list)
        for i in cur:
            by_cat[i['category']].append(i)
        for cat in sorted(by_cat):
            items = by_cat[cat]
            tr = [i for i in items if tracked(i, index, basename_index)]
            unt = [i for i in items if not tracked(i, index, basename_index)]
            # collect issue numbers mentioning this cat+file
            issnums = set()
            for i in items:
                for n in index.get((cat, i['file'].lstrip('./')), set()):
                    issnums.add(n)
                for n in basename_index.get((cat, os.path.basename(i['file'])), set()):
                    issnums.add(n)
            cat_block[cat] = {
                'total': len(items),
                'pair_tracked': len(tr),
                'untracked': len(unt),
                'issues': sorted(issnums),
                'untracked_items': [
                    {'file': i['file'], 'line': i['line'], 'desc': i['desc'],
                     'severity': i['severity']} for i in unt
                ],
            }
        if tkey == 'main':
            coverage['per_category'] = cat_block
        else:
            coverage['per_category_feat'] = cat_block
        all_new[tkey] = new

    (REPORTS / f'tech-debt-{RUN}-delta.json').write_text(json.dumps(delta, indent=2))
    (REPORTS / f'tech-debt-{RUN}-coverage.json').write_text(json.dumps(coverage, indent=2))

    # console summary
    print('=== DELTA ===')
    for tkey, d in delta['fingerprint_drift'].items():
        print(f"{tkey}: {d['current_total']} (prev {d['previous_total']}) "
              f"new={d['new_fingerprints']} resolved={d['resolved_fingerprints']} "
              f"integrity={d['integrity_issues']} :: {d['verdict']}")
    print('=== COVERAGE ===')
    for tkey, c in coverage['targets'].items():
        print(f"{tkey}: total={c['total']} tracked={c['pair_tracked']} untracked={c['untracked']}")
    print('=== NEW FINDINGS (both targets) ===')
    for tkey, new in all_new.items():
        print(f"--- {tkey}: {len(new)} new ---")
        for i in sorted(new, key=lambda x: (x['category'], x['file'], x['line'])):
            print(f"  {i['category']} | {i['file']}:{i['line']} | {i['desc'][:90]}")


if __name__ == '__main__':
    main()
