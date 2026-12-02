#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    WebQuiz | Native discussion heading markup regressions
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL),
    version 3 or later. https://www.gnu.org/licenses/

    This file is part of the WebQuiz system.
    <Andrew.Mathas@sydney.edu.au>
------------------------------------------------------------------------------
"""
import unittest

from latex_support import LatexTestCase
from test_latex_constructs import Page


def nodes(fragment, tag):
    return [node for node in Page(fragment).nodes if node.tag == tag]


class LatexHeadingTests(LatexTestCase):
    def check_heading_markup(self, language, one_page=True):
        name = 'rich-headings-' + language + ('-onepage' if one_page else '-separate')
        self.write_document(name, r'''
\begin{discussion}[Power $x^2$][Working with $x^2$]
First discussion body: $x^2$.
\end{discussion}
\begin{discussion}[Rate $\frac12$][A \HeadingEmphasis{bold} café heading: $\frac{1}{2}$]
Second discussion body.
\end{discussion}
\begin{discussion}[Plain menu][Plain heading]
Plain discussion body.
\end{discussion}
\begin{question}Compute $1+1$.\answer[integer]{2}\whenRight Correct.\end{question}
''', options=('onepage,' if one_page else '') + 'language=' + language, preamble=r'''\usepackage[T1]{fontenc}
\newcommand\HeadingEmphasis[1]{\textbf{#1}}
\ifdefined\HCode
  \renewcommand\HeadingEmphasis[1]{\HCode{<strong>}#1\HCode{</strong>}}
\fi''')
        result = self.compile('pdflatex', name)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_checkout_used(name)
        result = self.convert(name, retain_xml=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        xml = self.read_xml(name)
        headings = xml.findall('discussion/heading')
        self.assertEqual(len(headings), 3)
        self.assertTrue(any(element.tag.rsplit('}', 1)[-1] == 'msup' for element in headings[0].iter()))
        self.assertTrue(any(element.tag.rsplit('}', 1)[-1] == 'mfrac' for element in headings[1].iter()))

        spec = self.read_spec(name)
        self.assertEqual(len(spec['discussions']), 4)
        self.assertEqual(spec['discussions'][3], 'Plain heading')
        self.assertEqual(spec['questions'][1]['answer'], '2')
        self.assertEqual(len(nodes(spec['discussions'][1], 'msup')), 1)
        self.assertEqual(len(nodes(spec['discussions'][2], 'mfrac')), 1)
        self.assertTrue(any('bold' in node.text for node in nodes(spec['discussions'][2], 'strong')))

        html = (self.directory / (name + '.html')).read_text(encoding='utf-8')
        page = Page(html)
        for number, tag in ((1, 'msup'), (2, 'mfrac')):
            visible = page.ids['question-' + str(number)]
            menu = page.ids['button-' + str(number)]
            panel_headings = [node for node in visible.walk()
                              if 'question-label' in node.attrs.get('class', '').split()]
            if one_page:
                self.assertEqual(len(panel_headings), 1)
                self.assertTrue(any(node.tag == tag for node in panel_headings[0].walk()),
                                panel_headings[0].text)
            else:
                self.assertEqual(panel_headings, [])
            self.assertTrue(any(node.tag == tag for node in menu.walk()), menu.text)
        if not one_page:
            self.assertTrue(any(node.tag == 'msup' for node in page.ids['question-number'].walk()))
        self.assertIn('First discussion body:', page.ids['question-1'].text)
        self.assertIn('Second discussion body.', page.ids['question-2'].text)
        self.assertIn('Plain discussion body.', page.ids['question-3'].text)
        self.assertEqual(page.ids['button-3'].text, 'Plain menu')
        if language == 'arabic':
            for fragment in spec['discussions'][1:3]:
                self.assertTrue(all(math.attrs.get('dir') == 'ltr' for math in nodes(fragment, 'math')))
            self.assertTrue(all(math.attrs.get('dir') == 'ltr' for math in nodes(html, 'math')))

    def test_mathematical_and_formatted_headings_reach_the_page_menu_and_specs(self):
        self.check_heading_markup('english')

    def test_default_layout_keeps_mathematical_heading_in_the_central_header(self):
        self.check_heading_markup('english', one_page=False)

    def test_arabic_headings_keep_mathematics_ltr_in_html_and_deferred_specs(self):
        self.check_heading_markup('arabic', one_page=False)


if __name__ == '__main__':
    unittest.main()
