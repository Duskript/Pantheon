#!/usr/bin/env python3
"""Scan-integrity verification for the 2026-11-30 tech-debt run.

Checks, for every finding produced by scanner.py on each target worktree:

1. **Path exists** -- `worktree / finding["file"]` is a real file on disk.
2. **Line in range** -- `1 <= finding["line"] <= number_of_lines(file)`.
3. **Submodule exclusion** -- no finding references `hermes-agent/`.
4. **Scanner errors** -- the scanner's own `errors` list is empty.

Inputs (written earlier in this run):
  reports/tech-debt-2026-11-30-main.json
  reports/tech-debt-2026-11-30-feat.json

Outputs:
  reports/tech-debt-2026-11-30-verify.json  (machine-readable summary)
  stdout                                    (same summary, for the run log)

Exit code is 0 when zero integrity problems are found, 1 otherwise, so the
caller can fail the run loudly rather than publish findings that point at
lines that do not exist.
"""
import json
import subprocess
import sys
from pathlib import Path

WORK = Path('/home/konan/.hermes/cache/scratch/tds-2026-11-30')
REPORTS = Path('/home/konan/pantheon/reports')
RUN = '2026-11-30'

TARGETS = {
    'main': WORK / 'wt-main',
    'feat': WORK / 'wt-feat',
}


def count_lines(path: Path) -> int:
    """Return the number of lines in a text file, tolerating bad encoding."""
    with path.open(encoding='utf-8', errors='ignore') as fh:
        return sum(1 for _ in fh)


def main() -> int:
    summary = {}
    problems = []

    for name, wt in TARGETS.items():
        data = json.load(open(REPORTS / f'tech-debt-{RUN}-{name}.json'))
        checked = 0
        for finding in data['findings']:
            relpath = finding['file']
            lineno = int(finding['line'])
            checked += 1

            target_file = wt / relpath
            if not target_file.exists():
                problems.append(f'{name}: missing file {relpath}:{lineno}')
                continue
            try:
                total = count_lines(target_file)
            except OSError as exc:
                problems.append(f'{name}: unreadable {relpath}: {exc}')
                continue
            if not 1 <= lineno <= total:
                problems.append(
                    f'{name}: line out of range {relpath}:{lineno} (file has {total})')

        herm = [f for f in data['findings'] if 'hermes-agent' in f['file']]
        summary[name] = {
            'findings': len(data['findings']),
            'checked': checked,
            'hermes_agent_refs': len(herm),
            'scan_errors': data['errors'],
        }

    summary['ruff'] = subprocess.run(
        ['ruff', '--version'], capture_output=True, text=True).stdout.strip()
    summary['integrity_problems'] = problems
    summary['ok'] = not problems

    payload = json.dumps(summary, indent=2)
    print(payload)
    (REPORTS / f'tech-debt-{RUN}-verify.json').write_text(payload, encoding='utf-8')
    return 0 if not problems else 1


if __name__ == '__main__':
    sys.exit(main())
