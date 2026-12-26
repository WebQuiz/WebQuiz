#!/usr/bin/env python3
r"""WebQuiz | Run grouped real-browser regression checks.

Copyright (C) Andrew Mathas, University of Sydney.
Distributed under the GNU General Public License (GPL), version 3 or later.
https://www.gnu.org/licenses/ This file is part of the WebQuiz system.
<Andrew.Mathas@sydney.edu.au>
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
CHECKS = {'interface': 'browser_interface.py', 'start-page': 'browser_start_page.py',
          'reload': 'browser_reload.py', 'external-marking': 'browser_external.py',
          'dependencies': 'browser_dependencies.py', 'author-workflows': 'browser_author.py',
          'scorm': 'browser_scorm.py', 'mathjax': 'browser_mathjax.py'}


def run(root=ROOT, output=None, names=None, asset_cache=None, jobs=None):
    from setup import DEFAULT_WORKERS, report
    jobs = DEFAULT_WORKERS if jobs is None else jobs
    if jobs < 1:
        raise ValueError('--jobs must be at least 1')
    selected = list(dict.fromkeys(names or CHECKS))
    if any(name not in CHECKS for name in selected):
        raise ValueError('Unknown browser check')
    root = Path(root).resolve()
    output = Path(output) if output else root / 'tests/.check-test-logs/browsers'
    output.mkdir(parents=True, exist_ok=True)
    def check(name):
        start = time.monotonic()
        destination = output / name
        destination.mkdir(exist_ok=True)
        command = ['uv', 'run', '--script', str(root/'tests'/CHECKS[name]), '--output', str(destination)]
        if name in ('author-workflows', 'mathjax') and asset_cache is not None:
            command += ['--asset-cache', str(asset_cache)]
        try:
            result = subprocess.run(command, cwd=root, text=True, capture_output=True,
                timeout=240, env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONUTF8': '1'})
            passed = result.returncode == 0
            detail = result.stdout + result.stderr
        except (OSError, subprocess.TimeoutExpired) as error:
            passed, detail = False, str(error)
        (destination/'run.log').write_text(detail, encoding='utf-8')
        return dict(name=name, passed=passed, seconds=round(time.monotonic()-start, 2))

    # The browser scripts own their temporary fixtures, servers and profiles.
    # Threads only coordinate independent subprocesses and their separate logs.
    workers = min(jobs, len(selected))
    if workers == 1:
        results = [check(name) for name in selected]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(check, selected))
    for row in results:
        report('success' if row['passed'] else 'failure', 'Browser ' + row['name'],
            details=None if row['passed'] else 'Details: ' + str(output/row['name']/'run.log'))
    (output/'results.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
    return results


def main(argv=None):
    sys.path.insert(0, str(ROOT))
    from setup import DEFAULT_WORKERS
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--asset-cache', type=Path, help='cached mathematics archives for author-workflow and MathJax checks')
    parser.add_argument('--only', choices=CHECKS, action='append')
    parser.add_argument('-j', '--jobs', type=int, default=DEFAULT_WORKERS, metavar='N',
                        help='parallel browser checks (default: 8; 1 runs serially)')
    args = parser.parse_args(argv)
    if args.jobs < 1:
        parser.error('--jobs must be at least 1')
    results = run(output=args.output, names=args.only, asset_cache=args.asset_cache, jobs=args.jobs)
    return 0 if all(row['passed'] for row in results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
