#!/usr/bin/env python3
# ------------------------------------------------------------------------------
#     WebQuiz | Grouped regression test runner
# ------------------------------------------------------------------------------
#     Copyright (C) Andrew Mathas, University of Sydney
#
#     Distributed under the GNU General Public License (GPL), version 3 or later.
#                   https://www.gnu.org/licenses/
#     This file is part of the WebQuiz system.
#     <Andrew.Mathas@sydney.edu.au>
# ------------------------------------------------------------------------------
"""Discover every regression test and report compact thematic groups."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import multiprocessing
import math
from contextlib import contextmanager, redirect_stdout, redirect_stderr
import os
import json
from pathlib import Path
import re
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
def captured_output():
    """Capture Python and native child output without hiding group headings."""
    with tempfile.TemporaryFile(mode='w+', encoding='utf-8', errors='replace') as stream:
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



def run_suite(suite):
    """Run a suite with Python and child-process diagnostics kept together."""
    with captured_output() as stream:
        result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
        stream.flush()
        stream.seek(0)
        output = stream.read()
    bad = [test for test, _ in result.failures + result.errors] + result.unexpectedSuccesses
    return dict(tests=result.testsRun, skipped=len(result.skipped), output=output,
                bad=sorted({test.id().split(' (', 1)[0] for test in bad}))


def run_worker(root, identifiers):
    """Run one unit, keeping module-added import paths in its persistent worker."""
    start = time.monotonic()
    root = Path(root)
    previous = Path.cwd()
    # Modules can add their checkout helpers once, then import them lazily in
    # later methods. Preserve those additions when the module is already cached.
    sys.path[:0] = [path for path in (str(root / 'tests'), str(root)) if path not in sys.path]
    os.chdir(root)
    try:
        result = run_suite(unittest.defaultTestLoader.loadTestsFromNames(identifiers))
        result.update(identifiers=identifiers, seconds=time.monotonic() - start, pid=os.getpid())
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
                          worker=worker['worker']))
    for worker in workers.values():
        worker['seconds'] = round(worker['seconds'], 6)
    return dict(tests=sum(result['tests'] for result in results),
                skipped=sum(result['skipped'] for result in results),
                bad=sorted({test for result in results for test in result['bad']}),
                output='\n'.join(f'Unit {index + 1}: ' + ', '.join(result['identifiers'])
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


def run_parallel_suite(tests, root, jobs, durations=None):
    """Dynamically assign whole scheduling units to persistent spawned workers."""
    units = scheduling_units(tests)
    workers = min(jobs, len(units))
    if workers == 1:
        return combine_results([run_worker(str(root), unit) for unit in units])
    durations = durations or {}
    ordered = sorted(enumerate(units), key=lambda item:
        (-durations.get(unit_key(item[1]), len(item[1])), item[0]))
    # Spawn also on Unix: forking would inherit imported modules and patched
    # state from discovery. Each worker needs a fresh test environment.
    with ProcessPoolExecutor(max_workers=workers,
                             mp_context=multiprocessing.get_context('spawn')) as pool:
        results = list(pool.map(run_worker, [str(root)] * len(ordered),
                                [unit for _, unit in ordered], chunksize=1))
    results = [result for _, result in sorted(zip(ordered, results), key=lambda item: item[0][0])]
    return combine_results(results)


def main(argv=None):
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
    groups = {title: [] for title, _ in GROUPS}
    groups['Other checks'] = []
    for test in flatten(unittest.defaultTestLoader.discover(str(root / 'tests'))):
        groups[group_name(test.id().split('.')[0])].append(test)
    total = failures = number = 0
    timings = []
    cache = root / 'tests/.check-test-logs/timings.json'
    durations = load_duration_cache(cache)
    for title, tests in groups.items():
        if not tests or (args.group and title not in args.group):
            continue
        workers = min(args.jobs, len(scheduling_units(tests)))
        heading = f'{title} ({len(tests)} tests, {workers} workers)' if workers > 1 else title
        report('heading', heading)
        start = time.monotonic()
        result = run_parallel_suite(tests, root, workers, durations)
        elapsed = time.monotonic() - start
        timings.append(dict(group=title, tests=result['tests'], seconds=round(elapsed, 2),
                            workers=workers, skipped=result['skipped'],
                            units=result['unit_timings'], worker_timings=result['worker_timings']))
        for unit in result['unit_timings']:
            if unit['seconds'] > 0:
                durations[unit_key(unit['tests'])] = unit['seconds']
        save_duration_cache(cache, durations)
        output = result['output']
        number += 1
        total += result['tests']
        count = len(result['bad'])
        failures += count
        if count:
            logs = root / 'tests/.check-test-logs'
            logs.mkdir(parents=True, exist_ok=True)
            log = logs / (re.sub(r'\W+', '-', title.lower()) + '.log')
            log.write_text(output, encoding='utf-8')
            report('failure', f"{count} of {result['tests']} tests failed", details='Details: ' + str(log.relative_to(root)))
        else:
            skipped = f"; {result['skipped']} skipped" if result['skipped'] else ''
            report('success', f"{result['tests']} tests passed ({elapsed:.1f}s){skipped}")
    args.report.write_text(json.dumps(dict(tests=total, failures=failures, groups=number,
                                          timings=timings)), encoding='utf-8')
    return 1 if failures or not total else 0


if __name__ == '__main__':
    raise SystemExit(main())
