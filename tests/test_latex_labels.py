#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    WebQuiz | Native formatted choice-label regressions
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL),
    version 3 or later. https://www.gnu.org/licenses/

    This file is part of the WebQuiz system.
    <Andrew.Mathas@sydney.edu.au>
------------------------------------------------------------------------------
"""
import shutil
import unittest

import test_encoding
from latex_support import LatexTestCase, ROOT
from specifications import read_script
from test_latex_constructs import Page, text


class LatexLabelTests(LatexTestCase):
    def test_pre_2020_kernel_has_an_intentional_error_before_modern_interfaces(self):
        source = self.write_document('old-kernel', 'Unsupported kernel.')
        source.write_text(r'\def\fmtversion{2019-10-01}' + '\n' + source.read_text(), encoding='utf-8')
        result = self.compile('pdflatex', 'old-kernel')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('WebQuiz requires LaTeX 2020-10-01 or later',
                      ' '.join((result.stdout + result.stderr).split()))
        self.assertNotIn('Undefined control sequence', result.stdout)

    def test_normalised_answer_accepts_keyboard_apostrophe_after_tex_typography(self):
        self.write_document('normalised-answer', r'''\begin{question}
Who?\answer[normalised]{O'Brien}\whenRight Yes.\whenWrong Try again.
\end{question}''')
        result = self.compile('pdflatex', 'normalised-answer')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.convert('normalised-answer')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        spec = self.read_spec('normalised-answer')
        self.assertEqual(spec['questions'][1]['comparison'], 'normalised')
        self.assertEqual(spec['questions'][1]['answer'], 'O’Brien')
        script = read_script(self.directory / 'normalised-answer/wq-normalised-answer.js')
        test_encoding.EncodingTests.browser(self, script, 'numeric',
            responses=[["O'Brien", True], ['O’Brien', True], ['O’brien', False], [" O'Brien", False]])

    def test_formatted_and_mathematical_choice_labels_survive_native_conversion(self):
        self.write_document('formatted-labels', r'''
\renewcommand\thechoice{\textbf{\Roman{choice}}}
\begin{question}Choose.\begin{choice}[multiple,columns=2]
  \correct First.\feedback First reason.
  \incorrect Second.\feedback Second reason.
  \correct Third.\feedback Third reason.
\end{choice}\end{question}
\renewcommand\thechoice{$x^{\arabic{choice}}$}
\begin{question}Choose a power.\begin{choice}
  \incorrect Fourth.\feedback Fourth reason.
  \correct Fifth.\feedback Fifth reason.
\end{choice}\end{question}
''', options='randomparts')
        result = self.compile('pdflatex', 'formatted-labels')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.convert('formatted-labels', retain_xml=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        xml = self.read_xml('formatted-labels')
        spec = self.read_spec('formatted-labels')
        html = (self.directory / 'formatted-labels.html').read_text(encoding='utf-8')
        page = Page(html)
        first = xml.findall('question')[0].findall('./choice/item')
        self.assertEqual([text(item.findtext('symbol')) for item in first], ['I', 'II', 'III'])
        for part, item in enumerate(first):
            symbol = item.findtext('symbol')
            self.assertIn('<span', symbol)
            self.assertIn('cmbx', symbol)
            self.assertEqual(text(item.findtext('text')), ['First.', 'Second.', 'Third.'][part])
            labels = [node for node in page.nodes if node.tag == 'label'
                      and node.attrs.get('for') == 'Q1option' + str(part)]
            self.assertEqual(len(labels), 1)
            self.assertEqual(labels[0].text, ['I', 'II', 'III'][part])
            feedback = spec['questions'][1]['feedback']['q1feedback0']
            self.assertIn(symbol.strip(), feedback)
        second = xml.findall('question')[1].findall('./choice/item')
        for part, item in enumerate(second):
            symbol = item.findtext('symbol')
            self.assertIn('<math', symbol)
            self.assertIn('<msup>', symbol)
            self.assertIn(str(part + 1), symbol)
            self.assertIn(symbol.strip(), html)
            self.assertIn(symbol.strip(), spec['questions'][2]['feedback'][f'q2feedback{part + 1}'])
        if shutil.which('xmllint'):
            path = next(self.directory.glob('.webquiz-build-*/formatted-labels.xml'))
            result = self.run_command(['xmllint', '--nonet', '--noout', '--dtdvalid',
                                       str(ROOT / 'webquiz/webquiz.dtd'), str(path)])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
