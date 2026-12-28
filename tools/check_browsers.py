#!/usr/bin/env python3
r"""WebQuiz | Run grouped real-browser regression checks.

Copyright (C) Andrew Mathas, University of Sydney.
Distributed under the GNU General Public License (GPL), version 3 or later.
https://www.gnu.org/licenses/ This file is part of the WebQuiz system.
<andrew.mathas@gmail.com>
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import signal
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.webquiz_process import interrupt_handlers, run_tasks, stop_processes

CHECKS = {'interface': 'browser_interface.py', 'start-page': 'browser_start_page.py',
          'reload': 'browser_reload.py', 'external-marking': 'browser_external.py',
          'dependencies': 'browser_dependencies.py', 'author-workflows': 'browser_author.py',
          'scorm': 'browser_scorm.py', 'mathjax': 'browser_mathjax.py',
          'mathjs': 'browser_mathjs.py', 'accessibility': 'browser_platforms.py',
          'firefox': 'browser_platforms.py', 'edge': 'browser_platforms.py',
          'safari': 'browser_platforms.py'}
DEFAULT_CHECKS = [name for name in CHECKS if name not in ('firefox', 'edge', 'safari')]


def browser_command(root, name, destination, asset_cache):
    command = ['uv', 'run', '--script', str(root/'tests'/CHECKS[name]), '--output', str(destination)]
    if name in ('accessibility', 'firefox', 'edge', 'safari'):
        command += ['--browser', 'chrome' if name == 'accessibility' else name]
    if name in ('author-workflows', 'mathjax', 'mathjs', 'accessibility', 'firefox', 'edge', 'safari') and asset_cache is not None:
        command += ['--asset-cache', str(asset_cache)]
    return command


def run_check(task, progress):
    name, root, destination, command = task
    start = time.monotonic()
    destination.mkdir(parents=True, exist_ok=True)
    with (destination/'run.log').open('w', encoding='utf-8') as log:
        try:
            # Native output reaches durable diagnostics before cancellation;
            # no communicate() pipe waits on an escaped Chrome child.
            process = subprocess.Popen(command, cwd=root, stdout=log, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0,
                env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONUTF8': '1'})
            # Do not use Popen's context manager: its exception exit can perform
            # an unbounded wait, defeating the explicit cancellation deadline.
            try:
                passed = process.wait(timeout=240) == 0
            except subprocess.TimeoutExpired as error:
                stop_processes([process.pid], include_roots=True)
                if process.poll() is None:
                    process.kill()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    log.write('Owned command did not exit during timeout cleanup.\n')
                log.write(str(error)+'\n')
                passed = False
            except KeyboardInterrupt:
                # Keep the worker alive so its coordinator can terminate
                # every owned descendant, including detached native groups.
                log.write('\nInterrupted; browser check was not completed.\n')
                log.flush()
                raise
        except OSError as error:
            log.write(str(error)+'\n')
            passed = False
    return dict(name=name, passed=passed, seconds=round(time.monotonic()-start, 2))


def run(root=ROOT, output=None, names=None, asset_cache=None, jobs=None):
    from setup import DEFAULT_WORKERS, report
    jobs = DEFAULT_WORKERS if jobs is None else jobs
    if jobs < 1:
        raise ValueError('--jobs must be at least 1')
    selected = list(dict.fromkeys(names or DEFAULT_CHECKS))
    if any(name not in CHECKS for name in selected):
        raise ValueError('Unknown browser check')
    root = Path(root).resolve()
    output = Path(output) if output else root / 'tests/.check-test-logs/browsers'
    output.mkdir(parents=True, exist_ok=True)
    tasks = [(name, root, output/name, browser_command(root, name, output/name, asset_cache))
             for name in selected]
    recorded = {}
    def failed(index, detail):
        name = selected[index]
        destination = output/name
        destination.mkdir(exist_ok=True)
        with (destination/'run.log').open('a', encoding='utf-8') as log:
            log.write(detail+'\n')
        recorded[index] = dict(name=name, passed=False, seconds=0)
    interrupted = False
    try:
        run_tasks(run_check, tasks, jobs, lambda index, result: recorded.__setitem__(index, result),
                  on_error=failed)
    except KeyboardInterrupt:
        interrupted = True
    results = [row for _, row in sorted(recorded.items())]
    for row in results:
        report('success' if row['passed'] else 'failure', 'Browser ' + row['name'],
            details=None if row['passed'] else 'Details: ' + str(output/row['name']/'run.log'))
    with interrupt_handlers(signal.SIG_IGN):
        (output/'results.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
        (output/'summary.json').write_text(json.dumps(dict(interrupted=interrupted,
            selected=selected, completed=[row['name'] for row in results],
            unfinished=[name for index, name in enumerate(selected) if index not in recorded]), indent=2), encoding='utf-8')
    if interrupted:
        report('warning', f'Browser checks interrupted; {len(results)} completed; {len(selected)-len(results)} unfinished.')
        raise KeyboardInterrupt
    return results


def _main(argv=None):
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


def main(argv=None):
    with interrupt_handlers():
        try:
            return _main(argv)
        except KeyboardInterrupt:
            return 130


if __name__ == '__main__':
    raise SystemExit(main())
