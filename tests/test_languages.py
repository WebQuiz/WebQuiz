"""Audit untranslated/missing UI keys and formatting fields without fallback."""
from collections import Counter
from pathlib import Path
import re
from string import Formatter
import sys
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
from webquiz_makequiz import MakeWebQuiz
from webquiz_util import MetaData

LANGUAGES = sorted((ROOT / 'latex').glob('webquiz-*.lang'))
NEW_MESSAGES = {
    'quiz_complete', 'results_not_saved', 'marking_failed',
    'quiz_load_failed', 'runtime_load_failed', 'copyright_label',
    'math_load_failed', 'request_timed_out', 'crypto_unavailable',
    'assessment_notice', 'assessment_submission_notice', 'leave_quiz',
    'responses_ready', 'responses_saved', 'loading', 'skip_question', 'progress',
    'answered', 'retry', 'download_answers', 'submission_failed',
}


class LanguageTests(unittest.TestCase):
    def read_language(self, path):
        """Read raw definitions: the runtime loader hides duplicate/missing keys."""
        values = {}
        for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            if not line.strip() or line.lstrip().startswith(('#', '%')) or '=' not in line:
                continue
            key, value = line.split('=', 1)
            key = key.strip().lower().replace(' ', '_')
            self.assertTrue(key, f'{path.name}:{number}: empty translation key')
            self.assertNotIn(key, values, f'{path.name}:{number}: duplicate key {key!r}')
            self.assertTrue(value.strip(), f'{path.name}:{number}: empty value for {key}')
            values[key] = value.strip()
        return values

    def test_all_languages_define_the_full_english_key_set_without_duplicates(self):
        self.assertTrue(LANGUAGES, 'No language files found')
        english = self.read_language(ROOT / 'latex/webquiz-english.lang')
        self.assertTrue(NEW_MESSAGES <= english.keys(), 'English is missing new UI messages')
        for path in LANGUAGES:
            with self.subTest(language=path.stem):
                values = self.read_language(path)
                self.assertEqual(set(values), set(english),
                                 f'{path.name}: translation keys differ from English')

    def test_side_menu_renders_each_translated_copyright_label_and_metadata_years(self):
        for path in LANGUAGES:
            with self.subTest(language=path.stem):
                maker = MakeWebQuiz.__new__(MakeWebQuiz)
                maker.language = MetaData(path)
                maker.metadata = SimpleNamespace(version='6.0.0',
                    copyright='2004-2026 Example Author')
                maker.quiz = SimpleNamespace(discussion_list=[], department_url='',
                    department='', institution_url='', institution='')
                maker.number_questions = 0
                maker.add_side_menu()
                self.assertIn('&copy; ' + maker.language['copyright_label'] + '<br>',
                              maker.side_menu)
                self.assertIn('<span dir="ltr" style="overflow: visible;">2004-2026</span>',
                              maker.side_menu)
                self.assertNotIn('Example Author', maker.side_menu)
                if path.stem != 'webquiz-english':
                    self.assertNotIn('&copy; Copyright', maker.side_menu)

    def test_translation_format_fields_match_their_callers(self):
        expected = {
            'progress': Counter({'current':1,'total':1,'answered':1}),
            'choice': Counter({'': 1}),
            'multiple_incorrect': Counter({'': 1}),
            'quiz_complete': Counter({'score': 1, 'total': 1}),
            'results_not_saved': Counter({'data': 1}),
        }
        for path in LANGUAGES:
            for key, value in self.read_language(path).items():
                with self.subTest(language=path.stem, key=key):
                    try:
                        fields = list(Formatter().parse(value))
                    except ValueError as error:
                        self.fail(f'{path.name}: malformed formatting in {key}: {error}')
                    placeholders = Counter(name for _, name, _, _ in fields if name is not None)
                    self.assertEqual(placeholders, expected.get(key, Counter()))
                    for _, name, format_spec, conversion in fields:
                        if name is not None:
                            self.assertEqual(format_spec, '', 'UI fields cannot use format specifications')
                            self.assertIsNone(conversion, 'UI fields cannot use conversions')

    def test_html_language_tags_use_language_codes(self):
        expected_bases = {'czech': 'cs', 'greek': 'el', 'japanese': 'ja', 'mandarin': 'zh', 'arabic': 'ar', 'portuguese': 'pt',
                          'dutch': 'nl', 'polish': 'pl', 'turkish': 'tr'}
        for path in LANGUAGES:
            with self.subTest(language=path.stem):
                tag = self.read_language(path)['html_lang']
                self.assertRegex(tag, re.compile(r'^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$'))
                language = path.stem.removeprefix('webquiz-')
                if language in expected_bases:
                    self.assertEqual(tag.split('-')[0].lower(), expected_bases[language])


if __name__ == '__main__':
    unittest.main()
