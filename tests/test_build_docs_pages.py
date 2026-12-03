"""Pages builds must contain matching assets and preserve the last good output."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import webquiz_pages as pages


class PagesTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / 'checkout'
        for folder in ('doc', 'latex', 'javascript', 'css'):
            (self.root / folder).mkdir(parents=True)
        (self.root / 'doc' / (pages.MANUAL + '.tex')).write_text('manual source')
        (self.root / 'latex/webquiz.ini').write_text('version = 6.0.0-r2\n')
        (self.root / 'javascript/webquiz.js').write_text('matching runtime')
        (self.root / 'javascript/webquiz.min.js').write_text('matching minified runtime')
        (self.root / 'javascript/webquiz.min.js.map').write_text('matching source map')
        (self.root / 'css/webquiz-default.css').write_text('matching theme')
        self.output = self.root / 'build/pages'
        self.defaults = patch.object(pages.docs, 'default_settings', return_value={})
        self.defaults.start()
        self.addCleanup(self.defaults.stop)

    def compile(self, command, **options):
        self.assertEqual(command[command.index('--webquiz-url') + 1], './_assets')
        self.assertEqual(options['timeout'], 600)
        settings = Path(command[command.index('--rcfile') + 1]).read_text()
        self.assertIn('marking-api = \n', settings)
        self.assertIn('marking-mode = store\n', settings)
        self.assertIn('submit-button = False\n', settings)
        site = Path(command[command.index('--web-directory') + 1])
        data = site / pages.MANUAL
        data.mkdir()
        (data / ('wq-' + 'a' * 64 + '.js')).write_text('WQ1.encrypted')
        (data / (pages.MANUAL + '.css')).write_text('quiz style')
        (site / (pages.MANUAL + '.html')).write_text(
            '<meta name="webquiz-data-version" content="' + 'a' * 64 + '">'
            '<script src="./_assets/javascript/webquiz.min.js"></script>'
            '<link rel="stylesheet" href="./_assets/css/webquiz-default.css">'
            '<math><mi>x</mi><mo>+</mo><mn>2</mn></math>')

    def test_build_contains_portable_assets_data_and_index_and_rebuilds_cleanly(self):
        with patch.object(pages.subprocess, 'run', side_effect=self.compile):
            pages.build_site(self.root)
            (self.output / 'stale.js').write_text('stale')
            pages.build_site(self.root)
        self.assertFalse((self.output / 'stale.js').exists())
        self.assertEqual((self.output / '_assets/javascript/webquiz.js').read_text(), 'matching runtime')
        self.assertTrue((self.output / 'index.html').exists())
        self.assertTrue((self.output / 'quizindex.js').exists())
        self.assertTrue((self.output / '.nojekyll').exists())
        self.assertFalse(list(self.output.rglob('*.tex')))

    def test_failed_conversion_preserves_previous_complete_site(self):
        with patch.object(pages.subprocess, 'run', side_effect=self.compile):
            pages.build_site(self.root)
        before = {str(p.relative_to(self.output)): p.read_bytes()
                  for p in self.output.rglob('*') if p.is_file()}
        with patch.object(pages.subprocess, 'run', side_effect=subprocess.CalledProcessError(
                1, ['webquiz'], output='TeX failed', stderr='diagnostic')):
            with self.assertRaisesRegex(RuntimeError, 'TeX failed'):
                pages.build_site(self.root)
        self.assertEqual(before, {str(p.relative_to(self.output)): p.read_bytes()
                                 for p in self.output.rglob('*') if p.is_file()})

    def test_bad_resources_sources_and_missing_quiz_data_block_publication(self):
        def bad(command, **options):
            self.compile(command, **options)
            site = Path(command[command.index('--web-directory') + 1])
            if self.fault == 'source':
                (site / 'private.json').write_text('answers')
            elif self.fault == 'missing data':
                next((site / pages.MANUAL).glob('wq-*.js')).unlink()
            elif self.fault == 'mathml':
                path = site / (pages.MANUAL + '.html')
                path.write_text(path.read_text() + '<math><mrow>x + 2</mrow></math>')
            else:
                path = site / (pages.MANUAL + '.html')
                path.write_text(path.read_text().replace('./_assets/javascript/webquiz.min.js', self.fault))
        for self.fault in ('source', 'missing data', 'mathml', 'http://localhost/runtime.js',
                           '/_assets/javascript/webquiz.js', '../runtime.js', 'missing.js'):
            with self.subTest(fault=self.fault), patch.object(pages.subprocess, 'run', side_effect=bad):
                with self.assertRaises(ValueError):
                    pages.build_site(self.root)
                self.assertFalse(self.output.exists())

    def test_existing_non_build_directory_is_never_replaced(self):
        for target in (self.root, self.root.parent, self.root / 'doc'):
            with self.subTest(target=target), self.assertRaises(ValueError):
                pages.build_site(self.root, target)
