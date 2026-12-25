#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    WebQuiz | Choice-label feedback and dropdown interaction regressions
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL),
    version 3 or later. https://www.gnu.org/licenses/

    This file is part of the WebQuiz system.
    <Andrew.Mathas@sydney.edu.au>
------------------------------------------------------------------------------
"""
import io
from contextlib import redirect_stdout
from types import SimpleNamespace
import unittest

import test_encoding
import webquiz_xml
from test_latex_constructs import Page


class ChoiceReviewTests(unittest.TestCase):
    generate = test_encoding.EncodingTests.generate
    decode = test_encoding.EncodingTests.decode
    browser = test_encoding.EncodingTests.browser

    def test_legacy_attribute_and_rendered_content_labels_preserve_choice_text(self):
        quiz = webquiz_xml.ReadWebQuizXmlFile(io.StringIO('''<webquiz><question><text>Body.</text>
<choice type="multiple" columns="2">
  <item correct="true" symbol="I"><text>First.</text></item><feedback><text>First reason.</text></feedback>
  <item correct="false"><symbol><![CDATA[<strong>II</strong>]]></symbol><text>Second.</text></item>
  <feedback><text>Second reason.</text></feedback>
</choice>Tail.</question></webquiz>'''), SimpleNamespace(settings={}, debugging=False))
        question = quiz.question_list[0]
        self.assertEqual([item.symbol for item in question.items], ['I', '<strong>II</strong>'])
        self.assertEqual([item.text for item in question.items], ['First.', 'Second.'])
        self.assertEqual([item.feedback for item in question.items], ['First reason.', 'Second reason.'])
        self.assertEqual(question.text.strip(), 'Body.')
        self.assertEqual(question.after_text.strip(), 'Tail.')

    def test_missing_choice_label_has_a_clear_diagnostic(self):
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit):
            webquiz_xml.ReadWebQuizXmlFile(io.StringIO('''<webquiz><question><text>Choose.</text>
<choice type="single" columns="1"><item correct="true"><text>One.</text></item></choice>
</question></webquiz>'''), SimpleNamespace(settings={}, debugging=False))
        self.assertIn('choice items require a symbol attribute or symbol element', output.getvalue())

    def test_successful_feedback_uses_authored_labels_in_displayed_order(self):
        symbols = ['<strong>I</strong>', '<strong>II</strong>', '<strong>III</strong>']
        for shuffle in (False, True):
            for columns in (1, 2):
                with self.subTest(shuffle=shuffle, columns=columns):
                    question = dict(type='multiple', columns=columns, items=[
                        SimpleNamespace(correct=str(part != 1).lower(), symbol=symbol,
                                        text='Choice ' + str(part), feedback='Reason ' + str(part))
                        for part, symbol in enumerate(symbols)])
                    script = self.generate([question], shuffle_parts=shuffle)
                    feedback = self.decode(script)['questions'][1]['feedback']['q1feedback0']
                    labels = [node for node in Page(feedback).nodes
                              if node.tag == 'span' and 'data-webquiz-part' in node.attrs]
                    self.assertEqual([node.attrs['data-webquiz-part'] for node in labels], ['0', '1', '2'])
                    self.assertEqual([node.text for node in labels], ['I', 'II', 'III'])
                    self.assertEqual([node.children[0].tag for node in labels], ['strong'] * 3)
                    self.browser(script, 'custom_feedback', partSymbols=[symbols],
                                 randomZero=True, choiceLabels=True)

    def test_dropdown_dismissal_keeps_check_next_and_icon_actions(self):
        script = self.generate([dict(type='input', comparison='string', answer='answer'),
                                dict(type='input', comparison='string', answer='next')])
        self.browser(script, 'dropdown_actions')

    def test_user_navigation_focuses_content_without_stealing_load_focus(self):
        for one_page in (False, True):
            with self.subTest(one_page=one_page):
                script = self.generate([dict(type='input', comparison='string', answer='answer'),
                                        dict(type='input', comparison='string', answer='next')],
                                       discussions=['Read this first.'], one_page=one_page)
                self.browser(script, 'navigation_focus')

    def test_normalised_comparison_is_explicit_and_preserves_other_distinctions(self):
        model = 'O’Brien says “Café”.'
        responses = [
            (model, True),
            ('O\'Brien says "Café".', True),
            ('O\'Brien says "Cafe\u0301".', True),
            ('O‘Brien says “Café”.', True),
            ('o\'brien says "Café".', False),
            ('O\'Brien says "Cafe".', False),
            ('O\'Brien  says "Café".', False),
            (' O\'Brien says "Café".', True),
            ('O\'Brien says "Café". ', True),
            ('O\'Brien says "Café"', False),
        ]
        for comparison in ('normalised', 'string', 'lowercase'):
            with self.subTest(comparison=comparison):
                script = self.generate([dict(type='input', comparison=comparison, answer=model)])
                cases = responses if comparison == 'normalised' else [
                    (answer, answer.strip().lower() == model.lower() if comparison == 'lowercase' else answer.strip() == model)
                    for answer, _ in responses]
                if comparison == 'lowercase':
                    cases.append((model.upper(), True))
                self.browser(script, 'numeric', responses=cases, mathFailure='missing')
        script = self.generate([dict(type='input', comparison='normalised', answer='side-by-side')])
        self.browser(script, 'numeric', responses=[('side-by-side', True), ('side–by–side', False),
                                                 ('side—by—side', False), ('side by side', False)])


if __name__ == '__main__':
    unittest.main()
