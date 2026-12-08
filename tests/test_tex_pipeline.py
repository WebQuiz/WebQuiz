"""Failed compiler runs must not be turned into apparently usable quizzes."""
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
from webquiz_makequiz import MakeWebQuiz


class TexPipelineTests(unittest.TestCase):
    @contextmanager
    def compiler(self, status, log=''):
        with tempfile.TemporaryDirectory(prefix='webquiz-compiler-test-') as temporary:
            previous = Path.cwd()
            os.chdir(temporary)
            try:
                maker = MakeWebQuiz.__new__(MakeWebQuiz)
                maker.quiz_name = maker.quiz_file = 'quiz'
                maker.pending_outputs = {}
                maker.immutable_outputs = set()
                maker.settings = SimpleNamespace(settings={'engine': {'values': {'latex': ''}}})
                maker.options = SimpleNamespace(talk=lambda message: None, draft=True, engine='latex',
                    shell_escape=False, make4ht_options='', run=Mock(return_value=subprocess.CompletedProcess([], status)))
                maker.webquiz_error = Mock(side_effect=SystemExit(1))
                if log:
                    Path('quiz.log').write_text(log, encoding='utf-8')
                # Old output must not be read after a failed compiler run.
                Path('quiz.html').write_text('<webquiz>stale previous output</webquiz>', encoding='utf-8')
                yield maker
                self.assertFalse(Path('quiz.html.orig').exists())
                self.assertFalse(Path('quiz.xml').exists())
            finally:
                os.chdir(previous)

    def test_images_on_one_line_are_copied_and_backups_require_debugging(self):
        for debugging in (False, True):
            with self.subTest(debugging=debugging), tempfile.TemporaryDirectory() as directory:
                previous = Path.cwd()
                os.chdir(directory)
                try:
                    maker = MakeWebQuiz.__new__(MakeWebQuiz)
                    maker.quiz_name = maker.quiz_file = 'quiz space'
                    maker.pending_outputs = {}
                    maker.immutable_outputs = set()
                    maker.settings = SimpleNamespace(settings={'engine': {'values': {'latex': ''}}})
                    maker.options = SimpleNamespace(talk=lambda message: None, draft=True, engine='latex',
                        shell_escape=False, debugging=debugging, make4ht_options='--build-file "build file.mk4"',
                        run=Mock(return_value=subprocess.CompletedProcess([], 0)))
                    Path('quiz space.html').write_text('<img src="image_one.png"><object data="image-two.svg"></object>'
                                                     '<img src="image_one.png">\n', encoding='utf-8')
                    Path('image_one.png').write_bytes(b'png')
                    Path('image-two.svg').write_text('<svg/>')
                    maker.htlatex_quiz_file()
                    output = Path('quiz space.xml').read_text()
                    png = next(path for path in maker.immutable_outputs if path.suffix == '.png')
                    svg = next(path for path in maker.immutable_outputs if path.suffix == '.svg')
                    self.assertEqual(output.count('src="' + png.as_posix() + '"'), 2)
                    self.assertIn('data="' + svg.as_posix() + '"', output)
                    self.assertEqual(maker.pending_outputs[png], b'png')
                    self.assertEqual(maker.pending_outputs[svg], b'<svg/>')
                    self.assertTrue(Path('image_one.png').exists(), 'Keep author-supplied originals')
                    self.assertFalse(Path('quiz space.html.orig').exists())
                    self.assertEqual(Path('quiz space.html.orig') in maker.pending_outputs, debugging)
                    command = maker.options.run.call_args.args[0]
                    self.assertEqual(command[-1], 'quiz space.tex')
                    self.assertIn('build file.mk4', command)
                finally:
                    os.chdir(previous)

    def test_nonzero_make4ht_exit_rejects_stale_output(self):
        with self.compiler(7) as maker:
            with self.assertRaises(SystemExit):
                maker.htlatex_quiz_file()
            maker.webquiz_error.assert_called_once()
            message = maker.webquiz_error.call_args.args[0]
            self.assertIn('make4ht failed for quiz.tex (exit 7)', message)
            self.assertIn('Full log:', message)

    def test_zero_exit_does_not_hide_tex_errors_in_the_log(self):
        log = '! Package webquiz Error: Only one feedback per option\n is allowed!.\n\nSee the manual.\n'
        with self.compiler(0, log) as maker:
            with self.assertRaises(SystemExit):
                maker.htlatex_quiz_file()
            maker.webquiz_error.assert_called_once()
            message = maker.webquiz_error.call_args.args[0]
            self.assertIn('quiz.tex: Package webquiz Error: Only one feedback per option is allowed!.', message)
            self.assertIn('Full log:', message)


if __name__ == '__main__':
    unittest.main()
