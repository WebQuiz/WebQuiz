"""The PSTricks preprocessor follows evaluated preamble settings, not source text."""
from contextlib import redirect_stdout
import importlib.util
import io
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
SPEC = importlib.util.spec_from_file_location('webquiz_preamble_cli', ROOT / 'webquiz/webquiz.py')
cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cli)


class PreambleSettingsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='webquiz-preamble-test-')
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.options = SimpleNamespace(engine='latex', debugging=False,
                                       shell_escape=False, make4ht_options='')

    def source(self, options='', preamble='', name='quiz'):
        source = self.directory / (name + '.tex')
        source.write_text(r'\documentclass[' + options + r']{webquiz}' + '\n'
            + r'\title{Probe}' + '\n' + preamble + '\n'
            + r'\begin{document}\errmessage{QUIZ BODY MUST NOT RUN}\end{document}', encoding='utf-8')
        return source

    @unittest.skipUnless(shutil.which('make4ht') and shutil.which('latex'), 'TeX4ht required')
    def test_evaluated_preamble_respects_false_macros_includes_and_html_context(self):
        source = self.source('pst2pdf', r'\input{course-settings}')
        (self.directory / 'course-settings.tex').write_text(r'''% \WebQuizSetup{pst2pdf}
\def\DisableGraphics{\WebQuizSetup{pst2pdf=false}}
\DisableGraphics''')
        self.assertFalse(cli.preamble_uses_pst2pdf(self.options, source))
        source = self.source('', r'\ifdefined\HCode\WebQuizSetup{pst2pdf=true}\fi', name='html-context')
        self.assertTrue(cli.preamble_uses_pst2pdf(self.options, source))
        source = self.source('', name='ordinary')
        self.assertFalse(cli.preamble_uses_pst2pdf(self.options, source))

    @unittest.skipUnless(shutil.which('make4ht') and shutil.which('latex'), 'TeX4ht required')
    def test_probe_keeps_existing_pdf_sidecars_and_working_quiz_on_success_and_failure(self):
        source = self.source(preamble=r'\WebQuizSetup{pst2pdf}', name='café quiz')
        saved = {}
        for suffix in ('.pdf', '.aux', '.log', '.html', '.dvi', '.xml'):
            path = source.with_suffix(suffix)
            saved[path] = ('Existing ' + suffix).encode()
            path.write_bytes(saved[path])
        self.assertTrue(cli.preamble_uses_pst2pdf(self.options, source))
        for path, contents in saved.items(): self.assertEqual(path.read_bytes(), contents)
        source.write_text(source.read_text().replace('pst2pdf}', 'pst2pdf=maybe}'))
        with redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit):
            cli.preamble_uses_pst2pdf(self.options, source)
        self.assertIn('pst2pdf must be true or false', output.getvalue())
        for path, contents in saved.items(): self.assertEqual(path.read_bytes(), contents)

    @unittest.skipUnless(shutil.which('make4ht') and shutil.which('latex'), 'TeX4ht required')
    def test_private_probe_scratch_takes_priority_over_existing_css_scratch(self):
        source = self.source(name='cached', preamble=r'\input{webquiz-preamble}')
        (self.directory / 'webquiz-preamble.tex').write_text(r'\WebQuizSetup{pst2pdf}')
        scratch = source.with_suffix('.tmp')
        original = b'/* css.sty from a previous TeX4ht conversion */\n'
        scratch.write_bytes(original)
        self.assertTrue(cli.preamble_uses_pst2pdf(self.options, source))
        self.assertEqual(scratch.read_bytes(), original)

    @unittest.skipUnless(all(shutil.which(tool) for tool in ('make4ht', 'pst2pdf', 'latex')),
                         'TeX4ht and PSTricks converter required')
    def test_cli_runs_pst2pdf_for_an_included_setup_and_retains_authors_build(self):
        source = self.source(preamble=r'\input{course-settings}\usepackage{pstricks}', name='pst-setup')
        source.write_text(source.read_text().replace(r'\errmessage{QUIZ BODY MUST NOT RUN}',
            r'\begin{question}A circle: \begin{pspicture}(0,0)(2,2)'
            r'\pscircle(1,1){.5}\end{pspicture}\answer{circle}\end{question}'))
        (self.directory / 'course-settings.tex').write_text(r'\WebQuizSetup{pst2pdf}')
        rc = self.directory / 'webquizrc'
        rc.write_text('language = english\nwebquiz-url = /WebQuiz\n')
        builder = self.directory / 'author build.mk4'
        builder.write_text('settings.latex_par = (settings.latex_par or "") .. " -recorder"\n')
        env = dict(os.environ, TEXINPUTS=str(ROOT / 'latex') + os.pathsep
                   + os.environ.get('TEXINPUTS', '') + os.pathsep)
        result = subprocess.run([sys.executable, str(ROOT / 'webquiz/webquiz.py'), '-qq', '--latex',
            '--debugging', '--rcfile', str(rc), '--make4ht', '--build-file ' + shlex.quote(str(builder)),
            source.name], cwd=self.directory, env=env, text=True, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        xml = next(self.directory.glob('.webquiz-build-*/pst-setup.xml'))
        self.assertEqual(ElementTree.parse(xml).getroot().attrib['pst2pdf'], 'true')
        # Recorder output proves the author's builder still ran during conversion.
        self.assertTrue(list(self.directory.glob('.webquiz-build-*/*.fls')))
        self.assertTrue(list((self.directory / 'pst-setup').glob('*.svg')))
        self.assertTrue((self.directory / 'pst-setup.html').is_file())
    def test_engine_and_shell_selection_do_not_run_an_authors_full_build_file(self):
        source = self.source()
        self.options.engine = 'xelatex'
        self.options.shell_escape = True
        self.options.make4ht_options = '--build-file "author build.mk4" --lua'
        process = Mock(returncode=0)
        def start(command, **kwargs):
            self.assertIn('--xetex', command)
            self.assertIn('--lua', command)
            self.assertIn('--shell-escape', command)
            self.assertNotIn('author build.mk4', command)
            cwd = Path(kwargs['cwd'])
            self.assertNotEqual(cwd, self.directory)
            self.assertTrue(kwargs['env']['TEXINPUTS'].startswith(
                str(cwd) + os.pathsep + str(self.directory.resolve()) + os.pathsep))
            (cwd / 'webquiz-pst2pdf.txt').write_text('true\n')
            process.communicate.return_value = ('', None)
            return process
        with patch.object(cli.subprocess, 'Popen', side_effect=start):
            self.assertTrue(cli.preamble_uses_pst2pdf(self.options, source))

    def test_failed_process_and_missing_marker_cannot_select_a_preprocessor(self):
        source = self.source()
        for status, marker in ((1, 'true'), (0, None), (0, 'wrong')):
            process = Mock(returncode=status)
            def start(command, **kwargs):
                if marker is not None: (Path(kwargs['cwd']) / 'webquiz-pst2pdf.txt').write_text(marker)
                process.communicate.return_value = ('probe diagnostic', None)
                return process
            with self.subTest(status=status, marker=marker), patch.object(cli.subprocess, 'Popen', side_effect=start):
                with redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit):
                    cli.preamble_uses_pst2pdf(self.options, source)
                self.assertIn('cannot read quiz settings', output.getvalue())

    @unittest.skipIf(os.name == 'nt', 'POSIX process-group assertion')
    def test_timeout_stops_the_probe_process_group_and_reports_the_preamble(self):
        source = self.source()
        process = Mock(pid=13579)
        process.communicate.side_effect = [subprocess.TimeoutExpired('make4ht', 0.1), ('', None)]
        with patch.object(cli.subprocess, 'Popen', return_value=process), patch.object(cli.os, 'killpg') as kill:
            with redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit):
                cli.preamble_uses_pst2pdf(self.options, source, timeout=0.1)
        kill.assert_called_once_with(process.pid, cli.signal.SIGKILL)
        process.kill.assert_called_once()
        self.assertIn('LaTeX preamble did not finish within 0.1 seconds', output.getvalue())


if __name__ == '__main__':
    unittest.main()
