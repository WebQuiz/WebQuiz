#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    WebQuiz | Discussion heading XML and HTML fragment regressions
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL),
    version 3 or later. https://www.gnu.org/licenses/

    This file is part of the WebQuiz system.
    <Andrew.Mathas@sydney.edu.au>
------------------------------------------------------------------------------
"""
from html.parser import HTMLParser
import io
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
from webquiz_xml import ReadWebQuizXmlFile


class Fragment(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.elements = []
        self.words = []
        self.feed(html)

    def handle_starttag(self, tag, attributes):
        self.elements.append((tag, dict(attributes)))

    def handle_data(self, data):
        self.words.append(data)


class HeadingXmlTests(unittest.TestCase):
    def read(self, short, heading, *, before='', following=True):
        source = '<webquiz>' + before + '<discussion><short_heading>' + short + \
            '</short_heading><heading>' + heading + '</heading>' + \
            '<text><![CDATA[First body <em>retained</em>.]]></text></discussion>'
        if following:
            source += '<discussion><short_heading>Plain menu</short_heading>' \
                      '<heading>Plain heading</heading><text>Second body.</text></discussion>'
        source += '</webquiz>'
        return ReadWebQuizXmlFile(io.StringIO(source), SimpleNamespace(settings={}, debugging=False))

    def test_nested_mathml_and_formatting_keep_their_structure_and_attributes(self):
        formula = ('<math xmlns="http://www.w3.org/1998/Math/MathML" display="inline" dir="rtl">'
                   '<msup><mi>x</mi><mn>2</mn></msup><mspace width="1em"/></math>')
        quiz = self.read('Power ' + formula,
                         '<span class="topic" title="A &quot;quote&quot; &amp; a &lt; b">'
                         'Café &amp; <em>powers</em></span> ' + formula)
        discussion = quiz.discussion_list[0]
        for value in (discussion.short_heading, discussion.heading):
            fragment = ElementTree.fromstring('<fragment>' + value + '</fragment>')
            math = fragment.find('.//{http://www.w3.org/1998/Math/MathML}math')
            self.assertIsNotNone(math)
            self.assertEqual(math.get('dir'), 'rtl')
            power = math.find('{http://www.w3.org/1998/Math/MathML}msup')
            self.assertIsNotNone(power)
            self.assertEqual([child.text for child in power], ['x', '2'])
            self.assertEqual(math.find('{http://www.w3.org/1998/Math/MathML}mspace').get('width'), '1em')
        span = Fragment(discussion.heading).elements[0]
        self.assertEqual(span, ('span', {'class': 'topic', 'title': 'A "quote" & a < b'}))
        self.assertIn('<em>powers</em>', discussion.heading)
        self.assertEqual(discussion.text, 'First body <em>retained</em>.')
        self.assertEqual(quiz.discussion_list[1].heading, 'Plain heading')
        self.assertEqual(quiz.discussion_list[1].short_heading, 'Plain menu')
        self.assertEqual(quiz.discussion_list[1].text, 'Second body.')

    def test_escaped_xml_text_stays_text_in_the_published_html_fragment(self):
        quiz = self.read('A &amp; B', 'Use &lt;literal&gt; &amp; &quot;quotes&quot;: 2 &lt; 3.')
        self.assertEqual(quiz.discussion_list[0].short_heading, 'A &amp; B')
        value = quiz.discussion_list[0].heading
        fragment = Fragment(value)
        self.assertEqual(fragment.elements, [])
        self.assertEqual(''.join(fragment.words), 'Use <literal> & "quotes": 2 < 3.')

    def test_legacy_cdata_html_and_mixed_xml_text_are_not_double_escaped(self):
        quiz = self.read('<![CDATA[<b>Legacy menu</b>]]>',
                         'A &amp; <![CDATA[<em>legacy &amp; café</em>]]> &lt;literal&gt;')
        self.assertEqual(quiz.discussion_list[0].short_heading, '<b>Legacy menu</b>')
        value = quiz.discussion_list[0].heading
        self.assertEqual(value, 'A &amp; <em>legacy &amp; café</em> &lt;literal&gt;')
        fragment = Fragment(value)
        self.assertEqual(fragment.elements, [('em', {})])
        self.assertEqual(''.join(fragment.words), 'A & legacy & café <literal>')

    def test_cdata_inside_xml_markup_is_literal_text_not_legacy_html(self):
        quiz = self.read('Menu', '<math xmlns="http://www.w3.org/1998/Math/MathML">'
                         '<mtext><![CDATA[x<y & z]]></mtext></math>')
        value = quiz.discussion_list[0].heading
        math = ElementTree.fromstring(value)
        self.assertEqual(math.find('{http://www.w3.org/1998/Math/MathML}mtext').text,
                         'x<y & z')
        self.assertEqual([tag for tag, attributes in Fragment(value).elements],
                         ['math', 'mtext'])

    def test_void_html_elements_do_not_add_closing_breaks_or_lose_attributes(self):
        quiz = self.read('Menu', 'Line one<br/>Line two<img src="figure.svg" alt="x &amp; y"/>')
        value = quiz.discussion_list[0].heading
        self.assertNotIn('</br>', value)
        self.assertNotIn('</img>', value)
        fragment = Fragment(value)
        self.assertEqual(fragment.elements,
                         [('br', {}), ('img', {'src': 'figure.svg', 'alt': 'x & y'})])
        self.assertEqual(''.join(fragment.words), 'Line oneLine two')

    def test_rtl_deferred_headings_preserve_authored_math_direction(self):
        from test_encoding import EncodingTests
        producer = EncodingTests()
        script = producer.generate([], discussions=[
            '<math dir="rtl"><mi>x</mi></math>', '<math><mi>y</mi></math>'],
            language_name='arabic')
        headings = producer.decode(script)['discussions']
        self.assertEqual(Fragment(headings[1]).elements[0][1]['dir'], 'rtl')
        self.assertEqual(Fragment(headings[2]).elements[0][1]['dir'], 'ltr')

    def test_heading_capture_does_not_change_other_metadata_or_run_nested_quiz_handlers(self):
        quiz = self.read('Menu', '<span class="topic"><title>Inner title</title> Heading</span>',
                         before='<title>Outer <em>plain</em> title &amp; value</title>'
                                '<unit_name url="/course" quizzes_url="/quizzes">'
                                'An <b>ordinary</b> unit</unit_name>')
        self.assertEqual(quiz.title, 'Outer plain title & value')
        self.assertEqual(quiz.unit_name, 'An ordinary unit')
        self.assertEqual(quiz.unit_url, '/course')
        self.assertIn('<title>Inner title</title>', quiz.discussion_list[0].heading)
        self.assertEqual(quiz.discussion_list[1].heading, 'Plain heading')


if __name__ == '__main__':
    unittest.main()
