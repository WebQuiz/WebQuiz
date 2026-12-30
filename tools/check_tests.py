#!/usr/bin/env python3
# ------------------------------------------------------------------------------
#     WebQuiz | Grouped regression test runner
# ------------------------------------------------------------------------------
#     Copyright (C) Andrew Mathas, University of Sydney
#
#     Distributed under the GNU General Public License (GPL), version 3 or later.
#                   https://www.gnu.org/licenses/
#     This file is part of the WebQuiz system.
#     <andrew.mathas@gmail.com>
# ------------------------------------------------------------------------------
"""Discover every regression test and report compact thematic groups."""
import argparse
from multiprocessing.connection import wait
import multiprocessing
import math
from contextlib import contextmanager, redirect_stdout, redirect_stderr
import os
import json
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from setup import DEFAULT_WORKERS, report

GROUPS = [
    ('Browser behaviour', r'minified_runtime|encoding|choice_review|content_signature|crypto_runtime|external_runtime|normalised_text|reload_runtime|start_page|ui|aes|quiz_codec|mathjax'),
    ('LaTeX and TeX4ht', r'latex|tex_pipeline|pst2pdf|dtd|xml_headings'),
    ('Settings and results', r'author_tools|cli_review|marking_options|recorder_options|recorder_storage|external_recording|external_generation|submission_dedup|settings_recovery'),
    ('Conversion and publication', r'publication|cleanup|filename|generation|output_directories|url_emission|review'),
    ('Appearance and documentation', r'themes|languages|manual|build_docs|check_images|assets_review'),
    ('Packaging and release', r'setup|cdn|dependency_versions|public_headers|grouped_tests|javascript_assets|release_tags'),
]


def _interrupt_signals():
    signals = [signal.SIGINT]
    if hasattr(signal, 'SIGBREAK'):
        signals.append(signal.SIGBREAK)
    return signals


def _set_interrupt_handlers(handler):
    return {number: signal.signal(number, handler) for number in _interrupt_signals()}


def _restore_interrupt_handlers(previous):
    for number, handler in previous.items():
        signal.signal(number, handler)


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def group_name(module):
    for title, pattern in GROUPS:
        if re.match('(?:' + pattern + ')', module.removeprefix('test_')):
            return title
    return 'Other checks'


@contextmanager
def captured_output(path=None):
    """Capture Python and native child output without hiding group headings."""
    target = (open(path, 'w+', encoding='utf-8', errors='replace', buffering=1) if path is not None
              else tempfile.TemporaryFile(mode='w+', encoding='utf-8', errors='replace', buffering=1))
    with target as stream:
        sys.stdout.flush()
        sys.stderr.flush()
        saved = [os.dup(1), os.dup(2)]
        try:
            os.dup2(stream.fileno(), 1)
            os.dup2(stream.fileno(), 2)
            with redirect_stdout(stream), redirect_stderr(stream):
                yield stream
        finally:
            stream.flush()
            for descriptor, original in enumerate(saved, 1):
                os.dup2(original, descriptor)
                os.close(original)



def run_suite(suite, log_path=None):
    """Keep completed-test counts and available diagnostics after interruption."""
    recorded = []

    class Result(unittest.TextTestResult):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.completed_ids = []
            recorded.append(self)

        def stopTest(self, test):
            # TestCase calls stopTest from a finally block even on Ctrl-C.
            if not isinstance(sys.exc_info()[1], KeyboardInterrupt):
                self.completed_ids.append(test.id())
            super().stopTest(test)

    interrupted = False
    with captured_output(log_path) as stream:
        try:
            if not isinstance(suite, unittest.TestSuite):
                suite = suite()
            unittest.TextTestRunner(stream=stream, verbosity=2, resultclass=Result).run(suite)
        except KeyboardInterrupt:
            interrupted = True
            stream.write('\nInterrupted; remaining tests in this unit were not run.\n')
        stream.flush()
        stream.seek(0)
        output = stream.read()
    result = recorded[0] if recorded else None
    bad = ([test for test, _ in result.failures + result.errors] + result.unexpectedSuccesses
           if result is not None else [])
    completed = result.completed_ids if result is not None else []
    return dict(tests=len(completed), skipped=len(result.skipped) if result is not None else 0,
                output=output, bad=sorted({test.id().split(' (', 1)[0] for test in bad}),
                completed_ids=completed, interrupted=interrupted, complete=not interrupted)


def run_worker(root, identifiers, log_path=None):
    """Run one unit, keeping module-added import paths in its persistent worker."""
    # On Python 3.12/Windows monotonic can have a roughly 15 ms tick.
    # Scheduling hints need the high-resolution elapsed-time clock instead.
    start = time.perf_counter()
    root = Path(root)
    previous = Path.cwd()
    sys.path[:0] = [path for path in (str(root / 'tests'), str(root)) if path not in sys.path]
    os.chdir(root)
    try:
        result = run_suite(lambda: unittest.defaultTestLoader.loadTestsFromNames(identifiers), log_path)
        result.update(identifiers=identifiers, seconds=time.perf_counter() - start, pid=os.getpid())
        return result
    finally:
        os.chdir(previous)


def scheduling_units(tests):
    """Split TeX methods, while avoiding repeated non-TeX class fixtures.

    For example ThemeTests compiles every stylesheet in setUpClass. Keeping its
    methods together avoids compiling the same themes once per worker. TeX
    classes only probe installed tools, so their methods remain independent.
    """
    units, fixtures = [], {}
    for test in tests:
        cls = type(test)
        own_fixture = any(getattr(getattr(cls, name), '__func__', None) is not
                          getattr(getattr(unittest.TestCase, name), '__func__', None)
                          for name in ('setUpClass', 'tearDownClass'))
        if group_name(test.id().split('.')[0]) != 'LaTeX and TeX4ht' and own_fixture:
            key = cls.__module__, cls.__qualname__
            if key not in fixtures:
                fixtures[key] = []
                units.append(fixtures[key])
            fixtures[key].append(test.id())
        else:
            units.append([test.id()])
    return units


def combine_results(results):
    """Keep diagnostics in discovery order, independent of worker completion."""
    workers, units = {}, []
    for index, result in enumerate(results):
        worker = workers.setdefault(result['pid'], dict(
            worker=len(workers) + 1, pid=result['pid'], units=0, tests=0, seconds=0))
        worker['units'] += 1
        worker['tests'] += result['tests']
        worker['seconds'] += result['seconds']
        units.append(dict(tests=result['identifiers'], seconds=round(result['seconds'], 6),
                          worker=worker['worker'], complete=result.get('complete', True),
                          completed_tests=result.get('completed_ids', result['identifiers'])))
    for worker in workers.values():
        worker['seconds'] = round(worker['seconds'], 6)
    return dict(tests=sum(result['tests'] for result in results),
                skipped=sum(result['skipped'] for result in results),
                bad=sorted({test for result in results for test in result['bad']}),
                output='\n'.join(f"Unit {result.get('unit_index', index) + 1}: " + ', '.join(result['identifiers'])
                                 + '\n' + result['output'] for index, result in enumerate(results)),
                unit_timings=units, worker_timings=list(workers.values()))


def unit_key(identifiers):
    return '\n'.join(identifiers)


def load_duration_cache(path):
    """Previous durations are ordering hints only; every test always runs."""
    try:
        saved = json.loads(path.read_text(encoding='utf-8'))
        if saved.get('version') != 1:
            return {}
        return {key: value for key, value in saved['units'].items()
                if isinstance(key, str) and type(value) in (int, float)
                and math.isfinite(value) and value > 0}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def save_duration_cache(path, durations):
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix='.timings-', delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(dict(version=1, units=durations), stream, sort_keys=True)
            stream.write('\n')
        os.replace(temporary, path)
    except OSError:
        # A read-only checkout may still run tests and write its requested report.
        pass
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def atomic_json(path, value):
    """Publish a complete result record; interrupted writers leave no half JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix='.test-result-', delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream)
            stream.write('\n')
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _park_cancelled_worker():
    # Keep the process ancestry available until the parent cleans its native
    # children. Reap terminated direct children before the worker is stopped.
    _set_interrupt_handlers(signal.SIG_IGN)
    while True:
        if os.name == 'posix':
            try:
                while os.waitpid(-1, os.WNOHANG)[0]:
                    pass
            except ChildProcessError:
                pass
        time.sleep(0.02)


def _worker_loop(root, connection, cancelled, directory):
    _set_interrupt_handlers(signal.SIG_IGN)
    if os.name == 'posix':
        os.setsid()
    connection.send(('ready', os.getpid()))
    try:
        while True:
            command = connection.recv()
            if cancelled.is_set() or command[0] == 'cancel':
                _park_cancelled_worker()
            if command[0] == 'stop':
                return
            _, index, identifiers = command
            if cancelled.is_set():
                _park_cancelled_worker()
            connection.send(('started', index))
            _set_interrupt_handlers(signal.default_int_handler)
            result = run_worker(root, identifiers, Path(directory) / f'{index}.log')
            _set_interrupt_handlers(signal.SIG_IGN)
            result['unit_index'] = index
            result.pop('output')  # The named log also survives forced cancellation.
            atomic_json(Path(directory) / f'{index}.json', result)
            connection.send(('done', index))
            if result['interrupted']:
                cancelled.set()
            if cancelled.is_set():
                _park_cancelled_worker()
    except (EOFError, BrokenPipeError):
        return
    finally:
        connection.close()


def _start_worker(context, root, cancelled, directory):
    parent, child = context.Pipe()
    process = context.Process(target=_worker_loop,
        args=(str(root), child, cancelled, str(directory)))
    process.start()
    child.close()
    return dict(process=process, connection=parent, ready=False, active=None, closed=False)


def _posix_processes():
    """Public ps data, used only to identify descendants of owned workers."""
    try:
        result = subprocess.run(['ps', '-axo', 'pid=,ppid=,pgid=,lstart='],
                                capture_output=True, text=True, timeout=0.5)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    rows = {}
    for line in result.stdout.splitlines():
        fields = line.split(None, 3)
        if len(fields) == 4 and all(field.isdecimal() for field in fields[:3]):
            rows[int(fields[0])] = (int(fields[1]), int(fields[2]), fields[3])
    return rows


def _owned_descendants(workers):
    rows = _posix_processes()
    owned = {worker['process'].pid for worker in workers}
    while additions := {pid for pid, (parent, _, _) in rows.items() if parent in owned} - owned:
        owned.update(additions)
    roots = {worker['process'].pid for worker in workers}
    return {pid: (rows[pid][1], rows[pid][2]) for pid in owned - roots if pid in rows}


def _signal_descendants(owned, signum):
    current = _posix_processes()
    for pid, identity in owned.items():
        # Recheck the group and birth stamp; never signal an unrelated reused PID.
        if pid in current and (current[pid][1], current[pid][2]) == identity:
            try:
                os.kill(pid, signum)
            except ProcessLookupError:
                pass


def _signal_worker(worker, signum):
    process = worker['process']
    try:
        if os.name == 'posix' and worker['ready']:
            os.killpg(process.pid, signum)
        elif process.is_alive():
            process.kill() if signum == getattr(signal, 'SIGKILL', None) else process.terminate()
    except ProcessLookupError:
        pass


def _wait_workers(workers, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline and any(w['process'].is_alive() for w in workers):
        time.sleep(0.02)


def _cleanup_workers(workers, interrupted):
    workers = [worker for worker in workers if not worker.get('closed')]
    if not workers:
        return
    if os.name == 'nt':
        # Workers remain alive on cancellation, so taskkill can identify their
        # complete owned descendant trees, including new console/process groups.
        taskkill = str(Path(os.environ.get('SystemRoot', 'C:/Windows')) / 'System32/taskkill.exe')
        command = [taskkill, '/F', '/T']
        for worker in workers:
            if worker['process'].is_alive():
                command += ['/PID', str(worker['process'].pid)]
        if len(command) > 3:
            try:
                subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                pass
    else:
        descendants = _owned_descendants(workers)
        for worker in workers:
            try:
                worker['connection'].send(('cancel' if interrupted else 'stop',))
            except (OSError, EOFError):
                pass
        if interrupted:
            for worker in workers:
                if worker['ready']:
                    _signal_worker(worker, signal.SIGINT)
        _wait_workers(workers, 0.35)
        descendants.update(_owned_descendants(workers))
        # Stop native children before their worker, allowing it to reap them.
        _signal_descendants(descendants, signal.SIGTERM)
        time.sleep(0.1)
        _signal_descendants(descendants, signal.SIGKILL)
        time.sleep(0.1)
    for worker in workers:
        _signal_worker(worker, signal.SIGTERM)
    _wait_workers(workers, 0.3)
    for worker in workers:
        _signal_worker(worker, getattr(signal, 'SIGKILL', signal.SIGTERM))
    deadline = time.monotonic() + 0.5
    for worker in workers:
        worker['process'].join(max(0, deadline - time.monotonic()))
        worker['connection'].close()


def run_parallel_suite(tests, root, jobs, durations=None):
    """Dynamically dispatch one unit at a time to explicitly owned workers."""
    units = scheduling_units(tests)
    if not units:
        return {**combine_results([]), 'interrupted': False, 'unfinished_tests': []}
    durations = durations or {}
    ordered = sorted(enumerate(units), key=lambda item:
        (-durations.get(unit_key(item[1]), len(item[1])), item[0]))
    context = multiprocessing.get_context('spawn')
    cancelled = context.Event()
    workers, active, records = [], {}, {}
    remaining = iter(ordered)
    interrupt_requested = [False]

    def interrupt_handler(*_):
        # A Python signal handler must not acquire the shared Event's lock.
        interrupt_requested[0] = True

    def should_cancel():
        if interrupt_requested[0]:
            cancelled.set()
        return cancelled.is_set()

    previous_handler = _set_interrupt_handlers(interrupt_handler)
    interrupted = False
    result = None
    try:
        with tempfile.TemporaryDirectory(prefix='webquiz-test-workers-') as temporary:
            directory = Path(temporary)
            try:
                for _ in range(min(jobs, len(units))):
                    if should_cancel():
                        break
                    workers.append(_start_worker(context, root, cancelled, directory))
                completed = 0
                while completed < len(units) and not should_cancel():
                    connections = [w['connection'] for w in workers if not w['closed']]
                    for connection in wait(connections, timeout=0.05):
                        worker = next(w for w in workers if w['connection'] is connection)
                        try:
                            message = connection.recv()
                        except (EOFError, OSError):
                            message = ('exited',)
                        if message[0] == 'ready':
                            worker['ready'] = True
                        elif message[0] == 'started':
                            continue
                        elif message[0] == 'done':
                            index = message[1]
                            records[index] = json.loads((directory / f'{index}.json').read_text())
                            worker['active'] = None
                            completed += 1
                            if records[index]['interrupted']:
                                cancelled.set()
                        else:
                            index = worker['active']
                            if index is None:
                                item = next(remaining, None)
                                if item is not None:
                                    index = item[0]
                            if index is not None:
                                records[index] = dict(tests=0, skipped=0, bad=units[index],
                                    completed_ids=[], identifiers=units[index], seconds=0,
                                    pid=worker['process'].pid, unit_index=index, complete=True,
                                    interrupted=False)
                                (directory / f'{index}.log').write_text('Worker exited before reporting its unit.\n')
                                worker['active'] = None
                                completed += 1
                            # A crashed worker is a failing unit, not a user cancellation.
                            # Replace it so unrelated queued checks still run.
                            _cleanup_workers([worker], False)
                            worker['closed'] = True
                            if completed < len(units) and not should_cancel():
                                workers.append(_start_worker(context, root, cancelled, directory))
                            continue
                        if worker['ready'] and worker['active'] is None and not should_cancel():
                            item = next(remaining, None)
                            if item is not None:
                                index, identifiers = item
                                active[index] = (worker['process'].pid, time.perf_counter())
                                worker['active'] = index
                                connection.send(('run', index, identifiers))
                interrupted = should_cancel()
            except KeyboardInterrupt:
                cancelled.set()
                interrupted = True
            finally:
                if interrupted:
                    cancelled.set()
                _cleanup_workers(workers, interrupted)
            interrupted = interrupted or interrupt_requested[0]
            for index, identifiers in enumerate(units):
                path = directory / f'{index}.json'
                if path.is_file():
                    records[index] = json.loads(path.read_text())
                elif index in active and index not in records:
                    pid, started = active[index]
                    records[index] = dict(tests=0, skipped=0, bad=[], completed_ids=[],
                        identifiers=identifiers, seconds=time.perf_counter() - started,
                        pid=pid, unit_index=index, complete=False, interrupted=True)
                if index in records:
                    log = directory / f'{index}.log'
                    records[index]['output'] = log.read_text(errors='replace') if log.exists() else ''
            finished = {identifier for row in records.values() for identifier in
                        (row['identifiers'] if row['complete'] else row['completed_ids'])}
            result = combine_results([row for _, row in sorted(records.items())])
            result.update(interrupted=interrupted,
                          unfinished_tests=[identifier for unit in units for identifier in unit
                                            if identifier not in finished])
            return result
    finally:
        if result is not None and interrupt_requested[0]:
            result['interrupted'] = True
        _restore_interrupt_handlers(previous_handler)


def _main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('-j', '--jobs', type=int, default=DEFAULT_WORKERS,
                        help='parallel workers for every selected test group (default: 8; 1 runs serially)')
    parser.add_argument('--group', action='append',
                        choices=[title for title, _ in GROUPS] + ['Other checks'],
                        help='run only this group (repeatable)')
    args = parser.parse_args(argv)
    if args.jobs < 1:
        parser.error('--jobs must be at least 1')
    root = args.root.resolve()
    sys.path.insert(0, str(root / 'tests'))
    total = failures = number = selected = 0
    timings, unfinished = [], []
    interrupted = False
    cache = root / 'tests/.check-test-logs/timings.json'
    durations = load_duration_cache(cache)
    groups = {title: [] for title, _ in GROUPS}
    groups['Other checks'] = []
    try:
        for test in flatten(unittest.defaultTestLoader.discover(str(root / 'tests'))):
            groups[group_name(test.id().split('.')[0])].append(test)
        selected = sum(len(tests) for title, tests in groups.items()
                       if not args.group or title in args.group)
        for title, tests in groups.items():
            if not tests or (args.group and title not in args.group):
                continue
            workers = min(args.jobs, len(scheduling_units(tests)))
            heading = f'{title} ({len(tests)} tests, {workers} workers)' if workers > 1 else title
            report('heading', heading)
            start = time.perf_counter()
            result = run_parallel_suite(tests, root, workers, durations)
            elapsed = time.perf_counter() - start
            interrupted = result['interrupted']
            unfinished.extend(result['unfinished_tests'])
            timings.append(dict(group=title, tests=result['tests'], seconds=round(elapsed, 2),
                                workers=workers, skipped=result['skipped'], interrupted=interrupted,
                                units=result['unit_timings'], worker_timings=result['worker_timings']))
            for unit in result['unit_timings']:
                if unit['complete'] and unit['seconds'] > 0:
                    durations[unit_key(unit['tests'])] = unit['seconds']
            save_duration_cache(cache, durations)
            number += 1
            total += result['tests']
            count = len(result['bad'])
            failures += count
            if count or interrupted:
                logs = root / 'tests/.check-test-logs'
                logs.mkdir(parents=True, exist_ok=True)
                log = logs / (re.sub(r'\W+', '-', title.lower()) + '.log')
                log.write_text(result['output'], encoding='utf-8')
                message = (f"Interrupted; {result['tests']} completed tests recorded" if interrupted
                           else f"{count} of {result['tests']} tests failed")
                report('failure', message, details='Details: ' + str(log.relative_to(root)))
            else:
                skipped = f"; {result['skipped']} skipped" if result['skipped'] else ''
                report('success', f"{result['tests']} tests passed ({elapsed:.1f}s){skipped}")
            if interrupted:
                seen = {row['group'] for row in timings}
                unfinished.extend(test.id() for group, pending in groups.items()
                                  if group not in seen and (not args.group or group in args.group)
                                  for test in pending)
                break
    except KeyboardInterrupt:
        interrupted = True
    if interrupted:
        finished = {name for row in timings for unit in row['units'] for name in
                    (unit['tests'] if unit['complete'] else unit['completed_tests'])}
        unfinished = [test.id() for title, tests in groups.items()
                      if not args.group or title in args.group
                      for test in tests if test.id() not in finished]
    summary = dict(tests=total, failures=failures, groups=number, timings=timings,
                   interrupted=interrupted, selected_tests=selected, unfinished_tests=unfinished)
    # A second Ctrl-C must not interrupt cleanup/report publication.
    previous = _set_interrupt_handlers(signal.SIG_IGN)
    try:
        try:
            atomic_json(args.report, summary)
        except OSError as error:
            if not interrupted:
                report('failure', 'Could not write test report', details=str(error))
                return 1
            fallback = root / 'tests/.check-test-logs/interrupted-report.json'
            try:
                atomic_json(fallback, summary)
            except OSError:
                pass
            report('failure', 'Interrupted test report retained in diagnostics when writable', details=str(error))
    finally:
        _restore_interrupt_handlers(previous)
    return 130 if interrupted else 1 if failures or not total else 0


def main(argv=None):
    # Windows CTRL_BREAK_EVENT can arrive during discovery or between groups,
    # before the worker coordinator installs its cancellation-only handler.
    previous = _set_interrupt_handlers(signal.default_int_handler)
    try:
        return _main(argv)
    finally:
        _restore_interrupt_handlers(previous)


if __name__ == '__main__':
    raise SystemExit(main())
