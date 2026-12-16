#!/usr/bin/env python3
"""2026-12-14 tech-debt reconcile: findings vs live issue backlog (feat + main)."""
import json
import re
from collections import defaultdict
from pathlib import Path

REPORTS = Path('/home/konan/pantheon/reports')
RUN = '2026-12-14'
TARGETS = {
    'feat': (REPORTS / f'tech-debt-{RUN}.json',
             Path('/home/konan/tds-worktrees/2026-12-14/head')),
    'main': (REPORTS / f'tech-debt-{RUN}-main.json',
             Path('/home/konan/tds-worktrees/2026-12-14/main')),
}
EXT_RE = r'(?:py|js|ts|tsx|jsx|sh|go|rs|bash|yaml|yml|json|md|html|css)'


def load(p):
    return json.load(open(p))


issues = load(REPORTS / f'tech-debt-{RUN}-issues-live.json')


def issue_category(iss):
    m = re.match(r'\[tech-debt\]\s+([a-z_-]+/[a-z_-]+)', iss['title'] or '')
    if m:
        return m.group(1)
    for lab in iss['labels']:
        if lab['name'].startswith('category:'):
            return lab['name'].split(':', 1)[1]
    return None


covered = defaultdict(list)
for iss in issues:
    blob = (iss['title'] or '') + '\n' + (iss.get('body') or '')
    cat = issue_category(iss)
    files = set()
    m = re.search(r'\|\s*\*\*File\*\*\s*\|\s*`([^`]+)`', blob)
    if m:
        files.add(m.group(1))
    for fm in re.findall(r'`((?:[\w./-]+/)?[\w.-]+\.' + EXT_RE + r')(?::(\d+))?`', blob):
        files.add(fm[0])
    for tm in re.findall(r'([\w./-]+\.' + EXT_RE + r'):\d+', iss['title'] or ''):
        files.add(tm)
    for f in files:
        f = re.sub(r'^/home/konan/pantheon/', '', f).lstrip('/')
        if not f or not cat:
            continue
        covered[(cat, f)].append(iss['number'])

coverage = {
    'run': RUN,
    'repo': 'Duskript/Pantheon',
    'backlog': {'total_tech_debt_issues': len(issues),
                'open': sum(1 for i in issues if i['state'] == 'OPEN'),
                'closed': sum(1 for i in issues if i['state'] == 'CLOSED')},
    'dedup_rule': 'tracked when a live tech-debt issue of the same subcategory names the same file',
    'targets': {},
}
untracked_all = []
findings_all = {}
for name, (path, wt) in TARGETS.items():
    data = load(path)
    findings = data['findings']
    findings_all[name] = findings
    untracked = [dict(f, target=name) for f in findings
                 if (f['category'], f['file']) not in covered]
    per_cat = {}
    for cat in sorted({f['category'] for f in findings}):
        sel = [f for f in findings if f['category'] == cat]
        un = [f for f in sel if (f['category'], f['file']) not in covered]
        per_cat[cat] = {'total': len(sel), 'tracked': len(sel) - len(un),
                        'untracked': len(un),
                        'files': len({f['file'] for f in sel}),
                        'untracked_files': len({f['file'] for f in un})}
    coverage['targets'][name] = {
        'worktree': str(wt),
        'scan_ts': data.get('scan_ts'),
        'total': len(findings),
        'tracked': len(findings) - len(untracked),
        'untracked': len(untracked),
        'per_category': per_cat,
    }
    untracked_all.extend(untracked)

by_file_cat = defaultdict(lambda: defaultdict(list))
for name, findings in findings_all.items():
    for f in findings:
        by_file_cat[(f['category'], f['file'])][name].append(f['line'])

remediation = {'still_present': 0, 'line_drifted': 0, 'likely_fixed': 0,
               'path_missing': 0, 'details': []}
for iss in issues:
    if iss['state'] != 'OPEN':
        continue
    blob = (iss['title'] or '') + '\n' + (iss.get('body') or '')
    fm = re.search(r'\|\s*\*\*File\*\*\s*\|\s*`([^`]+)`', blob)
    lm = re.search(r'\|\s*\*\*Line\*\*\s*\|\s*(\d+)', blob)
    if not (fm and lm):
        continue
    path, line = fm.group(1), int(lm.group(1))
    path = re.sub(r'^/home/konan/pantheon/', '', path).lstrip('/')
    cat = issue_category(iss)
    present = {n: wt / path for n, (_, wt) in TARGETS.items() if (wt / path).exists()}
    if not present:
        remediation['path_missing'] += 1
        status = 'path_missing'
    else:
        all_lines = {l for ls in by_file_cat.get((cat, path), {}).values() for l in ls}
        if line in all_lines:
            remediation['still_present'] += 1
            status = 'still_present'
        elif all_lines:
            remediation['line_drifted'] += 1
            status = 'line_drifted'
        else:
            remediation['likely_fixed'] += 1
            status = 'likely_fixed'
    remediation['details'].append({
        'number': iss['number'], 'title': iss['title'], 'file': path,
        'line': line, 'status': status, 'present_in': sorted(present)})

(REPORTS / f'tech-debt-{RUN}-untracked.json').write_text(
    json.dumps(untracked_all, indent=2), encoding='utf-8')
(REPORTS / f'tech-debt-{RUN}-coverage.json').write_text(
    json.dumps(coverage, indent=2), encoding='utf-8')
(REPORTS / f'tech-debt-{RUN}-remediation.json').write_text(
    json.dumps(remediation, indent=2), encoding='utf-8')

print(json.dumps({
    'targets': {k: {kk: v[kk] for kk in ('total', 'tracked', 'untracked')}
                for k, v in coverage['targets'].items()},
    'backlog': coverage['backlog'],
    'untracked': [{'cat': f['category'], 'file': f['file'], 'line': f['line'],
                   'target': f['target'], 'desc': f['desc']} for f in untracked_all],
    'remediation': {k: v for k, v in remediation.items() if k != 'details'},
}, indent=2))
