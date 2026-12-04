#!/usr/bin/env python3
"""Static checks of Python: ruff and ty (configuration in pyproject.toml).

1. `ruff check .`: the basic rule set (syntax errors, undefined names, always-wrong comparisons) on every Python file outside the
   excluded trees (the vendored core, tests/upstream, vendor, docs/handoff).
2. The files of scripts/ci/python-strict-files.txt additionally pass all of pyflakes (`ruff check --extend-select F`),
   `ruff format --check` and ty.

The strict list grows file by file; nothing outside it is reformatted. Exit 0 when clean, 1 otherwise (every step runs).
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STRICT = ROOT / 'scripts' / 'ci' / 'python-strict-files.txt'


def strict_files(listing=STRICT, root=ROOT):
    names = [line.strip() for line in listing.read_text().splitlines() if line.strip() and not line.startswith('#')]
    problems = [f'{name}: listed twice' for name in sorted(set(names)) if names.count(name) > 1]
    problems += [f'{name}: listed in {listing.name} but not a file' for name in names if not (root / name).is_file()]
    return names, problems


def main():
    names, problems = strict_files()
    for problem in problems:
        print(problem, file=sys.stderr)
    steps = [[sys.executable, '-m', 'ruff', 'check', '--quiet', '.']]
    if names and not problems:
        steps += [
            [sys.executable, '-m', 'ruff', 'check', '--quiet', '--extend-select', 'F', *names],
            [sys.executable, '-m', 'ruff', 'format', '--quiet', '--check', *names],
            [sys.executable, '-m', 'ty', 'check', *names],
        ]
    failed = bool(problems)
    for step in steps:
        if subprocess.run(step, cwd=ROOT).returncode != 0:
            print('failed: ' + ' '.join(step[2:5]), file=sys.stderr)
            failed = True
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
