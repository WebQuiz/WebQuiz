#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    WebQuiz | Printed quiz layout and extended choice-label regressions
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL),
    version 3 or later. https://www.gnu.org/licenses/

    This file is part of the WebQuiz system.
    <Andrew.Mathas@sydney.edu.au>
------------------------------------------------------------------------------
"""
import shutil
from xml.etree import ElementTree

from latex_support import LatexTestCase
from test_latex_constructs import text

LONG_ANSWER = ('This is a deliberately long but valid text answer, of the sort that '
               'can appear in a language or humanities quiz, and it should remain '
               'readable in the printed author copy without extending across the '
               'page margin. CompleteAnswerSentinel.')
LONG_TITLE = ('A long quiz title about algebra, geometry, arithmetic, computation, '
              'mathematical reasoning and other topics that students encounter during their studies')
MARGIN = 28 * 72 / 25.4


class LatexPrintTests(LatexTestCase):
    def pdf(self, name):
        self.assertTrue(shutil.which('pdftotext'), 'Printed-layout tests require Poppler pdftotext')
        result = self.run_command(['pdftotext', '-bbox', name + '.pdf', '-'])
        self.assertEqual(result.returncode, 0, result.stderr)
        return ElementTree.fromstring(result.stdout).findall('.//{*}page')

    def assert_printed_within_margins(self, pages):
        for page in pages:
            right = float(page.get('width')) - MARGIN
            for word in page.findall('.//{*}word'):
                with self.subTest(word=word.text):
                    self.assertGreaterEqual(float(word.get('xMin')), MARGIN - 1)
                    self.assertLessEqual(float(word.get('xMax')), right + 1)

    def test_long_answer_wraps_without_losing_text_or_reexecuting_model(self):
        self.write_document('long-answer', r'\begin{question}Give the full statement.\answer{'
            + r'\stepcounter{modelcalls}OnceOnlySentinel ' + LONG_ANSWER
            + r'}\end{question}\typeout{MODEL-CALLS=\arabic{modelcalls}}',
            preamble=r'\usepackage[a4paper,margin=28mm]{geometry}\newcounter{modelcalls}')
        result = self.compile('pdflatex', 'long-answer')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn('Overfull', self.log('long-answer'))
        self.assertIn('MODEL-CALLS=1', self.log('long-answer'))
        pages = self.pdf('long-answer')
        self.assert_printed_within_margins(pages)
        words = [word.text for page in pages for word in page.findall('.//{*}word')]
        self.assertEqual(words.count('OnceOnlySentinel'), 1)
        self.assertIn('CompleteAnswerSentinel.', words)

    def test_long_title_header_preserves_all_words_without_overlap_or_clipping(self):
        self.write_document('long-title', r'\begin{question}First page.\answer{yes}\end{question}'
            r'\newpage\begin{question}SecondPageSentinel.\answer{yes}\end{question}',
            title=LONG_TITLE, preamble=r'\usepackage[a4paper,margin=28mm]{geometry}\UnitCode{MATH1000}')
        result = self.compile('pdflatex', 'long-title')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn('Overfull', self.log('long-title'))
        pages = self.pdf('long-title')
        self.assertEqual(len(pages), 2)
        self.assert_printed_within_margins(pages)
        words = pages[1].findall('.//{*}word')
        unit = next(word for word in words if word.text == 'MATH1000')
        body = next(word for word in words if word.text == 'SecondPageSentinel.')
        header = [word for word in words if float(word.get('yMin')) < float(body.get('yMin')) - 2]
        content = ' '.join(word.text for word in header)
        self.assertIn(LONG_TITLE.lower(), content.lower())
        for word in header:
            if word is unit:
                continue
            overlaps = (float(word.get('xMin')) < float(unit.get('xMax')) and
                        float(word.get('xMax')) > float(unit.get('xMin')) and
                        float(word.get('yMin')) < float(unit.get('yMax')) and
                        float(word.get('yMax')) > float(unit.get('yMin')))
            self.assertFalse(overlaps, word.text + ' overlaps the unit code')
        self.assertGreater(float(body.get('yMin')), max(float(word.get('yMax')) for word in header) + 2)

    def test_extended_default_choice_labels_and_author_overrides_reach_web_and_pdf(self):
        choices = '\n'.join(('\\correct' if part == 53 else '\\incorrect') + ' Part' + str(part)
                            for part in range(1, 54))
        self.write_document('many-choices', r'\begin{question}Choose the last part.\begin{choice}[columns=4]'
            + choices + r'\end{choice}\end{question}'
            + r'\renewcommand\thechoice{[\arabic{choice}]}'
            + r'\begin{question}Choose the last part again.\begin{choice}[columns=4]'
            + choices + r'\end{choice}\end{question}')
        result = self.compile('pdflatex', 'many-choices')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn('Counter too large', self.log('many-choices'))
        result = self.convert('many-choices', retain_xml=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        xml = self.read_xml('many-choices')
        defaults = [text(item.findtext('symbol')) for item in xml.findall('./question[1]/choice/item')]
        override = [text(item.findtext('symbol')) for item in xml.findall('./question[2]/choice/item')]
        self.assertEqual(len(defaults), 53)
        self.assertEqual([defaults[i-1] for i in (1,26,27,52,53)], ['(a)','(z)','(aa)','(az)','(ba)'])
        self.assertEqual(override, ['[' + str(i) + ']' for i in range(1,54)])
        spec = self.read_spec('many-choices')
        self.assertEqual(spec['questions'][1]['choices'], 53)
        self.assertEqual(spec['questions'][1]['answer'], 52)
        self.assertEqual(spec['questions'][2]['choices'], 53)
        self.assertEqual(spec['questions'][2]['answer'], 52)
        html = (self.directory/'many-choices.html').read_text()
        self.assertIn('(aa)', html)
        self.assertIn('[53]', html)

    def test_wrapped_print_answer_does_not_change_the_web_model_or_title(self):
        self.write_document('web-model', r'\begin{question}Give the statement.\answer{' + LONG_ANSWER
            + r'}\whenRight Correct.\end{question}', title=LONG_TITLE)
        result = self.convert('web-model', retain_xml=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        xml = self.read_xml('web-model')
        self.assertEqual(text(xml.findtext('title')), LONG_TITLE)
        self.assertEqual(self.read_spec('web-model')['questions'][1]['answer'], LONG_ANSWER)


if __name__ == '__main__':
    import unittest
    unittest.main()
