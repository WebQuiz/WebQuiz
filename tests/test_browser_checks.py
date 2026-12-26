"""Bounded real-browser subprocess scheduling without launching Chrome."""
from contextlib import redirect_stderr
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import check_browsers as browsers


class BrowserCheckTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name) / 'reports'
        reporter = patch('setup.report')
        self.report = reporter.start()
        self.addCleanup(reporter.stop)

    def test_default_and_explicit_limits_run_concurrently_with_separate_logs(self):
        names = list(browsers.CHECKS)
        for requested, expected in ((None, 8), (3, 3)):
            with self.subTest(jobs=requested):
                lock = threading.Lock()
                barrier = threading.Barrier(expected)
                active = maximum = started = 0
                calls = []

                def run(command, **kwargs):
                    nonlocal active, maximum, started
                    destination = Path(command[command.index('--output') + 1])
                    with lock:
                        active += 1
                        started += 1
                        position = started
                        maximum = max(maximum, active)
                        calls.append((command, kwargs, destination))
                    try:
                        if position <= expected:
                            barrier.wait(timeout=5)
                        return subprocess.CompletedProcess(command, 0,
                            'stdout:' + destination.name, '\nstderr:' + destination.name)
                    finally:
                        with lock:
                            active -= 1

                with patch.object(browsers.subprocess, 'run', side_effect=run):
                    rows = browsers.run(ROOT, self.output, names, Path('/cached-assets'), jobs=requested)
                self.assertEqual(maximum, expected)
                self.assertEqual([row['name'] for row in rows], names)
                self.assertTrue(all(row['passed'] for row in rows))
                self.assertEqual(json.loads((self.output/'results.json').read_text()), rows)
                self.assertEqual(len({destination for _, _, destination in calls}), len(names))
                for command, kwargs, destination in calls:
                    self.assertEqual(destination.parent, self.output)
                    self.assertEqual((destination/'run.log').read_text(),
                                     'stdout:' + destination.name + '\nstderr:' + destination.name)
                    self.assertEqual(kwargs['cwd'], ROOT)
                    self.assertTrue(kwargs['capture_output'])
                    self.assertEqual(kwargs['timeout'], 240)
                    self.assertEqual('--asset-cache' in command,
                                     destination.name in ('author-workflows', 'mathjax'))

    def test_serial_uses_selected_order_and_deduplicates_checks(self):
        names = ['mathjax', 'reload', 'mathjax', 'interface']
        calls = []

        def run(command, **kwargs):
            calls.append(Path(command[command.index('--output') + 1]).name)
            return subprocess.CompletedProcess(command, 0, '', '')

        with patch.object(browsers.subprocess, 'run', side_effect=run), \
             patch.object(browsers, 'ThreadPoolExecutor', side_effect=AssertionError('serial executor')):
            rows = browsers.run(ROOT, self.output, names, jobs=1)
        self.assertEqual(calls, ['mathjax', 'reload', 'interface'])
        self.assertEqual([row['name'] for row in rows], calls)

    def test_results_and_reports_keep_selection_order_when_completion_order_differs(self):
        second_finished = threading.Event()

        def run(command, **kwargs):
            name = Path(command[command.index('--output') + 1]).name
            if name == 'reload':
                self.assertTrue(second_finished.wait(timeout=5))
            else:
                second_finished.set()
            return subprocess.CompletedProcess(command, 0, name, '')

        with patch.object(browsers.subprocess, 'run', side_effect=run):
            rows = browsers.run(ROOT, self.output, ['reload', 'start-page'], jobs=2)
        self.assertEqual([row['name'] for row in rows], ['reload', 'start-page'])
        self.assertEqual([call.args[1] for call in self.report.call_args_list],
                         ['Browser reload', 'Browser start-page'])

    def test_failure_timeout_and_launch_error_retain_logs_and_do_not_cancel_checks(self):
        names = ['reload', 'start-page', 'mathjax', 'interface']

        def run(command, **kwargs):
            name = Path(command[command.index('--output') + 1]).name
            if name == 'start-page':
                raise subprocess.TimeoutExpired(command, 240)
            if name == 'mathjax':
                raise OSError('Browser unavailable')
            return subprocess.CompletedProcess(command, int(name == 'reload'), 'stdout', 'stderr')

        with patch.object(browsers.subprocess, 'run', side_effect=run) as run:
            rows = browsers.run(ROOT, self.output, names, jobs=2)
        self.assertEqual(run.call_count, 4)
        self.assertEqual([row['passed'] for row in rows], [False, False, False, True])
        self.assertEqual((self.output/'reload/run.log').read_text(), 'stdoutstderr')
        self.assertIn('timed out', (self.output/'start-page/run.log').read_text())
        self.assertIn('Browser unavailable', (self.output/'mathjax/run.log').read_text())
        self.assertTrue((self.output/'interface/run.log').is_file())

    def test_cli_forwards_defaults_selection_cache_and_explicit_workers(self):
        for flags, expected in (([], 8), (['--jobs', '3'], 3), (['-j', '1'], 1)):
            with self.subTest(flags=flags), patch.object(browsers, 'run', return_value=[{'passed': True}]) as run:
                self.assertEqual(browsers.main(['--only', 'reload', '--asset-cache', '/cache', *flags]), 0)
                run.assert_called_once_with(output=None, names=['reload'], asset_cache=Path('/cache'), jobs=expected)
        with patch.object(browsers, 'run', return_value=[{'passed': False}]):
            self.assertEqual(browsers.main([]), 1)

    def test_invalid_workers_rejected_before_output_mutations(self):
        for value in (0, -1):
            with self.subTest(jobs=value):
                with self.assertRaises(ValueError):
                    browsers.run(ROOT, self.output, jobs=value)
                self.assertFalse(self.output.exists())
                with patch.object(browsers, 'run') as run, redirect_stderr(io.StringIO()), \
                     self.assertRaises(SystemExit):
                    browsers.main(['--jobs', str(value)])
                run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
