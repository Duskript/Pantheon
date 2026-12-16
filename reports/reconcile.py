#!/usr/bin/env python3
"""2026-11-30 tech-debt run: drift vs 2026-11-23 + reconciliation vs live issues.

Outputs:
  tech-debt-2026-11-30-delta.json     drift (new/resolved per target)
  tech-debt-2026-11-30-coverage.json  per-category (category,file) tracking state
  tech-debt-2026-11-30-untracked.json findings not covered by any live issue
"""
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

REPORTS = Path('/home/konan/pantheon/reports')
RUN = '2026-11-30'
PREV = '2026-11-23'


def load(p):
    return json.load(open(p))


def fp_set(findings):
    return {(f['category'], f['file'], f['line'], f['desc']) for f in findings}


def drift(cur, prev):
    cur_s, prev_s = fp_set(cur), fp_set(prev)
    return sorted(cur_s - prev_s), sorted(prev_s - cur_s)


targets = {
    'main': (REPORTS / f'tech-debt-{RUN}-main.json', REPORTS / f'tech-debt-{PREV}-raw-main.json'),
    'feat': (REPORTS / f'tech-debt-{RUN}-feat.json', REPORTS / f'tech-debt-{PREV}-raw-feat.json'),
}

delta = {'run': RUN, 'prev_run': PREV, 'targets': {}}
for name, (cur_p, prev_p) in targets.items():
    cur = load(cur_p)
    prev = load(prev_p)
    new, resolved = drift(cur['findings'], prev['findings'])
    delta['targets'][name] = {
        'current_total': len(cur['findings']),
        'prev_total': len(prev['findings']),
        'new_count': len(new),
        'resolved_count': len(resolved),
        'by_category': dict(Counter(f['category'] for f in cur['findings'])),
        'new': [{'category': c, 'file': f, 'line': l, 'desc': d} for c, f, l, d in new],
        'resolved_sample': [{'category': c, 'file': f, 'line': l, 'desc': d} for c, f, l, d in resolved[:60]],
    }

# ---- reconciliation against every live tech-debt issue ------------------
issues = load(REPORTS / f'tech-debt-{RUN}-issues-live.json')
CAT_PREFIX = {
    'dead-code': 'dead-code',
    'todo': 'todo',
    'untested': 'untested',
    'duplication': 'duplication',
    'deprecated': 'deprecated',
}

# (category_family, file) pairs already covered by a live issue
covered = set()
covered_by = defaultdict(list)
for iss in issues:
    blob = (iss['title'] or '') + '\n' + (iss.get('body') or '')
    fams = {l['name'].split(':', 1)[1] for l in iss['labels'] if l['name'].startswith('category:')}
    if not fams:
        m = re.match(r'\[tech-debt\] ([a-z-]+)/', iss['title'])
        if m:
            fams = {m.group(1)}
    files = set()
    m = re.search(r'\|\s*\*\*File\*\*\s*\|\s*`([^`]+)`', blob)
    if m:
        files.add(m.group(1))
    # batch bodies / deltas list files as `path:line`
    for fm in re.findall(r'`([A-Za-z0-9_./-]+\.(?:py|js|ts|tsx|jsx|sh|go|rs))(?::\d+)?`', blob):
        files.add(fm)
    for fam in fams:
        for f in files:
            covered.add((fam, f))
            covered_by[(fam, f)].append(iss['number'])

coverage = {
    'run': RUN,
    'repo': 'Duskript/Pantheon',
    'dedup_rule': 'finding tracked when a live tech-debt issue of the same category family names the same file',
    'backlog': {
        'total_tech_debt_issues': len(issues),
        'open': sum(1 for i in issues if i['state'] == 'OPEN'),
        'closed': sum(1 for i in issues if i['state'] == 'CLOSED'),
    },
    'targets': {},
}
untracked_all = []
for name, (cur_p, _) in targets.items():
    cur = load(cur_p)
    per_cat = {}
    untracked = []
    for f in cur['findings']:
        fam = f['category'].split('/', 1)[0]
        key = (fam, f['file'])
        if key in covered:
            continue
        untracked.append(f)
    per_cat_counter = Counter(f['category'] for f in cur['findings'])
    for cat, total in sorted(per_cat_counter.items()):
        fam = cat.split('/', 1)[0]
        files_cat = {f['file'] for f in cur['findings'] if f['category'] == cat}
        tracked_files = {fl for fl in files_cat if (fam, fl) in covered}
        per_cat[cat] = {
            'total': total,
            'files': len(files_cat),
            'tracked_files': len(tracked_files),
            'untracked_files': len(files_cat - tracked_files),
        }
    coverage['targets'][name] = {
        'total': len(cur['findings']),
        'tracked': len(cur['findings']) - len(untracked),
        'untracked': len(untracked),
        'per_category': per_cat,
    }
    for f in untracked:
        untracked_all.append(dict(f, target=name))

(REPORTS / f'tech-debt-{RUN}-delta.json').write_text(json.dumps(delta, indent=2), encoding='utf-8')
(REPORTS / f'tech-debt-{RUN}-coverage.json').write_text(json.dumps(coverage, indent=2), encoding='utf-8')
(REPORTS / f'tech-debt-{RUN}-untracked.json').write_text(json.dumps(untracked_all, indent=2), encoding='utf-8')

print(json.dumps({
    'drift': {k: {kk: v[kk] for kk in ('current_total', 'prev_total', 'new_count', 'resolved_count')}
              for k, v in delta['targets'].items()},
    'backlog': coverage['backlog'],
    'coverage': {k: {kk: v[kk] for kk in ('total', 'tracked', 'untracked')} for k, v in coverage['targets'].items()},
    'untracked_by_category': dict(Counter(f['category'] for f in untracked_all)),
    'untracked_count': len(untracked_all),
}, indent=2))
