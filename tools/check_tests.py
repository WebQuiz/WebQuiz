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
from setup import report

GROUPS = [
    ('Browser behaviour', r'encoding|choice_review|content_signature|crypto_runtime|external_runtime|normalised_text|reload_runtime|start_page|ui|aes|quiz_codec'),
    ('LaTeX and TeX4ht', r'latex|tex_pipeline|pst2pdf|dtd|xml_headings'),
    ('Settings and results', r'cli_review|marking_options|recorder_options|external_recording|external_generation|submission_dedup|settings_recovery'),
    ('Conversion and publication', r'publication|cleanup|filename|generation|output_directories|url_emission|review'),
    ('Appearance and documentation', r'themes|languages|manual|build_docs|check_images|assets_review'),
    ('Packaging and release', r'setup|cdn|public_headers|grouped_tests'),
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    sys.path.insert(0, str(root / 'tests'))
    groups = {title: [] for title, _ in GROUPS}
    groups['Other checks'] = []
    for test in flatten(unittest.defaultTestLoader.discover(str(root / 'tests'))):
        groups[group_name(test.id().split('.')[0])].append(test)
    total = failures = number = 0
    for title, tests in groups.items():
        if not tests:
            continue
        report('heading', title)
        start = time.monotonic()
        with captured_output() as stream:
            result = unittest.TextTestRunner(stream=stream, verbosity=2).run(unittest.TestSuite(tests))
            stream.flush()
            stream.seek(0)
            output = stream.read()
        number += 1
        total += result.testsRun
        # Multiple failed subtests still represent one failing test method.
        bad = [test for test, _ in result.failures + result.errors] + result.unexpectedSuccesses
        count = len({test.id().split(' (', 1)[0] for test in bad})
        failures += count
        if count:
            logs = root / 'tests/.check-test-logs'
            logs.mkdir(parents=True, exist_ok=True)
            log = logs / (re.sub(r'\W+', '-', title.lower()) + '.log')
            log.write_text(output, encoding='utf-8')
            report('failure', f'{count} of {result.testsRun} tests failed', details='Details: ' + str(log.relative_to(root)))
        else:
            skipped = f'; {len(result.skipped)} skipped' if result.skipped else ''
            report('success', f'{result.testsRun} tests passed ({time.monotonic()-start:.1f}s){skipped}')
    args.report.write_text(json.dumps(dict(tests=total, failures=failures, groups=number)), encoding='utf-8')
    return 1 if failures or not total else 0


if __name__ == '__main__':
    raise SystemExit(main())
