"""Typed configuration, formatter loading and command diagnostics from the review."""
from contextlib import chdir, redirect_stdout
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
import webquiz_util as util
from webquiz_xml import QuizHandler
SPEC = importlib.util.spec_from_file_location('cli_review_settings', ROOT / 'webquiz/webquiz.py')
cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cli)


class ConfigurationReviewTests(unittest.TestCase):
    def test_time_limits_share_validation_across_settings_and_xml(self):
        for value, expected in [('0', 0), ('7', 7), (' +07 ', 7)]:
            defaults = cli.WebQuizSettings(load_personal=False)
            defaults['time_limit'] = value
            quiz = QuizHandler(defaults)
            quiz.set_default_attribute('time_limit', value)
            self.assertEqual(defaults['time_limit'], expected)
            self.assertEqual(quiz.time_limit, expected)
        for value in ('-1', '1.5', 'many', '', 'NaN'):
            with self.subTest(value=value), redirect_stdout(io.StringIO()):
                defaults = cli.WebQuizSettings(load_personal=False)
                with self.assertRaises(SystemExit):
                    defaults['time_limit'] = value
                self.assertEqual(defaults['time_limit'], 0)
                with self.assertRaises(SystemExit):
                    QuizHandler(defaults).set_default_attribute('time_limit', value)

    def test_invalid_xml_boolean_is_not_silently_false(self):
        defaults = cli.WebQuizSettings(load_personal=False)
        for key in ('feedback', 'shuffle_questions', 'one_page', 'debugging', 'pst2pdf'):
            with self.subTest(key=key), redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
                QuizHandler(defaults).set_default_attribute(key, 'not-a-boolean')

    def test_formatter_accepts_modules_dotted_modules_and_python_paths(self):
        with tempfile.TemporaryDirectory(prefix='webquiz formatters ') as temporary:
            directory = Path(temporary)
            package = directory / 'review_formatter_package'
            package.mkdir()
            (package / '__init__.py').write_text('')
            (package / 'layout.py').write_text('def write_web_page(quiz): return "dotted:" + quiz\n')
            source = directory / 'local_layout.py'
            source.write_text('from helper import marker\ndef write_web_page(quiz): return marker + quiz\n')
            (directory / 'helper.py').write_text('marker = "file:"\n')
            old_path = sys.path[:]
            sys.path.insert(0, str(directory))
            try:
                with chdir(directory):
                    for value, expected in [('review_formatter_package.layout', 'dotted:x'),
                                            ('local_layout', 'file:x'),
                                            (str(source), 'file:x'),
                                            (str(source.with_suffix('')), 'file:x')]:
                        with self.subTest(formatter=value):
                            before = sys.path[:]
                            self.assertEqual(util.load_formatter(value)('x'), expected)
                            self.assertEqual(sys.path, before)
                    standalone = directory / 'extensionless'
                    standalone.write_text('def write_web_page(quiz): return quiz\n')
                    self.assertEqual(util.load_formatter(str(standalone))('ok'), 'ok')
            finally:
                sys.path[:] = old_path
                for name in ('helper', 'local_layout', 'review_formatter_package', 'review_formatter_package.layout'):
                    sys.modules.pop(name, None)

    def test_invalid_formatter_has_a_controlled_cli_diagnostic(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            rcfile = directory / 'webquizrc'
            rcfile.write_text('webquiz-url = /assets\n')
            formatter = directory / 'invalid.py'
            formatter.write_text('write_web_page = 42\n')
            result = subprocess.run([sys.executable, str(ROOT / 'webquiz/webquiz.py'),
                                     '--rcfile', str(rcfile), '--webquiz-layout', str(formatter), 'quiz.xml'],
                                    text=True, capture_output=True, timeout=20)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('cannot load quiz formatter', result.stdout + result.stderr)
            self.assertIn('callable write_web_page', result.stdout + result.stderr)
            self.assertNotIn('unknown problem', result.stdout + result.stderr)

    def test_command_output_is_visible_and_available_to_callers(self):
        for status in (0, 7):
            command = [sys.executable, '-c', f'import sys; print("compiler warning é"); sys.exit({status})']
            with redirect_stdout(io.StringIO()) as output:
                result = util.run(command)
            self.assertEqual(result.returncode, status)
            self.assertEqual(result.stdout.decode(), 'compiler warning é\n')
            self.assertEqual(output.getvalue(), 'compiler warning é\n')
            with redirect_stdout(io.StringIO()) as output:
                result = util.quiet_run(command)
            self.assertEqual(output.getvalue(), 'compiler warning é\n' if status else '')
            with redirect_stdout(io.StringIO()) as output:
                result = util.silent_run(command)
            self.assertEqual(result.returncode, status)
            self.assertEqual(output.getvalue(), '')

    def test_pst2pdf_spaced_filename_fails_before_touching_existing_products(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temporary, chdir(temporary):
            product = Path('quiz with spaces-pdf.tex')
            product.write_bytes(b'original author file')
            with patch.object(cli.subprocess, 'run') as run, redirect_stdout(io.StringIO()) as output:
                with self.assertRaises(SystemExit):
                    cli.preprocess_with_pst2pdf(SimpleNamespace(debugging=False), 'quiz with spaces')
            self.assertIn('pst2pdf does not support spaces', output.getvalue())
            self.assertEqual(product.read_bytes(), b'original author file')
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
