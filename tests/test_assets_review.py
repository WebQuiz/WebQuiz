"""Local asset URLs retain their content version when quizzes are republished."""
from contextlib import chdir
import hashlib
from pathlib import Path
import re
import sys
import tempfile
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
import webquiz_layout
import webquiz_makequiz
import webquiz_util
from test_review import settings


class AssetUrlTests(unittest.TestCase):
    def test_example_pngs_do_not_include_obsolete_canvas_metadata(self):
        # Legacy GitHub #2: caNv stores irrelevant canvas dimensions/offsets.
        # Check actual PNG chunks, so compressed pixel bytes cannot look like
        # metadata and the reviewed references are covered before a rebuild.
        images = sorted((ROOT / 'doc/examples').glob('*.png'))
        self.assertTrue(images)
        for path in images:
            with self.subTest(image=path.name):
                data = path.read_bytes()
                self.assertEqual(data[:8], b'\x89PNG\r\n\x1a\n')
                position = 8
                while position < len(data):
                    self.assertLessEqual(position + 12, len(data))
                    size = int.from_bytes(data[position:position + 4], 'big')
                    self.assertNotEqual(data[position + 4:position + 8], b'caNv')
                    position += size + 12
                    self.assertLessEqual(position, len(data))

    def maker(self):
        maker = webquiz_makequiz.MakeWebQuiz.__new__(webquiz_makequiz.MakeWebQuiz)
        maker.quiz_name = 'quiz'
        maker.pending_outputs = {}
        maker.immutable_outputs = set()
        return maker

    def test_quote_styles_url_suffixes_and_encoded_filenames_are_staged(self):
        with tempfile.TemporaryDirectory() as temporary, chdir(temporary):
            Path('build').mkdir()
            Path('build/diagram figure.svg').write_bytes(b'<svg>version one</svg>')
            digest = hashlib.sha256(b'<svg>version one</svg>').hexdigest()
            target = 'quiz/image-' + digest + '.svg'
            maker = self.maker()
            references = (
                '<object data="diagram%20figure.svg#part"></object>',
                "<img src='diagram%20figure.svg?version=1&amp;size=2#part'>",
                "<img SRC = 'diagram figure.svg'>",
                '<img src="diagram%20figure.svg?version=1">',
            )
            expected = (
                f'<object data="{target}#part"></object>',
                f"<img src='{target}?version=1&amp;size=2#part'>",
                f"<img SRC='{target}'>",
                f'<img src="{target}?version=1">',
            )
            for source, result in zip(references, expected):
                with self.subTest(source=source):
                    self.assertEqual(maker.stage_image_references(source, Path('build')), result)
            self.assertEqual(maker.pending_outputs, {Path(target): b'<svg>version one</svg>'})
            self.assertEqual(maker.immutable_outputs, {Path(target)})
            self.assertEqual(Path('build/diagram figure.svg').read_bytes(), b'<svg>version one</svg>')

    def test_remote_absolute_and_nonimage_urls_are_not_staged(self):
        maker = self.maker()
        for url in ('https://example.org/figure.svg?x=1#part', '//example.org/figure.svg',
                    '/images/figure.svg#part', 'data:image/svg+xml,svg', '#part',
                    'script.js?image=.png', 'images/figure.svgz'):
            with self.subTest(url=url):
                source = f'<object data="{url}"></object>'
                self.assertEqual(maker.stage_image_references(source, Path('.')), source)
        self.assertEqual(maker.pending_outputs, {})

    def test_public_and_cached_xml_pages_keep_query_fragment_and_own_image_versions(self):
        with tempfile.TemporaryDirectory() as temporary, chdir(temporary):
            source = Path('author source')
            source.mkdir()
            public = Path('public web').resolve()
            with chdir(source):
                configuration = settings()
                configuration.settings['web_directory']['value'] = str(public)
                metadata = webquiz_util.MetaData(ROOT / 'latex/webquiz.ini')
                options = SimpleNamespace(write_web_page=webquiz_layout.write_web_page,
                    talk=lambda message: None, debugging=False)
                xml = '''<webquiz><title>Assets</title><question><text><![CDATA[
                    <object data='diagram%20figure.svg?version=1&amp;size=2#part'></object>
                    ]]></text><answer comparison="string" prompt="true"><text>yes</text>
                    </answer></question></webquiz>'''
                Path('quiz.xml').write_text(xml)
                pages = []
                for version in ('one', 'two'):
                    Path('diagram figure.svg').write_text('<svg>version ' + version + '</svg>')
                    webquiz_makequiz.MakeWebQuiz('quiz', 'quiz.xml', options, configuration, metadata)
                    html = (public / 'quiz.html').read_text()
                    match = re.search(r"data='([^']*image-[a-f0-9]+\.svg)(\?[^']+)'", html)
                    self.assertIsNotNone(match, html)
                    self.assertEqual(match[2], '?version=1&amp;size=2#part')
                    pages.append(match[1])
                self.assertNotEqual(pages[0], pages[1])
                self.assertEqual((public / pages[0]).read_text(), '<svg>version one</svg>')
                self.assertEqual((public / pages[1]).read_text(), '<svg>version two</svg>')
                self.assertEqual(Path('quiz.xml').read_text(), xml)
                self.assertFalse(Path('quiz.html').exists())


if __name__ == '__main__':
    unittest.main()
