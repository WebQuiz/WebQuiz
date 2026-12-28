#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    WebQuiz | Native LaTeX and TeX4ht interface-language regression tests
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL),
    version 3 or later. https://www.gnu.org/licenses/

    This file is part of the WebQuiz system.
    <andrew.mathas@gmail.com>
------------------------------------------------------------------------------
"""
from html.parser import HTMLParser
import unittest

from latex_support import LatexTestCase, ROOT

LANGUAGES = tuple(sorted((ROOT / 'latex').glob('webquiz-*.lang')))
WORDS = {
    'storageRequired': 'storage required',
    'storageUnavailable': 'storage unavailable',
    'anotherTab': 'another tab',
    'reloadQuiz': 'reload quiz',
    'answerTooLong': 'answer too long',
    'responsesTooLarge': 'responses too large',
    'noMore': 'no more',
    'progress': 'progress',
    'question': 'question',
    'answered': 'answered',
    'firstTry': 'side menu star',
    'right': 'side menu tick',
    'wrong': 'side menu cross',
    'retry': 'retry',
    'startAgain': 'start again', 'confirmStartAgain': 'confirm start again',
    'downloadAnswers': 'download answers',
    'submissionFailed': 'submission failed',
    'pleaseAnswer': 'please answer',
    'quizComplete': 'quiz complete',
    'responsesReady': 'responses ready',
    'responsesSaved': 'responses saved',
    'resultsNotSaved': 'results not saved',
    'markingFailed': 'marking failed',
    'mathLoadFailed': 'math load failed',
    'requestTimedOut': 'request timed out',
    'cryptoUnavailable': 'crypto unavailable',
}


def translations(path):
    """Read declared translations independently of the converter's fallback."""
    values = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        if line.lstrip().startswith(('#', '%')) or '=' not in line:
            continue
        key, value = line.split('=', 1)
        values[key.strip()] = value.strip()
    return values


class PageInterface(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.root = None
        self.inputs = []
        self.maths = []
        self.text = []
        self.feed(html)

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        if tag == 'html':
            self.root = attributes
        elif tag == 'input':
            self.inputs.append(attributes)
        elif tag == 'math':
            self.maths.append(attributes)

    def handle_data(self, text):
        self.text.append(text)


class NativeLanguageTests(LatexTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not LANGUAGES:
            raise RuntimeError('No WebQuiz interface-language files found')

    def check_language(self, path, option=None):
        language = path.stem.removeprefix('webquiz-')
        selected = option or language
        name = 'language-' + selected.lower() + ('-uppercase' if option else '')
        expected = translations(path)
        for key in ('another tab', 'reload quiz', 'answer too long', 'responses too large'):
            self.assertIn(key, expected, path.name + ': missing declared translation ' + key)
            self.assertTrue(expected[key], path.name + ': empty translation ' + key)
        self.assertIn('{limit}', expected['answer too long'])
        self.write_document(name, r'''
\begin{question}
Compute $1+1$, then write the French word for coffee.
\answer[string]{café}
\whenRight Réponse correcte: café. $1+1=2$.
\whenWrong Réessayez.
\end{question}
''', options='language=' + selected + ',submit,time=0', title='Language interface')
        result = self.convert(name, retain_xml=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        xml = self.read_xml(name)
        self.assertEqual(xml.get('language'), selected)
        self.assertEqual(xml.get('submit_button'), 'true')
        answer = xml.find('./question/answer')
        self.assertIsNotNone(answer)
        self.assertEqual(answer.get('comparison'), 'string')
        self.assertEqual(answer.get('prompt'), 'true')
        self.assertEqual(''.join(answer.itertext()).strip(), 'café')

        spec = self.read_spec(name)
        self.assertTrue(spec['startPage'])
        self.assertEqual(len(spec['questions']), 2)
        question = spec['questions'][1]
        self.assertEqual(question['type'], 'input')
        self.assertEqual(question['comparison'], 'string')
        self.assertEqual(question['answer'], 'café')
        self.assertEqual(set(spec['words']), set(WORDS))
        for public, key in WORDS.items():
            with self.subTest(word=public):
                self.assertEqual(spec['words'][public], expected[key])

        html = (self.directory / (name + '.html')).read_text(encoding='utf-8')
        page = PageInterface(html)
        self.assertIsNotNone(page.root)
        self.assertEqual(page.root['lang'], expected['html_lang'])
        direction = 'rtl' if expected['html_lang'].split('-')[0].lower() == 'ar' else 'ltr'
        self.assertEqual(page.root['dir'], direction)
        labels = {control.get('value') for control in page.inputs}
        for key in ('check answer', 'start quiz', 'submit'):
            self.assertIn(expected[key], labels)
        rendered_text = ' '.join(page.text)
        for key in ('questions', 'assessment notice', 'copyright label'):
            self.assertIn(expected[key], rendered_text)
        feedback = ' '.join(question['feedback'].values())
        feedback_text = PageInterface(feedback)
        for key in ('correct', 'incorrect'):
            self.assertIn(expected[key], ' '.join(feedback_text.text))
        self.assertIn('Réponse correcte: café.', ' '.join(feedback_text.text))
        self.assertIn('Réessayez.', ' '.join(feedback_text.text))
        self.assertTrue(page.maths, 'Question mathematics did not reach the HTML')
        if direction == 'rtl':
            self.assertTrue(all(math.get('dir') == 'ltr' for math in page.maths))
            self.assertTrue(feedback_text.maths, 'Feedback mathematics was lost')
            self.assertTrue(all(math.get('dir') == 'ltr' for math in feedback_text.maths))

    def test_language_name_is_case_insensitive(self):
        self.check_language(ROOT / 'latex/webquiz-french.lang', option='FRENCH')


def add_language_tests():
    for path in LANGUAGES:
        language = path.stem.removeprefix('webquiz-')

        def check(self, path=path):
            self.check_language(path)

        check.__doc__ = f'{language}: LaTeX option, XML, UTF-8 data and translated HTML'
        setattr(NativeLanguageTests, 'test_language_' + language + '_through_tex4ht', check)


add_language_tests()

if __name__ == '__main__':
    unittest.main()
