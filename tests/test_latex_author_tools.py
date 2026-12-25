"""Real conversion checks for author preview/export/settings workflows."""
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest
import zipfile

from latex_support import LatexTestCase, ROOT
sys.path.insert(0, str(ROOT/'webquiz'))
from webquiz_codec import decode_specifications


class LatexAuthorToolsTests(LatexTestCase):
    def cli(self, *arguments):
        rc = self.directory/'empty.rc'
        rc.write_text('')
        return self.run_command([sys.executable, '-B', str(ROOT/'webquiz/webquiz.py'),
                                 '--rcfile', str(rc), *map(str, arguments)])

    def test_bundle_and_summary_from_real_conversion_preserve_sources(self):
        source = self.write_document('author quiz',
            r'\begin{question}What is $1+1$?\answer[number]{2}\end{question}')
        source.with_suffix('.pdf').write_bytes(b'author PDF')
        result = self.cli('--bundle', source)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('(1 question)', result.stdout)
        self.assertIn('Upload: author quiz.html and author quiz/', result.stdout)
        self.assertIn('Preview locally:', result.stdout)
        self.assertNotIn('This is pdfTeX', result.stdout)
        self.assertEqual(source.with_suffix('.pdf').read_bytes(), b'author PDF')
        with zipfile.ZipFile(self.directory/'author quiz-upload.zip') as archive:
            names = set(archive.namelist())
            self.assertIn('author quiz.html', names)
            self.assertIn('author quiz/author quiz.css', names)
            self.assertTrue(any(name.startswith('author quiz/wq-') for name in names))
            self.assertFalse(any(name.endswith(('.tex', '.pdf', '.json', '.log', '.orig')) for name in names))
        self.assertIn('This is pdfTeX', (self.directory/'.webquiz-logs/author quiz.log').read_text())

    def test_scorm_package_from_real_conversion_does_not_publish_the_quiz(self):
        source = self.write_document('scorm quiz',
            r'''\begin{question}What is $1+1$?\answer[number]{2}
\begin{solutions}First.

Second, $1+1=2$.\end{solutions}\end{question}
\begin{question}Pick.\begin{choice}\correct Yes \feedback Right \incorrect No\end{choice}
\begin{solutions}Yes\end{solutions}\end{question}''', options='solutionafter=2')
        result = self.cli('--scorm', source)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('scorm quiz-scorm.zip', result.stdout)
        self.assertFalse(source.with_suffix('.html').exists())
        self.assertFalse((self.directory/'scorm quiz').exists())
        with zipfile.ZipFile(self.directory/'scorm quiz-scorm.zip') as archive:
            names = set(archive.namelist())
            page = archive.read('scorm quiz.html').decode()
            data = archive.read(next(name for name in names if '/wq-' in name)).decode()
        self.assertIn('imsmanifest.xml', names)
        self.assertFalse(any(name.endswith(('.tex', '.json', '.log')) for name in names))
        self.assertIn('<meta name="webquiz-scorm" content="1.2">', page)
        self.assertNotIn('Second', page)
        specs = decode_specifications(data, key=re.search('name="webquiz-data-key" content="([^"]+)', page)[1])
        self.assertEqual(specs['solutionAfter'], 2)
        self.assertRegex(specs['questions'][1]['solution'], r'(?s)^First\.\s*<p>Second, .*<math')
        self.assertEqual(specs['questions'][2]['solution'], 'Yes')

        result = self.cli('--scorm', '--marking-mode', 'grade', source)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('--scorm cannot be used with markingmode=grade', result.stdout + result.stderr)

    def test_misplaced_solutions_are_reported(self):
        solution = r'\begin{solutions}S\end{solutions}'
        for name, body, message in (
                ('outside', solution + r'\begin{question}Q\answer{1}\end{question}', 'must be contained in a question'),
                ('early', r'\begin{question}Q' + solution + r'\answer{1}\end{question}', 'must come after'),
                ('twice', r'\begin{question}Q\answer{1}' + solution*2 + r'\end{question}', 'Only one solutions')):
            with self.subTest(name=name):
                result = self.cli(self.write_document(name, body))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, ' '.join((result.stdout + result.stderr).split()))

    def test_settings_report_uses_actual_setup_and_never_publishes(self):
        source = self.write_document('effective',
            r'\begin{question}Question?\answer{yes}\end{question}',
            options='theme=blue', preamble=r'\WebQuizSetup{theme=fresh,answerwidth=27,feedback=false,showprogress=false}')
        old_page = source.with_suffix('.html')
        old_page.write_text('previous working page')
        result = self.cli('--settings', source)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('theme = "fresh"  [document]', result.stdout)
        self.assertIn('feedback = false  [document]', result.stdout)
        self.assertIn('show-progress = false  [document]', result.stdout)
        self.assertIn('answer-width = 27  [document]', result.stdout)
        self.assertEqual(old_page.read_text(), 'previous working page')
        self.assertFalse((self.directory/'effective').exists())
        self.assertFalse((self.directory/'.webquiz-private').exists())
        self.assertFalse(list(self.directory.glob('.webquiz-build-*')))

    def test_settings_handles_bare_filenames_and_explicit_paths(self):
        source = self.write_document('theme',
            r'\begin{question}Question?\answer{yes}\end{question}',
            preamble=r'\WebQuizSetup{layout=reading}')
        for arguments in (('--settings', './theme'), ('--settings', source),
                          (str(source), '--settings')):
            with self.subTest(arguments=arguments):
                result = self.cli(*arguments)
                self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
                report = next(line for line in result.stdout.splitlines() if line.startswith('Effective settings for '))
                self.assertEqual(Path(report.removeprefix('Effective settings for ')).resolve(), source.resolve())
                self.assertIn('layout = "reading"  [document]', result.stdout)
                self.assertFalse(source.with_suffix('.html').exists())
        # A recognised setting name keeps its query meaning even beside theme.tex.
        result = self.cli('--settings', 'theme')
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertEqual(result.stdout.strip(), 'default')

    def test_private_marking_keys_never_enter_real_bundle(self):
        source = self.write_document('private',
            r'\begin{question}Secret?\answer{classified-model-answer}\end{question}',
            options='markingmode=grade,markingapi=https://example.org/record')
        result = self.cli('--bundle', source)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Private API files:', result.stdout)
        self.assertTrue((self.directory/'.webquiz-private/private.json').is_file())
        with zipfile.ZipFile(self.directory/'private-upload.zip') as archive:
            for name in archive.namelist():
                self.assertNotIn('classified-model-answer', archive.read(name).decode('utf-8'))
                self.assertFalse(name.endswith(('.json', '.tex', '.pdf', '.log', '.orig')))

    def test_failing_tex_has_a_concise_error_and_persistent_log(self):
        source = self.write_document('broken',
            r'\begin{question}\UnknownAuthorTestCommand\answer{yes}\end{question}')
        result = self.cli(source)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Undefined control sequence', result.stdout)
        self.assertIn('TeX input line ', result.stdout)
        self.assertIn('Full log:', result.stdout)
        self.assertNotIn('line number:', result.stdout)
        self.assertNotIn('This is pdfTeX', result.stdout)
        self.assertTrue((self.directory/'.webquiz-logs/broken.log').is_file())
        self.assertFalse(source.with_suffix('.html').exists())

    def test_diagnostics_filename_builds_that_quiz_without_publishing(self):
        source = self.write_document('diagnostic quiz',
            r'\begin{question}Question from \input{shared.tex}?\answer{yes}\end{question}')
        (self.directory/'shared.tex').write_text('an included input')
        assets = self.directory/'diagnostic quiz'
        assets.mkdir()
        private = self.directory/'.webquiz-private'
        private.mkdir(mode=0o700)
        previous = {source.with_suffix('.html'): b'previous working quiz',
                    source.with_suffix('.pdf'): b'previous printable quiz',
                    assets/'wq-previous.js': b'previous answer data',
                    private/'diagnostic quiz.json': b'private configuration'}
        for path, content in previous.items():
            path.write_bytes(content)
        result = self.cli('--diagnostics', source.with_suffix(''))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('OK: diagnostic quiz.tex built successfully (no files published)', result.stdout)
        self.assertNotIn('For an end-to-end local build check', result.stdout)
        self.assertIn(str(ROOT/'latex/webquiz.cls'), result.stdout)
        for path, content in previous.items():
            self.assertEqual(path.read_bytes(), content)
        self.assertEqual(list(assets.iterdir()), [assets/'wq-previous.js'])
        self.assertFalse(list(self.directory.glob('.webquiz-build-*')))
        self.assertTrue((self.directory/'.webquiz-logs/diagnostic quiz.log').is_file())

    def test_diagnostics_filename_checks_the_selected_formatter(self):
        source = self.write_document('formatter',
            r'\begin{question}Question?\answer{yes}\end{question}')
        layout = self.directory/'test_layout.py'
        layout.write_text('def write_web_page(quiz): raise ValueError("diagnostic formatter failure")\n')
        result = self.cli('--diagnostics', '--webquiz-layout', layout, source)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('FAIL: formatter.tex did not build', result.stdout)
        self.assertIn('diagnostic formatter failure', result.stdout)
        self.assertFalse(source.with_suffix('.html').exists())

    def test_diagnostics_filename_keeps_relative_configuration_in_calling_directory(self):
        source_dir = self.directory/'quizzes'
        source_dir.mkdir()
        source = source_dir/'selected.tex'
        source.write_text(r'\documentclass{webquiz}\begin{document}\begin{question}OK?\answer{yes}\end{question}\end{document}')
        (self.directory/'selected.rc').write_text('theme = fresh\n')
        result = self.run_command([sys.executable, '-B', str(ROOT/'webquiz/webquiz.py'),
                                  '--rcfile', 'selected.rc', '--diagnostics', str(source)])
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertIn('OK: selected.tex built successfully', result.stdout)
        self.assertFalse(source.with_suffix('.html').exists())


if __name__ == '__main__':
    unittest.main()
