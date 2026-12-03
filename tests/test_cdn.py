"""CDN verification regressions; no network, browser or uploads in unit tests."""
from contextlib import redirect_stdout, redirect_stderr
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from tools import webquiz_cdn as cdn


class CdnTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / 'javascript').mkdir()
        (self.root / 'css').mkdir()
        (self.root / 'latex').mkdir()
        (self.root / 'latex/webquiz.ini').write_text('version = 6.0.0\n')
        for filename, data in [('javascript/webquiz.js', b'runtime'),
                               ('javascript/webquiz.min.js', b'minified'),
                               ('javascript/webquiz.min.js.map', b'source map'),
                               ('css/webquiz-default.css', b'default'), ('css/webquiz-blue.css', b'blue')]:
            (self.root / filename).write_bytes(data)

    def test_default_url_uses_the_exact_version_and_preview_override_is_explicit(self):
        self.assertEqual(cdn.base_url(self.root), 'https://cdn.jsdelivr.net/gh/WebQuiz/WebQuiz@6.0.0')
        url = 'https://cdn.jsdelivr.net/gh/WebQuiz/WebQuiz@abcdef0123/'
        self.assertEqual(cdn.base_url(self.root, url), url.rstrip('/'))
        for value in ('', '/WebQuiz', 'file:///tmp/quiz', 'https://host/assets?ref=1',
                      'https://host/assets#tag', 'https://user:secret@host/assets'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                cdn.base_url(self.root, value)

    def test_exact_assets_include_every_theme_and_http_success_alone_is_insufficient(self):
        requested = []
        def fetch(request, **options):
            requested.append(request.full_url)
            self.assertEqual(options['timeout'], 30)
            return io.BytesIO((self.root / request.full_url.removeprefix('https://assets.invalid/')).read_bytes())
        with patch.object(cdn, 'urlopen', side_effect=fetch):
            self.assertEqual(cdn.verify_assets(self.root, 'https://assets.invalid'),
                             '5 assets match the checkout byte for byte')
        self.assertEqual(set(requested), {'https://assets.invalid/javascript/webquiz.js',
                         'https://assets.invalid/javascript/webquiz.min.js',
                         'https://assets.invalid/javascript/webquiz.min.js.map',
                         'https://assets.invalid/css/webquiz-blue.css',
                         'https://assets.invalid/css/webquiz-default.css'})
        with patch.object(cdn, 'urlopen', return_value=io.BytesIO(b'<html>Error</html>')):
            with self.assertRaisesRegex(ValueError, 'javascript/webquiz.js: published content differs'):
                cdn.verify_assets(self.root, 'https://assets.invalid')

    def test_network_errors_missing_files_and_large_responses_fail(self):
        with patch.object(cdn, 'urlopen', side_effect=HTTPError('https://host', 404, 'Missing', {}, None)):
            with self.assertRaisesRegex(ValueError, 'unable to fetch published asset'):
                cdn.verify_assets(self.root, 'https://host')
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = b'x' * (cdn.MAX_ASSET_SIZE + 1)
        with patch.object(cdn, 'urlopen', return_value=response):
            with self.assertRaisesRegex(ValueError, 'size limit'):
                cdn.verify_assets(self.root, 'https://host')
        (self.root / 'javascript/webquiz.js').unlink()
        with self.assertRaisesRegex(ValueError, 'missing'):
            cdn.asset_paths(self.root)

    def test_asset_mismatch_never_starts_a_browser(self):
        with patch.object(cdn, 'asset_results', side_effect=ValueError('old runtime')), \
             patch.object(cdn, 'browser_probe') as browser, redirect_stdout(io.StringIO()), \
             redirect_stderr(io.StringIO()):
            self.assertEqual(cdn.main(['--root', str(self.root)]), 1)
        browser.assert_not_called()

    def test_browser_failure_is_not_reported_as_success(self):
        with patch.object(cdn, 'asset_results', return_value=[dict(name='CDN assets',passed=True,summary='match',detail='match')]), \
             patch.object(cdn, 'browser_probe', side_effect=RuntimeError('grading failed')), \
             redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()):
            self.assertEqual(cdn.main(['--root', str(self.root)]), 1)
        self.assertIn('✗ CDN browser: failed', output.getvalue())
        self.assertIn('grading failed', (self.root / 'tests/.check-test-logs/published-web-assets.log').read_text())

    def test_probe_compilation_uses_factory_defaults_and_has_no_results_endpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            defaults = {'marking-api': 'http://private.invalid/submit', 'time-limit': 10,
                        'submit-button': True, 'one-page': True}
            def compile(command, **options):
                self.assertIn('--webquiz-url', command)
                self.assertEqual(command[command.index('--webquiz-url') + 1], 'https://assets.invalid')
                self.assertEqual(options['cwd'], Path(directory))
                (Path(directory) / 'probe.html').write_text('<html>generated</html>')
                return subprocess.CompletedProcess(command, 0, '', '')
            with patch.object(cdn.docs, 'default_settings', return_value=defaults), \
                 patch.object(cdn.subprocess, 'run', side_effect=compile):
                cdn.build_probe(self.root, directory, 'https://assets.invalid')
            settings = (Path(directory) / 'probe.webquizrc').read_text()
            self.assertIn('marking-api = \n', settings)
            self.assertIn('submit-button = False\n', settings)
            self.assertNotIn('private.invalid', settings)
            self.assertIn('shuffle-questions = False\n', settings)
            self.assertIn('shuffle-parts = False\n', settings)
            self.assertNotIn('random-order', settings)
            self.assertTrue((Path(directory) / 'quizindex.js').is_file())


    def test_all_asset_results_include_matches_and_missing_or_changed_assets(self):
        def fetch(request,**options):
            name=request.full_url.removeprefix('https://assets.invalid/')
            if name.endswith('webquiz.js'):return io.BytesIO(b'old runtime')
            if name.endswith('webquiz-blue.css'):raise OSError('404 Missing')
            return io.BytesIO((self.root/name).read_bytes())
        with patch.object(cdn,'urlopen',side_effect=fetch):
            rows=cdn.asset_results(self.root,'https://assets.invalid')
        self.assertEqual([(row['name'],row['passed'],row['summary']) for row in rows],[
            ('CDN javascript/webquiz.js',False,'differs from checkout'),
            ('CDN javascript/webquiz.min.js',True,'matches checkout'),
            ('CDN javascript/webquiz.min.js.map',True,'matches checkout'),
            ('CDN css/webquiz-blue.css',False,'could not fetch'),
            ('CDN css/webquiz-default.css',True,'matches checkout')])
        self.assertIn('SHA256',rows[0]['detail'])

    def test_main_reports_browser_not_run_and_saves_structured_diagnostics(self):
        rows=[dict(name='CDN javascript/webquiz.js',passed=False,summary='differs from checkout',detail='full mismatch details')]
        report=self.root/'report.json'
        with patch.object(cdn,'asset_results',return_value=rows), patch.object(cdn,'browser_probe') as browser, \
             redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cdn.main(['--root',str(self.root),'--report',str(report)]),1)
        self.assertEqual(len(output.getvalue().splitlines()),2)
        self.assertNotIn('full mismatch details',output.getvalue())
        self.assertIn('CDN browser: not run',output.getvalue())
        saved=__import__('json').loads(report.read_text())['results']
        self.assertEqual(saved[0]['detail'],'full mismatch details')
        self.assertFalse(saved[-1]['passed'])
        browser.assert_not_called()


if __name__ == '__main__':
    unittest.main()
