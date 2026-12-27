"""Regression cases for CLI precedence and generated quiz files."""
from contextlib import chdir, redirect_stdout
from html import unescape
import io
import runpy
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
import webquiz_makequiz
import webquiz_record
import webquiz_util
from test_review import settings

XML = '''<webquiz><title>Review</title><question><text>One plus one?</text>
<answer comparison="integer" prompt="true"><text>2</text></answer></question></webquiz>'''


class GenerationReviewTests(unittest.TestCase):
    def test_registered_themes_work_in_rc_files_and_document_stylesheets(self):
        from webquiz_config import THEMES
        self.assertNotIn('earthy', THEMES)
        for theme in ('mulberry', 'apricot', 'charcoal'):
            self.assertIn(theme, THEMES)
            for origin in ('rc', 'document'):
                with self.subTest(theme=theme, origin=origin):
                    self.check_theme_generation(theme, origin, theme)

    def test_retired_earthy_theme_migrates_rc_files_and_source_documents(self):
        for origin in ('rc', 'document'):
            with self.subTest(origin=origin), \
                 self.assertWarnsRegex(UserWarning, 'theme earthy is deprecated; use default'):
                self.check_theme_generation('earthy', origin, 'default')

    def check_theme_generation(self, theme, origin, expected):
        from webquiz_layout import write_web_page
        with tempfile.TemporaryDirectory() as temporary, chdir(temporary):
            config = settings()
            xml = XML
            if origin == 'rc':
                Path('settings').write_text('theme = ' + theme + '\n')
                config.read_webquizrc(Path('settings'))
            else:
                xml = XML.replace('<webquiz>', '<webquiz theme="' + theme + '">', 1)
            Path('quiz.xml').write_text(xml)
            maker = webquiz_makequiz.MakeWebQuiz('quiz', 'quiz.xml',
                SimpleNamespace(write_web_page=write_web_page), config,
                webquiz_util.MetaData(ROOT / 'latex/webquiz.ini'))
            self.assertEqual(maker.quiz.theme, expected)
            html = Path('quiz.html').read_text()
            self.assertIn('/css/webquiz-' + expected + '.css', html)
            if theme != expected:
                self.assertNotIn('/css/webquiz-' + theme + '.css', html)

    def test_unknown_theme_still_errors_by_default_and_warns_for_custom_assets(self):
        maker = webquiz_makequiz.MakeWebQuiz.__new__(webquiz_makequiz.MakeWebQuiz)
        maker.quiz = SimpleNamespace(theme='bleu', question_list=[])
        maker.settings = SimpleNamespace(origins={}, cli_overrides={})
        with patch.object(maker, 'webquiz_error', side_effect=RuntimeError('rejected')) as error, \
             self.assertRaisesRegex(RuntimeError, 'rejected'):
            maker.check_author_values()
        self.assertIn('unknown theme "bleu". Did you mean blue?', error.call_args.args[0])
        maker.settings.origins['webquiz_url'] = 'rc'
        with patch.object(webquiz_util, 'webquiz_warning') as warning:
            maker.check_author_values()
        self.assertIn('unknown theme "bleu". Did you mean blue?', warning.call_args.args[0])

    def test_explicit_rcfile_supplies_defaults_but_cli_flags_win(self):
        with tempfile.TemporaryDirectory() as temporary, chdir(temporary):
            Path('quiz.xml').write_text(XML)
            Path('settings').write_text('engine = lua\nmake4ht = --mode draft\nwebquiz-layout = review_layout\n')
            custom_layout = SimpleNamespace(write_web_page=lambda quiz: '')
            for flags, expected in [([], ('lua', '--mode draft', custom_layout.write_web_page)),
                                    (['--latex', '--make4ht=--mode default', '--webquiz-layout=webquiz_layout'],
                                     ('latex', '--mode default', __import__('webquiz_layout').write_web_page))]:
                with patch.object(webquiz_makequiz, 'MakeWebQuiz') as make, \
                     patch.dict(sys.modules, {'review_layout': custom_layout}), \
                     patch.object(sys, 'argv', ['webquiz', '--rcfile', 'settings', '--debugging', *flags, 'quiz.xml']), \
                     redirect_stdout(io.StringIO()):
                    runpy.run_path(str(ROOT / 'webquiz/webquiz.py'), run_name='__main__')
                options = make.call_args.args[2]
                self.assertEqual((options.engine, options.make4ht_options, options.write_web_page), expected)

    def test_xml_conversion_preserves_source_and_unrelated_sidecars(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source = directory / 'quiz.xml'
            source.write_text(XML)
            (directory / 'quiz.pdf').write_bytes(b'author PDF')
            (directory / 'quiz.log').write_text('unrelated log')
            result = subprocess.run([sys.executable, str(ROOT / 'webquiz/webquiz.py'), '-qq', str(source)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((directory / 'quiz.html').exists())
            self.assertTrue(source.exists(), 'The explicitly supplied XML is input, not disposable output')
            self.assertEqual(source.read_text(), XML)
            self.assertEqual((directory / 'quiz.pdf').read_bytes(), b'author PDF')
            self.assertEqual((directory / 'quiz.log').read_text(), 'unrelated log')

    def test_recorder_rejects_changed_question_count_without_modifying_csv(self):
        first = {'quiz': 'quiz', 'columns': ['Student', 'Q1', 'Total'], 'values': ['Alice', 1, 1]}
        changed = {'quiz': 'quiz', 'columns': ['Student', 'Q1', 'Q2', 'Total'], 'values': ['Bob', 1, 0, 1]}
        with tempfile.TemporaryDirectory() as temporary:
            webquiz_record.record_results(first, temporary)
            path = Path(temporary) / 'quiz.csv'
            original = path.read_bytes()
            with self.assertRaisesRegex(ValueError, 'columns|header'):
                webquiz_record.record_results(changed, temporary)
            self.assertEqual(path.read_bytes(), original)

    def test_mathjax_configuration_preserves_queries_and_fragments(self):
        maker = webquiz_makequiz.MakeWebQuiz.__new__(webquiz_makequiz.MakeWebQuiz)
        maker.quiz_name = 'quiz'
        maker.quiz = SimpleNamespace(department='', institution='', theme='default', mathjs=False)
        maker.metadata = webquiz_util.MetaData(ROOT / 'latex/webquiz.ini')
        maker.settings = settings()
        maker.webquiz_url = '/assets'
        for url, expected in [
            ('https://example.org/MathJax.js', 'https://example.org/MathJax.js?config=MML_CHTML'),
            ('https://example.org/MathJax.js?v=2#fragment', 'https://example.org/MathJax.js?v=2&config=MML_CHTML#fragment'),
            ('https://example.org/MathJax.js?config=custom&v=2', 'https://example.org/MathJax.js?config=custom&v=2'),
            ('https://example.org/mml-chtml.js?v=4#fragment', 'https://example.org/mml-chtml.js?v=4#fragment'),
        ]:
            maker.header = ''
            maker.settings['mathjax'] = url
            maker.add_meta_data()
            self.assertIn('src="' + expected + '"', unescape(maker.header))

    def test_default_mathjax_pins_its_separate_font_distribution(self):
        from webquiz_config import DEFAULT_MATHJAX_URL, DEFAULT_MATHJAX_FONT_URL
        maker = webquiz_makequiz.MakeWebQuiz.__new__(webquiz_makequiz.MakeWebQuiz)
        maker.header = ''
        maker.quiz_name = 'quiz'
        maker.quiz = SimpleNamespace(department='', institution='', theme='default', mathjs=False)
        maker.metadata = webquiz_util.MetaData(ROOT / 'latex/webquiz.ini')
        maker.settings = settings()
        maker.settings['mathjax'] = DEFAULT_MATHJAX_URL
        maker.webquiz_url = '/assets'
        maker.add_meta_data()
        self.assertIn('src="' + DEFAULT_MATHJAX_URL + '"', maker.header)
        self.assertIn(DEFAULT_MATHJAX_FONT_URL, maker.header)
        self.assertLess(maker.header.index('webquiz-mathjax-config'), maker.header.index('id="webquiz-mathjax"'))
        self.assertNotIn('config=MML_CHTML', maker.header)

    def test_bad_custom_layout_does_not_truncate_existing_page(self):
        with tempfile.TemporaryDirectory() as temporary, chdir(temporary):
            Path('quiz.xml').write_text(XML)
            Path('quiz.html').write_text('previous usable page')
            options = SimpleNamespace(write_web_page=lambda quiz: (_ for _ in ()).throw(ValueError('bad layout')))
            with self.assertRaisesRegex(ValueError, 'bad layout'):
                webquiz_makequiz.MakeWebQuiz('quiz', 'quiz.xml', options, settings(),
                                            webquiz_util.MetaData(ROOT / 'latex/webquiz.ini'))
            self.assertEqual(Path('quiz.html').read_text(), 'previous usable page')


if __name__ == '__main__':
    unittest.main()
