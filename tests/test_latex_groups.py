#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    WebQuiz | Native regression tests for grouping around quiz commands
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL),
    version 3 or later. https://www.gnu.org/licenses/

    This file is part of the WebQuiz system.
    <Andrew.Mathas@sydney.edu.au>
------------------------------------------------------------------------------
"""
import unittest

from latex_support import LatexTestCase, first_tex_error
from test_latex_constructs import Page, text


class LatexGroupTests(LatexTestCase):
    def build(self, name, body, *, preamble=''):
        self.write_document(name, body, preamble=preamble)
        result = self.compile('pdflatex', name)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_checkout_used(name)
        result = self.convert(name, retain_xml=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        xml = self.read_xml(name)
        spec = self.read_spec(name)
        html = (self.directory / (name + '.html')).read_text(encoding='utf-8')
        return xml, spec, html, Page(html)

    def test_grouped_choices_and_feedback_preserve_all_content(self):
        choices = (
            r'''\incorrect Alpha.\feedback AlphaReason.
\correct Beta $2^2$.\feedback BetaReason.
\incorrect Gamma.\feedback GammaReason.''',
            r'''{\bfseries\incorrect Alpha.}\feedback AlphaReason.
{\itshape\correct Beta $2^2$.}\feedback BetaReason.
{{\incorrect Gamma.}}\feedback GammaReason.''',
            r'''\incorrect Alpha.{\bfseries\feedback AlphaReason.}
\correct Beta $2^2$.{{\itshape\feedback BetaReason.}}
\incorrect Gamma.\begingroup\feedback GammaReason.\endgroup''',
            r'''{\bfseries\incorrect Alpha.\feedback AlphaReason.}
\begingroup\correct Beta $2^2$.\feedback BetaReason.\endgroup
{\itshape\incorrect Gamma.}{\bfseries\feedback GammaReason.}''',
        )
        body = '\n'.join(
            r'\begin{question}Question' + str(number) + r'. $1+1$.'
            + r'\begin{choice}' + content + r'\end{choice}'
            + 'Tail' + str(number) + r'.\end{question}'
            for number, content in enumerate(choices, 1))
        # Keep the command's logical XML state, while ordinary local definitions
        # still revert at the group boundary.
        body += r'''\begin{question}Local definitions.
\begin{choice}
  {\def\localword{Inside}\correct \localword.}
  \incorrect \localword.
\end{choice}\end{question}'''
        xml, spec, html, page = self.build('grouped-choices', body,
                                         preamble=r'\newcommand\localword{Outside}')
        questions = xml.findall('question')
        self.assertEqual(len(questions), 5)
        self.assertEqual(len(spec['questions']), 6)
        for number, question in enumerate(questions[:4], 1):
            with self.subTest(question=number):
                encoded = spec['questions'][number]
                choice = question.find('choice')
                items = choice.findall('item')
                feedback = choice.findall('feedback')
                self.assertEqual(len(items), 3)
                self.assertEqual(len(feedback), 3)
                self.assertEqual([item.get('correct') for item in items],
                                 ['false', 'true', 'false'])
                self.assertEqual([text(item.findtext('text')).split()[0]
                                  for item in items], ['Alpha.', 'Beta', 'Gamma.'])
                self.assertEqual([text(item.findtext('text')) for item in feedback],
                                 ['AlphaReason.', 'BetaReason.', 'GammaReason.'])
                self.assertIn('<math', items[1].findtext('text'))
                for fragment in [item.findtext('text') for item in items + feedback]:
                    self.assertNotIn('<![CDATA[', fragment)
                    self.assertNotIn('<item', fragment)
                    self.assertNotIn('<feedback', fragment)
                self.assertEqual(encoded['choices'], 3)
                self.assertEqual(encoded['answer'], 1)
                visible = page.ids['question' + str(number)]
                controls = [node for node in visible.walk() if node.tag == 'input'
                            and node.attrs.get('type') == 'radio']
                self.assertEqual(len(controls), 3)
                self.assertIn('Question' + str(number) + '.', visible.text)
                self.assertIn('Tail' + str(number) + '.', visible.text)
                for part, label in enumerate(['Alpha.', 'Beta', 'Gamma.']):
                    self.assertIn(label, page.ids[f'Q{number}option{part}-label'].text)
                    reason = label.rstrip('.') + 'Reason.'
                    self.assertIn(reason, encoded['feedback'][f'q{number}feedback{part+1}'])
                    self.assertNotIn(reason, html)
        self.assertEqual([text(item.findtext('text'))
                          for item in questions[4].findall('./choice/item')],
                         ['Inside.', 'Outside.'])
        self.assertEqual(spec['questions'][5]['choices'], 2)
        self.assertEqual(spec['questions'][5]['answer'], 0)

    def test_grouped_answers_and_feedback_preserve_models_and_trailing_text(self):
        contents = (
            r'\answer{Model1}After1.\whenRight Right1.\whenWrong Wrong1.',
            r'{\answer{Model2}}After2.{\whenRight Right2.}{\whenWrong Wrong2.}',
            r'\begingroup\answer*{Model3}\endgroup After3.'
            r'\begingroup\whenRight Right3.\endgroup'
            r'\begingroup\whenWrong Wrong3.\endgroup',
            r'{{\answer{Model4}}}After4.{{\whenRight Right4.}}{{\whenWrong Wrong4.}}',
        )
        body = '\n'.join(
            '{' + r'\begin{question}Before' + str(number) + '.' + content
            + r'\end{question}' + '}'
            for number, content in enumerate(contents, 1))
        xml, spec, html, page = self.build('grouped-answers', body)
        questions = xml.findall('question')
        self.assertEqual(len(questions), 4)
        self.assertEqual(len(spec['questions']), 5)
        for number, question in enumerate(questions, 1):
            with self.subTest(question=number):
                model = question.find('answer')
                self.assertEqual(text(model.findtext('text')), 'Model' + str(number))
                self.assertEqual(model.get('prompt'), str(number != 3).lower())
                feedback = {node.get('type'): text(node.findtext('text'))
                            for node in question.findall('when')}
                self.assertEqual(feedback, {'right': f'Right{number}.',
                                            'wrong': f'Wrong{number}.'})
                encoded = spec['questions'][number]
                self.assertEqual(encoded['answer'], 'Model' + str(number))
                self.assertIn(f'Right{number}.', encoded['feedback'][f'q{number}true'])
                self.assertIn(f'Wrong{number}.', encoded['feedback'][f'q{number}false'])
                visible = page.ids['question' + str(number)]
                self.assertIn(f'Before{number}.', visible.text)
                self.assertIn(f'After{number}.', visible.text)
                self.assertNotIn(f'Right{number}.', html)
                self.assertNotIn(f'Wrong{number}.', html)

    def test_grouped_feedback_cannot_hide_a_duplicate_feedback_command(self):
        for number, first in enumerate((r'{\feedback First.}',
                                        r'{{\feedback First.}}',
                                        r'\begingroup\feedback First.\endgroup'), 1):
            with self.subTest(group=number):
                name = 'duplicate-grouped-feedback-' + str(number)
                self.write_document(name, r'\begin{question}Select.\begin{choice}'
                    + r'\correct A.' + first + r'\feedback Second.'
                    + r'\incorrect B.\end{choice}\end{question}')
                result = self.compile('pdflatex', name)
                self.assertNotEqual(result.returncode, 0,
                                    'Grouping must not permit two feedbacks for one choice')
                self.assertIn('Only one feedback per option is allowed',
                              first_tex_error(self.log(name)))
                result = self.convert(name)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Only one feedback per option is allowed',
                              ' '.join((result.stdout + result.stderr).split()))
                self.assertFalse((self.directory / (name + '.html')).exists())
                self.assertFalse((self.directory / name / ('wq-' + name + '.js')).exists())


if __name__ == '__main__':
    unittest.main()
