#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    WebQuiz | Native LaTeX construct and generated-content regression tests
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL),
    version 3 or later. https://www.gnu.org/licenses/

    This file is part of the WebQuiz system.
    <Andrew.Mathas@sydney.edu.au>
------------------------------------------------------------------------------

These tests follow public LaTeX spelling through TeX4ht XML into the published
HTML and quiz specifications. They complement the browser's grading tests.
"""
from dataclasses import dataclass, field
from html.parser import HTMLParser
import json
import re

from latex_support import LatexTestCase


@dataclass
class Node:
    tag: str
    attrs: dict
    children: list = field(default_factory=list)

    @property
    def text(self):
        return ' '.join(''.join(child.text if isinstance(child, Node) else child
                               for child in self.children).split())

    def walk(self):
        yield self
        for child in self.children:
            if isinstance(child, Node):
                yield from child.walk()


class Page(HTMLParser):
    """Inspect semantic controls and text without depending on HTML formatting."""
    VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link',
            'meta', 'param', 'source', 'track', 'wbr'}

    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.root = Node('document', {})
        self.stack = [self.root]
        self.feed(html)
        self.nodes = list(self.root.walk())
        self.ids = {node.attrs['id']: node for node in self.nodes if 'id' in node.attrs}

    def handle_starttag(self, tag, attributes):
        node = Node(tag, dict(attributes))
        self.stack[-1].children.append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attributes):
        self.stack[-1].children.append(Node(tag, dict(attributes)))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)

    def with_class(self, name):
        return [node for node in self.nodes if name in node.attrs.get('class', '').split()]


def text(fragment):
    return Page(fragment or '').root.text


ANSWER_MODELS = (
    ('string', 'café'),
    ('integer', '42'),
    ('lowercase', 'ÉCOLE'),
    ('normalised', 'Café'),
    ('number', '3/4'),
    ('complex', '2+3i'),
    ('significant', '0.0300'),
)


class LatexConstructTests(LatexTestCase):
    def build(self, name, body, *, options='', preamble='', settings='', draft=True):
        self.write_document(name, body, options=options, preamble=preamble,
                            title='Construct fixture')
        result = self.convert(name, draft=draft, extra_settings=settings, retain_xml=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        html = (self.directory / (name + '.html')).read_text(encoding='utf-8')
        return self.read_xml(name), self.read_spec(name), html, Page(html)

    def test_issue_15_lists_in_feedback_keep_counters_and_list_structure(self):
        body = r"""\begin{question}How many letters are there in `old'?
\begin{choice}[multiple]
\incorrect Two.\feedback We have:\begin{enumerate}\item O\item L\item D\end{enumerate}
\correct Three.\feedback We have:\begin{itemize}\item O\item L\item D\end{itemize}
\incorrect Four.\feedback We have:\begin{description}\item[1st] O\item[2nd] L\item[3rd] D\end{description}
\typeout{ISSUE-15-CHOICES=\arabic{choice}}
\end{choice}\end{question}
\begin{question}\typeout{ISSUE-15-QUESTION=\thequestion}Write x.\answer{x}\end{question}"""
        self.write_document('feedback-lists', body)
        result = self.compile('pdflatex', 'feedback-lists')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('ISSUE-15-CHOICES=3', self.log('feedback-lists'))
        self.assertIn('ISSUE-15-QUESTION=2', self.log('feedback-lists'))
        result = self.convert('feedback-lists')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        question = self.read_spec('feedback-lists')['questions'][1]
        self.assertEqual(question['answer'], [1])
        feedback = Page(question['feedback']['q1feedback0'])
        self.assertEqual([node.text for node in feedback.nodes if node.tag == 'dt'], ['1st', '2nd', '3rd'])
        self.assertEqual(len([node for node in feedback.nodes if node.tag == 'ol']), 2)
        self.assertEqual(len([node for node in feedback.nodes if node.tag == 'ul']), 1)

    def test_each_answer_comparison_and_star_preserves_model_prompt_and_feedback(self):
        cases = [(method, answer, star) for method, answer in ANSWER_MODELS
                 for star in (False, True)]
        cases.extend((None, 'Implicit café', star) for star in (False, True))
        cases.append((None, 'A longer model answer with several words should keep '
                      'its visible spaces across TeX4ht output wrapping.', False))
        body = []
        for number, (method, answer, star) in enumerate(cases, 1):
            option = '[' + method + ']' if method else ''
            body.append(r'\begin{question}Case' + str(number) + '.'
                + r'\answer' + ('*' if star else '') + option + '{' + answer + '}'
                + ' Tail' + str(number) + '.'
                + r'\whenRight RightSentinel' + str(number) + '.'
                + r'\whenWrong WrongSentinel' + str(number) + '.'
                + r'\end{question}')
        self.write_document('answers', '\n'.join(body), preamble=r'\usepackage[T1]{fontenc}')
        # The same complete public answer matrix must remain printable in both
        # supported legacy engines as well as convertible to an interactive quiz.
        for engine in ('latex', 'pdflatex'):
            with self.subTest(engine=engine):
                result = self.compile(engine, 'answers')
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assert_checkout_used('answers')
        result = self.convert('answers', retain_xml=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        xml, spec = self.read_xml('answers'), self.read_spec('answers')
        html = (self.directory / 'answers.html').read_text(encoding='utf-8')
        page = Page(html)
        self.assertEqual(len(xml.findall('question')), len(cases))
        self.assertEqual(len(spec['questions']), len(cases) + 1)
        for number, ((method, answer, star), question, encoded) in enumerate(
                zip(cases, xml.findall('question'), spec['questions'][1:]), 1):
            with self.subTest(comparison=method or 'implicit string', starred=star):
                comparison = method or 'string'
                model = question.find('answer')
                self.assertEqual(model.attrib, {'prompt': str(not star).lower(),
                                               'comparison': comparison})
                self.assertEqual(text(model.findtext('text')), answer)
                self.assertEqual(encoded['type'], 'input')
                self.assertEqual(encoded['comparison'], comparison)
                self.assertEqual(encoded['answer'], answer.lower() if comparison == 'lowercase' else answer)
                feedback = {when.get('type'): text(when.findtext('text'))
                            for when in question.findall('when')}
                self.assertIn('RightSentinel' + str(number), feedback['right'])
                self.assertIn('WrongSentinel' + str(number), feedback['wrong'])
                self.assertIn('RightSentinel' + str(number), encoded['feedback'][f'q{number}true'])
                self.assertIn('WrongSentinel' + str(number), encoded['feedback'][f'q{number}false'])
                visible = page.ids['question' + str(number)]
                self.assertEqual('Answer:' in visible.text, not star)
                self.assertIn('Tail' + str(number) + '.', visible.text)
                inputs = [node for node in visible.walk() if node.tag == 'input'
                          and node.attrs.get('type') == 'text']
                self.assertEqual(len(inputs), 1)
                direction = 'ltr' if comparison in {'integer', 'number', 'complex', 'significant'} else 'auto'
                self.assertEqual(inputs[0].attrs['dir'], direction)
                self.assertNotIn('RightSentinel' + str(number), html)
                self.assertNotIn('WrongSentinel' + str(number), html)

    def test_choice_modes_columns_labels_feedback_and_trailing_text(self):
        cases = (
            ('single,columns=2', 'single', 2, [1]),
            ('multiple', 'multiple', 1, []),
            (r'columns=\ncols,multiple', 'multiple', 2, [0]),
            ('multiple,columns=3', 'multiple', 3, [0, 2]),
            ('columns=1', 'single', 1, [0]),
        )
        body = []
        for number, (options, kind, columns, correct) in enumerate(cases, 1):
            choices = ''.join((r'\correct ' if part in correct else r'\incorrect ')
                              + f'Choice{number}{part}.'
                              + r'\feedback ' + f'Reason{number}{part}.'
                              for part in range(3))
            body.append(r'\begin{question}Select.' + r'\begin{choice}[' + options + ']'
                        + choices + r'\end{choice}' + f'Tail{number}.' + r'\end{question}')
        xml, spec, html, page = self.build('choices', '\n'.join(body),
            preamble=r'\renewcommand\thechoice{\Roman{choice}}\newcommand\ncols{2}')
        self.assertEqual(len(xml.findall('question')), len(cases))
        self.assertEqual(len(spec['questions']), len(cases) + 1)
        for number, ((_, kind, columns, correct), question, encoded) in enumerate(
                zip(cases, xml.findall('question'), spec['questions'][1:]), 1):
            with self.subTest(question=number, type=kind, correct=correct):
                choice = question.find('choice')
                self.assertEqual(choice.attrib, {'type': kind, 'columns': str(columns)})
                items = choice.findall('item')
                feedbacks = choice.findall('feedback')
                self.assertEqual(len(feedbacks), 3)
                self.assertEqual([text(item.findtext('symbol')) for item in items], ['I', 'II', 'III'])
                self.assertEqual([index for index, item in enumerate(items)
                                  if item.get('correct') == 'true'], correct)
                self.assertEqual(encoded['type'], kind)
                self.assertEqual(encoded['columns'], columns)
                self.assertEqual(encoded['choices'], 3)
                self.assertEqual(encoded['answer'], correct[0] if kind == 'single' else correct)
                visible = page.ids['question' + str(number)]
                controls = [node for node in visible.walk() if node.tag == 'input'
                            and node.attrs.get('type') in ('radio', 'checkbox')]
                self.assertEqual(len(controls), 3)
                self.assertEqual({node.attrs['type'] for node in controls},
                                 {'radio' if kind == 'single' else 'checkbox'})
                self.assertIn(f'Tail{number}.', visible.text)
                for part, symbol in enumerate(('I', 'II', 'III')):
                    identifier = f'Q{number}option{part}'
                    labels = [node for node in visible.walk() if node.tag == 'label'
                              and node.attrs.get('for') == identifier]
                    self.assertEqual([node.text for node in labels], [symbol])
                    self.assertEqual(page.ids[identifier].attrs['aria-labelledby'], identifier + '-label')
                    self.assertIn(f'Choice{number}{part}.', page.ids[identifier + '-label'].text)
                    reason = f'Reason{number}{part}.'
                    self.assertIn(reason, text(feedbacks[part].findtext('text')))
                    self.assertIn(reason, encoded['feedback'][f'q{number}feedback{part+1}'])
                    self.assertNotIn(reason, html)
                self.assertNotIn(f'Tail{number}.', ''.join(encoded['feedback'].values()))

    def test_discussion_headings_and_reference_variants_reach_the_right_targets(self):
        body = r'''\begin{discussion}\label{d:default}DefaultDiscussion.\end{discussion}
\begin{discussion}[Short]\label{d:one}OneArgumentDiscussion.\end{discussion}
\begin{discussion}[Menu][FullHeading]\label{d:two}TwoArgumentDiscussion.
\dref{d:one}\dref*{d:one}\dref[DiscussionButton]{d:two}\dref*[DiscussionLink]{d:two}
\qref{q:two}\qref*{q:two}\qref[QuestionButton]{q:two}\qref*[QuestionLink]{q:two}
\Qref{2}\Qref*{2}\Qref[PositionButton]{2}\Qref*[PositionLink]{2}
\end{discussion}
\begin{question}\label{q:one}FirstQuestion.\answer{one}\end{question}
\begin{question}\label{q:two}SecondQuestion.\answer{two}\end{question}'''
        xml, spec, html, page = self.build('references', body,
            options='onepage,randomquestions', draft=False)
        discussions = xml.findall('discussion')
        self.assertEqual([text(item.findtext('short_heading')) for item in discussions],
                         ['Discussion', 'Short', 'Menu'])
        self.assertEqual([text(item.findtext('heading')) for item in discussions],
                         ['Discussion', 'Short', 'FullHeading'])
        self.assertEqual([text(value) if value is not None else None for value in spec['discussions']],
                         [None, 'Discussion', 'Short', 'FullHeading'])
        self.assertEqual([q['answer'] for q in spec['questions'][1:]], ['one', 'two'])
        expected = {
            ('span', 'Short', 'gotoSourceQuestion(-2);'),
            ('a', 'Short', 'gotoSourceQuestion(-2);return false;'),
            ('span', 'DiscussionButton', 'gotoSourceQuestion(-3);'),
            ('a', 'DiscussionLink', 'gotoSourceQuestion(-3);return false;'),
            ('span', '2', 'gotoSourceQuestion(2);'),
            ('a', '2', 'gotoSourceQuestion(2);return false;'),
            ('span', 'QuestionButton', 'gotoSourceQuestion(2);'),
            ('a', 'QuestionLink', 'gotoSourceQuestion(2);return false;'),
            ('span', '2', 'gotoQuestion(2);'),
            ('a', '2', 'gotoQuestion(2);return false;'),
            ('span', 'PositionButton', 'gotoQuestion(2);'),
            ('a', 'PositionLink', 'gotoQuestion(2);return false;'),
        }
        actual = {(node.tag, node.text, node.attrs.get('onclick')) for node in page.nodes}
        self.assertTrue(expected <= actual, expected - actual)
        for node in page.nodes:
            if node.attrs.get('onclick', '').startswith(('gotoSourceQuestion(', 'gotoQuestion(')):
                self.assertRegex(node.attrs['onclick'], r'^goto(?:Source)?Question\(-?\d+\)(?:;return false;|;?)$')
                if node.tag == 'a':
                    self.assertEqual(node.attrs['href'], '#')
                if node.tag == 'span':
                    self.assertEqual(node.attrs.get('role'), 'button')
                    self.assertEqual(node.attrs.get('tabindex'), '0')
        for number, sentinel in enumerate(('DefaultDiscussion', 'OneArgumentDiscussion', 'TwoArgumentDiscussion'), 1):
            self.assertIn(sentinel, page.ids['question-' + str(number)].text)
        logs = list(self.directory.glob('.webquiz-build-*/references.log'))
        self.assertEqual(len(logs), 1)
        self.assertNotRegex(logs[0].read_text(encoding='utf-8', errors='replace'),
                            r'Reference .* undefined')

    def test_quizindex_default_custom_and_starred_entries_keep_counter_and_titles(self):
        body = r'''\begin{quizindex}
\quiz{FirstIndex}
\quiz[custom.html?topic=1\&part=2]{CustomIndex}
\quiz*{ThirdIndex}
\quiz*[last.html\#section]{LastIndex}
\end{quizindex}'''
        xml, spec, html, page = self.build('index-variants', body)
        expected_urls = ['quiz1.html', 'custom.html?topic=1&part=2', 'quiz3.html', 'last.html#section']
        items = xml.findall('quizindex/index_item')
        self.assertEqual([item.get('prompt') for item in items], ['true', 'true', 'false', 'false'])
        self.assertEqual([item.get('url') for item in items], expected_urls)
        index = page.with_class('quiz-index')
        self.assertEqual(len(index), 1)
        links = [node for node in index[0].walk() if node.tag == 'a']
        self.assertEqual([(node.attrs.get('href'), node.text) for node in links], list(zip(expected_urls,
            ['Quiz 1. FirstIndex', 'Quiz 2. CustomIndex', 'ThirdIndex', 'LastIndex'])))
        javascript = (self.directory / 'quizindex.js').read_text(encoding='utf-8')
        menu = json.loads(re.search(r'WQ[.]quizIndex\s*=\s*(.*);', javascript, re.S)[1])
        self.assertEqual(menu, [[node.text, node.attrs['href']] for node in links])
        self.assertEqual(spec['questions'], [None])
        self.assertEqual(spec['discussions'], [None])

    def test_empty_and_discussion_only_quizzes_have_no_phantom_questions(self):
        for name, body, headings in (
            ('empty', '', []),
            ('discussion-only', r'\begin{discussion}[Revision]Read this material.\end{discussion}',
             ['Revision']),
        ):
            with self.subTest(document=name):
                xml, spec, html, page = self.build(name, body)
                self.assertEqual(xml.findall('question'), [])
                self.assertEqual(spec['questions'], [None])
                self.assertEqual([text(value) for value in spec['discussions'][1:]], headings)
                self.assertEqual(len(xml.findall('discussion')), len(headings))
                self.assertFalse(any(re.fullmatch(r'question[1-9]\d*', identifier)
                                     for identifier in page.ids))
                self.assertFalse(any(re.fullmatch(r'button[1-9]\d*', identifier)
                                     for identifier in page.ids))
                if headings:
                    self.assertIn('Read this material.', page.ids['question-1'].text)

    def test_metadata_breadcrumbs_and_published_university_aliases(self):
        for number, institution_macro in enumerate(('Institution', 'University')):
            with self.subTest(institution_macro=institution_macro):
                preamble = r'''\UnitCode{U200}\UnitName{Algebra café}\UnitURL{/unit?part=1\&mode=2}
\QuizzesURL{/catalog?unit=U200\&year=2026}
\Department{DepartmentSentinel}\DepartmentURL{/department?x=1\&y=2}
\INSTITUTION{InstitutionSentinel}\INSTITUTIONURL{/institution?x=1\&y=2}
\BreadCrumb{SpecialBreadcrumb}
\BreadCrumbs{breadcrumb | unitcode | unitname | department | institution | quizindex | Title | Catalogue /other?x=1\&y=2}'''.replace('INSTITUTION', institution_macro)
                xml, spec, html, page = self.build('metadata-' + str(number),
                    r'\begin{question}MetadataQuestion.\answer{oui}\end{question}', preamble=preamble)
                self.assertEqual(text(xml.findtext('unit_code')), 'U200')
                self.assertEqual(text(xml.findtext('unit_name')), 'Algebra café')
                self.assertEqual(text(xml.findtext('department')), 'DepartmentSentinel')
                self.assertEqual(text(xml.findtext('institution')), 'InstitutionSentinel')
                self.assertEqual(xml.find('unit_name').get('url'), '/unit?part=1&mode=2')
                self.assertEqual(xml.find('unit_name').get('quizzes_url'), '/catalog?unit=U200&year=2026')
                self.assertEqual(xml.find('institution').get('url'), '/institution?x=1&y=2')
                self.assertEqual(text(xml.findtext('breadcrumb')), 'SpecialBreadcrumb')
                breadcrumbs = page.with_class('breadcrumbs')
                self.assertEqual(len(breadcrumbs), 1)
                for label in ('SpecialBreadcrumb', 'U200', 'Algebra café', 'DepartmentSentinel',
                              'InstitutionSentinel', 'Construct fixture', 'Catalogue'):
                    self.assertIn(label, breadcrumbs[0].text)
                urls = {node.attrs.get('href') for node in breadcrumbs[0].walk() if node.tag == 'a'}
                self.assertTrue({'/unit?part=1&mode=2', '/department?x=1&y=2',
                    '/institution?x=1&y=2', '/other?x=1&y=2'} <= urls)
                self.assertIn('/catalog?unit=U200&amp;year=2026', html)
                self.assertEqual(spec['questions'][1]['answer'], 'oui')

    def test_layout_storage_feedback_submission_time_and_theme_options_reach_html_and_specs(self):
        profiles = (
            ('defaults', '', '',
             {'feedback': True, 'onePage': False, 'sideMenuOpen': True, 'startPage': False,
              'timeLimit': 0, 'store': 'localStorage'}, 'default'),
            ('enabled', 'feedback,onepage,showsidemenu,submit,time=7,store=session,theme=darkred,debugging',
             'feedback=false\none-page=false\nhide-side-menu=true\nsubmit-button=false\ntime-limit=0\nstore=local\ntheme=blue\n',
             {'feedback': True, 'onePage': True, 'sideMenuOpen': True, 'startPage': True,
              'timeLimit': 7, 'store': 'sessionStorage'}, 'darkred'),
            ('disabled', 'nofeedback,separatepages,hidesidemenu,nosubmit,time=0,store=local,theme=blue',
             'feedback=true\none-page=true\nhide-side-menu=false\nsubmit-button=true\ntime-limit=5\nstore=session\ntheme=darkred\n',
             {'feedback': False, 'onePage': False, 'sideMenuOpen': False, 'startPage': False,
              'timeLimit': 0, 'store': 'localStorage'}, 'blue'),
        )
        for name, options, defaults, expected, theme in profiles:
            with self.subTest(profile=name):
                xml, spec, html, page = self.build('options-' + name,
                    r'\begin{question}OptionQuestion.\answer{oui}\whenRight CorrectSentinel.\end{question}',
                    options=options, settings=defaults)
                for key, value in expected.items():
                    self.assertEqual(spec[key], value, key)
                self.assertIn('webquiz-' + theme + '.css', html)
                self.assertEqual('starting-page' in page.ids, expected['startPage'])
                if name == 'enabled':
                    self.assertEqual(xml.get('debugging'), 'true')
                    self.assertEqual(xml.get('feedback'), 'true')
                    self.assertEqual(xml.get('one_page'), 'true')
                    self.assertEqual(xml.get('hide_side_menu'), 'false')
                    self.assertEqual(xml.get('submit_button'), 'true')
                    self.assertEqual(xml.get('store'), 'session')
                    self.assertEqual(xml.get('time_limit'), '7')
                elif name == 'disabled':
                    self.assertEqual(xml.get('feedback'), 'false')
                    self.assertEqual(xml.get('one_page'), 'false')
                    self.assertEqual(xml.get('hide_side_menu'), 'true')
                    self.assertEqual(xml.get('submit_button'), 'false')
                    self.assertEqual(xml.get('store'), 'local')
                    self.assertEqual(xml.get('time_limit'), '0')
                self.assertEqual(spec['questions'][1]['comparison'], 'string')
                if expected['startPage']:
                    self.assertIn('inert', page.ids['question1'].attrs)
                else:
                    self.assertNotIn('inert', page.ids['question1'].attrs)


if __name__ == '__main__':
    import unittest
    unittest.main()
