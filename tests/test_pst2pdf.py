"""PSTricks preprocessing must reject failed and incomplete conversions."""
from contextlib import redirect_stdout
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
SPEC = importlib.util.spec_from_file_location('webquiz_cli', ROOT / 'webquiz/webquiz.py')
cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cli)


class Pst2pdfTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='webquiz-pst-unit-')
        self.addCleanup(self.temporary.cleanup)
        previous = Path.cwd()
        os.chdir(self.temporary.name)
        self.addCleanup(os.chdir, previous)
        self.options = SimpleNamespace(talk=Mock(), quiet=2, debugging=False)
        Path('quiz.tex').write_text('source')
        Path('quiz').mkdir()

    def test_unsafe_filename_does_not_run_tools_or_delete_previous_products(self):
        for name in ('quiz;draft', 'quiz(draft)', 'quiz*', 'quiz[1]', 'quiz!draft'):
            with self.subTest(name=name):
                generated = Path(name + '-pdf.tex')
                generated.write_text('previous product')
                with patch.object(cli.subprocess, 'run') as run, redirect_stdout(io.StringIO()), \
                        self.assertRaises(SystemExit):
                    cli.preprocess_with_pst2pdf(self.options, name)
                run.assert_not_called()
                self.assertEqual(generated.read_text(), 'previous product')

    def test_unsafe_source_directory_does_not_run_tools_or_touch_outputs(self):
        previous = Path.cwd()
        for name in ('source;draft', 'source(draft)', 'source with spaces'):
            directory = previous / name
            directory.mkdir()
            try:
                os.chdir(directory)
                Path('quiz-pdf.tex').write_text('previous product')
                with patch.object(cli.subprocess, 'run') as run, redirect_stdout(io.StringIO()) as output, \
                        self.assertRaises(SystemExit):
                    cli.preprocess_with_pst2pdf(self.options, 'quiz')
                run.assert_not_called()
                self.assertIn('pst2pdf', output.getvalue())
                self.assertEqual(Path('quiz-pdf.tex').read_text(), 'previous product')
            finally:
                os.chdir(previous)

    def test_nonzero_status_rejects_old_generated_tex_and_svg(self):
        Path('quiz-pdf.tex').write_text('stale')
        Path('quiz-pdf-fixed.tex').write_text('stale')
        Path('quiz/quiz-fig-1.svg').write_text('stale')
        result = subprocess.CompletedProcess([], 7, '', 'Ghostscript failed')
        with patch.object(cli.subprocess, 'run', return_value=result), redirect_stdout(io.StringIO()) as output:
            with self.assertRaises(SystemExit):
                cli.preprocess_with_pst2pdf(self.options, 'quiz')
        self.assertIn('exit status 7', output.getvalue())
        self.assertIn('Ghostscript failed', output.getvalue())
        self.assertFalse(Path('quiz-pdf.tex').exists())
        self.assertFalse(Path('quiz-pdf-fixed.tex').exists())
        self.assertFalse(Path('quiz/quiz-fig-1.svg').exists())

    def test_success_requires_all_referenced_svg_files(self):
        def incomplete(*args, **kwargs):
            Path('quiz-pdf.tex').write_text(r'\includegraphics[scale=1]{quiz-fig-1}')
            return subprocess.CompletedProcess([], 0, '', '')
        with patch.object(cli.subprocess, 'run', side_effect=incomplete), redirect_stdout(io.StringIO()) as output:
            with self.assertRaises(SystemExit) as error:
                cli.preprocess_with_pst2pdf(self.options, 'quiz')
        self.assertNotEqual(error.exception.code, 0)
        self.assertIn('incomplete pst2pdf output', output.getvalue())
        self.assertFalse(Path('quiz-pdf-fixed.tex').exists())

    def test_filename_is_literal_and_subprocess_does_not_use_a_shell(self):
        name = 'quiz.v1'
        Path(name).mkdir()
        def complete(command, **kwargs):
            self.assertEqual(command, ['pst2pdf', '--svg', '--imgdir', name, name + '.tex'])
            self.assertFalse(kwargs.get('shell', False))
            Path(name + '-pdf.tex').write_text(r'\includegraphics[scale=1]{quiz.v1-fig-1}'
                                               r'\includegraphics[scale=1]{quizXv1-fig-1}')
            Path(name, name + '-fig-1.svg').write_text('<svg/>')
            return subprocess.CompletedProcess(command, 0, '', '')
        with patch.object(cli.subprocess, 'run', side_effect=complete):
            cli.preprocess_with_pst2pdf(self.options, name)
        self.assertEqual(Path(name + '-pdf-fixed.tex').read_text(),
                         r'\includegraphics[scale=1]{quiz.v1/quiz.v1-fig-1.svg}'
                         r'\includegraphics[scale=1]{quizXv1-fig-1}')


if __name__ == '__main__':
    unittest.main()
