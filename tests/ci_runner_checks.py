"""Fast CI checks for workers and maintenance routing, without TeX or browsers.

Image lifecycle fixtures require NumPy and Pillow; CI supplies them via uv.
"""
import argparse
from contextlib import redirect_stderr, redirect_stdout
import json
import os
from pathlib import Path
import platform
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Tee:
    def __init__(self, *streams):
        self.streams = streams
    def write(self, text):
        for stream in self.streams:
            stream.write(text)
            stream.flush()
        return len(text)
    def flush(self):
        for stream in self.streams:
            stream.flush()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
    import test_grouped_tests
    import test_browser_checks
    import test_setup
    import test_build_docs
    suite = unittest.TestSuite()
    suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(test_grouped_tests.GroupedTestsTests))
    suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(test_browser_checks.BrowserCheckTests))
    suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(test_build_docs.DocumentationEntryPointTests))
    for method in (
        "test_interrupted_runner_never_reports_success_or_zero_test_failure",
        "test_parent_interrupt_waits_for_child_cleanup_before_removing_report_directory",
        "test_test_runner_sigbreak_handler_cleanup_and_restoration",
    ):
        suite.addTest(test_setup.SetupTests(method))
    release = unittest.defaultTestLoader.loadTestsFromTestCase(test_setup.ReleaseOptionsTests)
    for case in release:
        method = case.id().rsplit('.', 1)[-1]
        if os.name == 'nt' and method == 'test_check_release_wrapper_forwards_options_from_another_directory':
            def posix_only(case=case):
                case.skipTest('The shell entrypoint requires POSIX; native setup.py routing runs on Windows')
            setattr(case, method, posix_only)
        suite.addTest(case)
    previous = {name: os.environ.get(name) for name in
                ('WEBQUIZ_TEST_DIAGNOSTICS', 'PYTHONDONTWRITEBYTECODE', 'PYTHONUTF8')}
    os.environ.update(WEBQUIZ_TEST_DIAGNOSTICS=str(output), PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1')
    started = time.monotonic()
    try:
        with (output / 'unittest.log').open('w', encoding='utf-8') as log:
            tee = Tee(sys.stdout, log)
            with redirect_stdout(tee), redirect_stderr(tee):
                result = unittest.TextTestRunner(stream=tee, verbosity=2).run(suite)
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
    report = dict(platform=sys.platform, python=platform.python_version(),
                  suites=['test_grouped_tests.GroupedTestsTests', 'test_browser_checks.BrowserCheckTests',
                          'test_setup.ReleaseOptionsTests', 'test_build_docs.DocumentationEntryPointTests',
                          'test_setup.SetupTests (selected runner cancellation cases)'],
                  tests=result.testsRun, failures=len(result.failures), errors=len(result.errors),
                  skipped=[dict(test=case.id(), reason=reason) for case, reason in result.skipped],
                  seconds=round(time.monotonic() - started, 3), passed=result.wasSuccessful())
    (output / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())
