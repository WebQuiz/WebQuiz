"""Author workflows use standard libraries and never publish private inputs."""
from contextlib import chdir, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
import webquiz_author as author
import webquiz_util as util
from webquiz_xml import QuizHandler
SPEC = importlib.util.spec_from_file_location('author_settings', ROOT / 'webquiz/webquiz.py')
cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cli)


class AuthorToolsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='webquiz author ')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.page = self.root / 'quiz.html'
        self.page.write_text('<link rel="stylesheet" href="quiz/quiz.css"><img src="quiz/picture.svg">')
        assets = self.root / 'quiz'
        assets.mkdir()
        (assets / 'quiz.css').write_text('body { background: url("../background.png") }')
        (assets / 'picture.svg').write_text('<svg/>')
        (self.root / 'background.png').write_bytes(b'image')
        (assets / 'wq-current.js').write_text('encrypted quiz')
        # Nearby or stale files must not leak into a bundle or preview.
        for name in ('quiz.tex', 'quiz.pdf', 'quiz.json', 'quiz/old.js', 'quiz/wq-old.js',
                     'quiz/answers.json', 'quiz.csv'):
            (self.root / name).write_text('private or obsolete')
        private = self.root / '.webquiz-private'
        private.mkdir()
        (private / 'quiz.json').write_text('{"answer":"secret"}')
        self.build = SimpleNamespace(html_path=self.page, source_path=self.root/'quiz.tex',
            quiz_name='quiz', public_outputs={self.page: self.page.read_bytes(),
                assets/'quiz.css': (assets/'quiz.css').read_bytes(),
                assets/'picture.svg': (assets/'picture.svg').read_bytes(),
                assets/'wq-current.js': b'encrypted quiz',
                self.root/'quiz.html.orig': b'raw TeX4ht with answers'},
            quiz=SimpleNamespace(question_list=[1, 2], marking_api='', theme='default'),
            webquiz_url='https://example.org/assets', api_directory=private)

    def test_bundle_uses_exact_build_and_transitive_dependencies(self):
        files = author.public_files(self.build)
        self.assertEqual(set(files), {'quiz.html', 'quiz/quiz.css', 'quiz/picture.svg',
                                      'quiz/wq-current.js', 'background.png'})
        self.assertFalse(any('..' in name.split('/') for name in files))
        bundle = author.write_bundle(self.build, files)
        self.assertEqual(bundle.name, 'quiz-upload.zip')
        with zipfile.ZipFile(bundle) as archive:
            self.assertEqual(set(archive.namelist()), set(files))
            self.assertEqual(archive.read('quiz/wq-current.js'), b'encrypted quiz')
            self.assertEqual((archive.getinfo('quiz.html').external_attr >> 16) & 0o777, 0o644)
        # The stable bundle is replaced atomically only on success.
        previous = bundle.read_bytes()
        with patch.object(author.zipfile.ZipFile, 'writestr', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                author.write_bundle(self.build, files)
        self.assertEqual(bundle.read_bytes(), previous)
        self.assertEqual(list(self.root.glob('.webquiz-upload-*')), [])

    def test_css_is_collected_from_styles_without_misreading_question_text(self):
        self.build.public_outputs[self.page] = b'''<p>Explain url(quiz.json).</p>
            <script>const example='url(quiz.tex)';</script>
            <style>body {background: url(background.png)}</style>
            <div style="background: url(quiz/picture.svg)">Question</div>'''
        files = author.public_files(self.build)
        self.assertIn('background.png', files)
        self.assertNotIn('quiz.json', files)
        self.assertNotIn('quiz.tex', files)

    def test_referenced_sources_private_keys_traversal_and_symlinks_are_rejected(self):
        for url in ('quiz.tex', 'quiz.json', 'quiz/answers.json', '.webquiz-private/quiz.json',
                    '../secret.js', '/server/asset.js'):
            with self.subTest(url=url):
                self.build.public_outputs[self.page] = ('<script src="' + url + '"></script>').encode()
                with self.assertRaises((ValueError, FileNotFoundError)):
                    author.public_files(self.build)
        target = self.root.parent / (self.root.name + '-outside.js')
        target.write_text('private')
        self.addCleanup(target.unlink)
        try:
            (self.root/'link.js').symlink_to(target)
        except OSError:
            self.skipTest('symlinks unavailable')
        self.build.public_outputs[self.page] = b'<script src="link.js"></script>'
        with self.assertRaises(ValueError):
            author.public_files(self.build)

    def test_network_and_data_urls_remain_external_and_optional_index_is_included(self):
        self.build.public_outputs[self.page] = b'''<img src="https://example.org/a.png">
            <img src="data:image/png;base64,a"><script src="//cdn.example.org/app.js"></script>
            <script>index.src = 'quizindex.js'</script>'''
        self.assertNotIn('quizindex.js', author.public_files(self.build))
        (self.root/'quizindex.js').write_text('optional menu')
        self.assertIn('quizindex.js', author.public_files(self.build))

    def test_preview_serves_only_snapshot_get_and_head(self):
        files = author.public_files(self.build)
        with author.PreviewServer(files, self.page.name) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with urllib.request.urlopen(server.url, timeout=3) as result:
                    self.assertEqual(result.read(), files['quiz.html'])
                    self.assertEqual(result.headers['Cache-Control'], 'no-store')
                request = urllib.request.Request(server.url, method='HEAD')
                with urllib.request.urlopen(request, timeout=3) as result:
                    self.assertEqual(result.read(), b'')
                    self.assertEqual(int(result.headers['Content-Length']), len(files['quiz.html']))
                base = server.url.rsplit('/', 1)[0]
                for path in ('/quiz.tex', '/quiz.json', '/quiz.csv', '/quiz/',
                             '/.webquiz-private/quiz.json', '/%2e%2e/quiz.tex', '/quiz/old.js'):
                    with self.subTest(path=path), self.assertRaises(urllib.error.HTTPError) as failed:
                        urllib.request.urlopen(base+path, timeout=3)
                    self.assertEqual(failed.exception.code, 404)
                    failed.exception.close()
                request = urllib.request.Request(server.url, headers={'Host': 'evil.example'})
                with self.assertRaises(urllib.error.HTTPError) as failed:
                    urllib.request.urlopen(request, timeout=3)
                self.assertEqual(failed.exception.code, 403)
                failed.exception.close()
            finally:
                server.shutdown()
                thread.join(timeout=3)

    def test_preview_serves_loopback_without_hostname_resolution(self):
        files = author.public_files(self.build)
        # A numeric loopback snapshot does not need the network resolver, even
        # during HTTPServer initialization. This assertion fails on the inherited
        # HTTPServer.server_bind path before a request can be served.
        with patch('socket.getfqdn', side_effect=AssertionError('Unexpected hostname lookup')):
            with author.PreviewServer(files, self.page.name) as server:
                self.assertEqual(server.server_address[0], '127.0.0.1')
                self.assertEqual(server.server_name, '127.0.0.1')
                self.assertEqual(server.server_port, server.server_address[1])
                self.assertGreater(server.server_port, 0)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    # Keep the loopback request independent of machine proxy
                    # discovery as well as external network access.
                    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    with opener.open(server.url, timeout=3) as result:
                        self.assertEqual(result.read(), files['quiz.html'])
                        self.assertEqual(result.headers['Cache-Control'], 'no-store')
                finally:
                    server.shutdown()
                    thread.join(timeout=3)
                self.assertFalse(thread.is_alive())

    def test_checkout_preview_uses_matching_assets_without_changing_published_html(self):
        self.build.public_outputs[self.page] = b'<link rel="stylesheet" href="https://example.org/assets/css/webquiz-default.css"><script src="https://example.org/assets/javascript/webquiz.min.js"></script>'
        original = self.page.read_bytes()
        files = author.public_files(self.build, preview_assets=True)
        self.assertIn('__webquiz_assets__/javascript/webquiz.min.js', files)
        self.assertIn('__webquiz_assets__/css/webquiz-default.css', files)
        self.assertIn(b'__webquiz_assets__/javascript/webquiz.min.js', files['quiz.html'])
        self.assertEqual(self.page.read_bytes(), original)
        self.assertNotIn('__webquiz_assets__/javascript/webquiz.min.js', author.public_files(self.build))

    def test_effective_settings_preserve_explicit_default_values_and_precedence(self):
        rc = self.root/'selected.rc'
        rc.write_text('feedback = true\nlayout = reading\n')
        settings = cli.WebQuizSettings(rcfile=str(rc))
        settings.cli_overrides = {'marking_mode': 'store', 'api_directory': 'CLI keys'}
        quiz = QuizHandler(settings)
        quiz.set_default_attribute('feedback', 'false')
        quiz.set_default_attribute('layout', 'wide')
        quiz.set_default_attribute('marking_mode', 'grade')
        quiz.set_default_attribute('api_directory', 'document keys')
        self.build.settings, self.build.quiz = settings, quiz
        with redirect_stdout(io.StringIO()) as output:
            author.print_effective_settings(self.build)
        text = output.getvalue()
        self.assertIn('feedback = false  [document]', text)
        self.assertIn('layout = "wide"  [document]', text)
        self.assertIn('marking-mode = "store"  [command line]', text)
        self.assertIn('api-directory = "CLI keys"  [command line]', text)
        self.assertIn('rc-file: '+str(rc), settings.origins['feedback'])
        self.assertIn('theme = "default"  [default]', text)
        self.assertEqual(rc.read_text(), 'feedback = true\nlayout = reading\n')

    def test_build_log_and_friendly_tex_error_survive_without_tracebacks(self):
        source = self.root/'quiz.tex'
        log = '! Undefined control sequence.\nl.17 \\missing\n'
        saved = author.save_build_log(source, 'compiler é output', log)
        self.assertIn('compiler é output', saved.read_text())
        if os.name != 'nt':
            self.assertEqual(saved.stat().st_mode & 0o077, 0)
            self.assertEqual(saved.parent.stat().st_mode & 0o077, 0)
        message = author.tex_error(source, log, saved)
        self.assertIn('TeX input line 17', message)
        self.assertIn('Check the command spelling', message)
        self.assertIn(str(saved), message)
        with redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit):
            util.webquiz_error(False, message, OSError('detail'))
        self.assertNotIn('line number:', output.getvalue())

    def test_tex_error_keeps_wrapped_message_text(self):
        log = '! Package webquiz Error: Each question must contain a choice environ\nment or an answer.\n\nSee the webquiz package documentation.\nl.24 \\end{question}\n'
        message = author.tex_error(self.root/'quiz.tex', log, self.root/'log')
        self.assertIn('choice environ ment or an answer.', message)
        self.assertIn('TeX input line 24', message)
        self.assertNotIn('See the webquiz', message)

    def test_diagnostics_detect_mixed_checkout_and_installed_files(self):
        old = self.root/'webquiz.cls'
        old.write_text('older installed class')
        def run(command, **kwargs):
            return subprocess.CompletedProcess(command, 0,
                str(old) if command == ['kpsewhich', 'webquiz.cls'] else '', '')
        with patch.object(util.subprocess, 'run', side_effect=run), redirect_stdout(io.StringIO()) as output:
            util.webquiz_diagnostics(SimpleNamespace(version='test'))
        self.assertIn('FAIL: webquiz.cls', output.getvalue())
        self.assertIn('differs from the running checkout', output.getvalue())
        self.assertIn('TEXINPUTS', output.getvalue())

    def test_author_helpers_import_only_standard_library_modules(self):
        import ast
        modules = ['webquiz_author', 'webquiz_offline', 'webquiz_resources', 'webquiz_config']
        tree = ast.parse('\n'.join((ROOT/'webquiz'/(name+'.py')).read_text() for name in modules))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [item.name.split('.')[0] for item in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module.split('.')[0]]
            else:
                continue
            for name in names:
                self.assertIn(name, sys.stdlib_module_names | set(modules))

    def test_unknown_setting_suggests_spelling_and_help(self):
        settings = cli.WebQuizSettings(load_personal=False)
        with redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit):
            settings.list_settings('anser-width')
        self.assertIn("did you mean 'answer-width'?", output.getvalue())
        self.assertIn('--settings help', output.getvalue())

    def test_diagnostics_help_uses_filename_instead_of_a_second_option(self):
        result = subprocess.run([sys.executable, '-B', str(ROOT/'webquiz/webquiz.py'), '--help'],
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0)
        self.assertNotIn('--diagnostics-build', result.stdout)
        self.assertNotIn('--check-build', result.stdout)
        result = subprocess.run([sys.executable, '-B', str(ROOT/'webquiz/webquiz.py'),
                                 '--diagnostics', str(self.root/'absent.tex')],
                                text=True, capture_output=True, timeout=20)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('FAIL: cannot read file '+str(self.root/'absent.tex'), result.stdout)

    def test_progress_has_no_cli_override(self):
        command = [sys.executable, '-B', str(ROOT/'webquiz/webquiz.py')]
        help_result = subprocess.run([*command, '--help'], text=True, capture_output=True, timeout=10)
        self.assertNotIn('--show-progress', help_result.stdout)
        rejected = subprocess.run([*command, '--show-progress', 'false', 'quiz.tex'],
                                  text=True, capture_output=True, timeout=10)
        self.assertEqual(rejected.returncode, 2)
        self.assertIn('unrecognized arguments: --show-progress', rejected.stderr)

    def test_presentation_overrides_are_rejected_and_deployment_flags_remain(self):
        command = [sys.executable, '-B', str(ROOT/'webquiz/webquiz.py')]
        help_result = subprocess.run([*command, '--help'], text=True, capture_output=True, timeout=10)
        for flag, value in (('--answer-width', '24'), ('--check-on', 'button'),
                            ('--menu-style', 'auto'), ('--layout', 'reading')):
            with self.subTest(flag=flag):
                self.assertNotIn(flag, help_result.stdout)
                result = subprocess.run([*command, flag, value, 'quiz.tex'],
                    text=True, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 2)
                self.assertIn('unrecognized arguments: '+flag, result.stderr)
        for flag in ('--web-directory', '--api-directory', '--marking-api', '--marking-mode'):
            self.assertIn(flag, help_result.stdout)

    def test_required_file_errors_and_conflicts_name_only_the_relevant_options(self):
        command = [sys.executable, '-B', str(ROOT/'webquiz/webquiz.py')]
        result = subprocess.run([*command, '--bundle'], text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        message = result.stderr.splitlines()[-1]
        self.assertTrue(message.endswith('--bundle requires a quiz file'), message)
        self.assertNotIn('--settings', message)
        for arguments, message in (
                (['--settings', 'quiz.tex', '--bundle'], '--settings cannot be combined with --bundle'),
                (['--settings', 'quiz.tex', '--preview'], '--settings cannot be combined with --preview'),
                (['--scorm'], '--scorm requires a quiz file'),
                (['--scorm', '--bundle', 'quiz.tex'], '--scorm cannot be combined with --bundle'),
                (['--scorm', '--marking-api', 'https://example.com', 'quiz.tex'], '--scorm cannot be combined with --marking-api'),
                (['--settings', 'quiz.tex', '--scorm'], '--settings cannot be combined with --scorm'),
                (['--bundle', '--diagnostics', 'quiz.tex'], '--bundle cannot be combined with --diagnostics')):
            with self.subTest(arguments=arguments):
                result = subprocess.run([*command, *arguments], text=True, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 2)
                self.assertTrue(result.stderr.splitlines()[-1].endswith(message), result.stderr)

    def test_show_settings_alias_and_its_abbreviation_are_removed(self):
        command = [sys.executable, '-B', str(ROOT/'webquiz/webquiz.py')]
        help_result = subprocess.run([*command, '--help'], text=True, capture_output=True, timeout=10)
        self.assertNotIn('--show-settings', help_result.stdout)
        for flag in ('--show-settings', '--show'):
            with self.subTest(flag=flag):
                result = subprocess.run([*command, flag, 'quiz.tex'],
                    text=True, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 2)
                self.assertIn('unrecognized arguments: '+flag, result.stderr)

    def test_option_errors_are_actionable(self):
        for arguments in (['--preview'], ['--bundle'],
                          ['--diagnostics', 'one.tex', 'two.tex'], ['--settings', 'q.tex', '--bundle']):
            with self.subTest(arguments=arguments):
                result = subprocess.run([sys.executable, '-B', str(ROOT/'webquiz/webquiz.py'), *arguments],
                    text=True, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 2)
                self.assertIn('error:', result.stderr)


if __name__ == '__main__':
    unittest.main()
