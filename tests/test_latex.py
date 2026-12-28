#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    WebQuiz | Native syntax, compatibility and conversion regression tests
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL),
    version 3 or later. https://www.gnu.org/licenses/

    This file is part of the WebQuiz system.
    <andrew.mathas@gmail.com>
------------------------------------------------------------------------------

The typed catalogue stores expected print/HTML outcomes. Small syntax cases
are Python raw strings; standalone TeX reproductions live in fixtures/latex.
All engine runs use the checkout in isolated temporary directories.
"""
import json
from html import unescape
from html.parser import HTMLParser
import os
from pathlib import Path
import re
import shutil
import sys
import unittest

from latex_cases import CASES, FIXTURE_DIRECTORY
from specifications import read_specifications
from latex_support import ROOT, LatexTestCase, normalise, first_tex_error, diagnostic_text


class LatexTests(LatexTestCase):

    def install_case(self, case):
        if case.fixture is not None:
            self.install_source(FIXTURE_DIRECTORY / case.fixture)
        else:
            self.write_document(case.name, case.body, options=case.options,
                                preamble=case.preamble)

    def check_printable(self, case, engine):
        self.install_case(case)
        result = self.compile(engine, case.name)
        log = self.log(case.name)
        detail = result.stdout[-4000:] + result.stderr[-1000:]
        self.assert_checkout_used(case.name)
        if case.printable_error is not None:
            self.assertNotEqual(result.returncode, 0, 'Invalid quiz compiled successfully')
            self.assertTrue(first_tex_error(log).startswith('! Package webquiz Error:'), detail)
            self.assertIn(diagnostic_text(case.printable_error), diagnostic_text(first_tex_error(log)), detail)
        else:
            self.assertEqual(result.returncode, 0, detail)
            self.assertEqual(first_tex_error(log), '', detail)
            extension = '.pdf' if engine == 'pdflatex' else '.dvi'
            self.assertTrue((self.directory / (case.name + extension)).is_file())

    def check_conversion(self, case):
        self.install_case(case)
        result = self.convert(case.name)
        output = normalise(result.stdout + result.stderr)
        if case.html_error is not None:
            self.assertNotEqual(result.returncode, 0, 'Invalid quiz was accepted for HTML generation')
            # A different compiler failure must not satisfy a negative test.
            self.assertIn(diagnostic_text(case.html_error), diagnostic_text(output), result.stdout + result.stderr)
            self.assertFalse((self.directory / (case.name + '.html')).exists(),
                             'A rejected quiz must not publish HTML')
            self.assertFalse(list((self.directory / case.name).glob('wq-*.js')),
                             'A rejected quiz must not publish answer data')
        else:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((self.directory / (case.name + '.html')).is_file())
            self.read_spec(case.name)

    def write_valid_quiz(self):
        (self.directory / 'valid.tex').write_text(r'''\documentclass[time=0,language=english]{webquiz}
\title{A valid quiz}
\begin{document}
\begin{question}
What is the capital of Australia? \answer{Canberra}
\whenRight Correct. \whenWrong Try again.
\end{question}
\begin{question}
Choose the even numbers.
\begin{choice}[multiple]
\correct 2 \feedback Two is even.
\incorrect 3 \feedback Three is odd.
\correct 4 \feedback Four is even.
\end{choice}
\end{question}
\end{document}
''', encoding='utf-8')

    def test_cli_marking_settings_override_native_document_options_and_rc(self):
        for index, class_options in enumerate((
                'markingmode=grade,markingapi={/document},webdirectory={document-web},apidirectory={document-api}',
                'marking mode=grade,marking api={/document},web directory={document-web},api directory={document-api}')):
            with self.subTest(class_options=class_options):
                name = 'mode-options-' + str(index)
                (self.directory / (name + '.tex')).write_text(
                    r'\documentclass[' + class_options + r']{webquiz}'
                    r'\title{Marking precedence}\begin{document}'
                    r'\begin{question}Write oui.\answer{oui}\end{question}'
                    r'\end{document}')
                rcfile = self.directory / 'webquizrc'
                rcfile.write_text('language = english\nwebquiz-url = /WebQuiz\n'
                                 'marking-mode = grade\nmarking-api = /rc\n'
                                 'web-directory = rc-web\napi-directory = rc-api\n'
                                 'results-directory = server-results\n')
                original = rcfile.read_bytes()
                result = self.run_command([sys.executable, str(ROOT/'webquiz/webquiz.py'),
                    '-qq', '-d', '--latex', '--rcfile', str(rcfile), '--marking-mode', 'store',
                    '--marking-api', '/cli', '--web-directory', 'cli-web',
                    '--api-directory', 'cli-api', name+'.tex'])
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                public = self.directory / 'cli-web'
                self.assertTrue((public / (name+'.html')).is_file())
                data = read_specifications(public / name / ('wq-'+name+'.js'))
                self.assertEqual(data['markingMode'], 'store')
                self.assertEqual(data['markingApi'], '/cli')
                self.assertEqual(data['questions'][1]['answer'], 'oui')
                private = json.loads((self.directory/'cli-api'/(name+'.json')).read_text())
                self.assertEqual(private['marking_mode'], 'store')
                self.assertNotIn('results_directory', private)
                self.assertEqual(rcfile.read_bytes(), original)
                for directory in ('document-web', 'document-api', 'rc-web', 'rc-api'):
                    self.assertFalse((self.directory/directory).exists())

    def test_marking_mode_rejects_invalid_values_and_retired_options(self):
        for index, option in enumerate(('markingmode=unknown', 'markingmode',
                                         'marking mode=unknown', 'marking mode',
                                         'external marking', 'externalmarking',
                                         'externally marked', 'externallymarked')):
            with self.subTest(option=option):
                name = 'invalid-mode-' + str(index)
                (self.directory / (name + '.tex')).write_text(
                    r'\documentclass[' + option + r']{webquiz}'
                    r'\begin{document}Invalid mode.\end{document}')
                result = self.compile('pdflatex', name)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                message = first_tex_error(self.log(name))
                if option.startswith(('external', 'externally')):
                    self.assertIn('external marking option is retired', message)
                else:
                    self.assertIn('Invalid marking mode', message)

    def test_valid_quiz_compiles_with_both_engines(self):
        self.write_valid_quiz()
        for engine in ('latex', 'pdflatex'):
            with self.subTest(engine=engine):
                result = self.compile(engine, 'valid')
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(first_tex_error(self.log('valid')), '')
                self.assert_checkout_used('valid')

    def test_valid_quiz_converts_with_feedback_and_multiple_correct_choices(self):
        self.write_valid_quiz()
        result = self.convert('valid')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        spec = read_specifications(self.directory / 'valid/wq-valid.js')
        self.assertEqual(len(spec['questions']), 3)
        self.assertEqual(spec['questions'][1]['answer'], 'Canberra')
        self.assertIn('Correct.', spec['questions'][1]['feedback']['q1true'])
        self.assertEqual(spec['questions'][2]['answer'], [0, 2])
        self.assertIn('Two is even.', spec['questions'][2]['feedback']['q2feedback0'])
        self.assertIn('Four is even.', spec['questions'][2]['feedback']['q2feedback0'])

    def test_random_modes_alias_and_significant_comparison_reach_the_runtime(self):
        cases = [('randomised', True, True), ('randomquestions', True, False),
                 ('randomparts', False, True), ('randomorder', True, False),
                 ('fixedorder', False, True)]
        for index, (option, questions, parts) in enumerate(cases):
            with self.subTest(option=option):
                name = 'shuffle' + str(index)
                (self.directory / (name + '.tex')).write_text(
                    r'\documentclass[' + option + r']{webquiz}\title{Shuffle test}'
                    r'\begin{document}\begin{question}Pick B.'
                    r'\begin{choice}[columns=2]\incorrect A\feedback No.'
                    r'\correct B\feedback Yes.\end{choice}\end{question}'
                    r'\begin{question}Compute.\answer[significant]{0.300}'
                    r'\end{question}\end{document}')
                result = self.convert(name, extra_settings=
                    'shuffle-questions=true\nshuffle-parts=true\n')
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                spec = read_specifications(self.directory / name / ('wq-' + name + '.js'))
                self.assertIs(spec['shuffleQuestions'], questions)
                self.assertIs(spec['shuffleParts'], parts)
                self.assertEqual(spec['questions'][1]['columns'], 2)
                self.assertEqual(spec['questions'][2]['comparison'], 'significant')
                self.assertIn('mathjs', (self.directory / (name + '.html')).read_text())

    def test_arabic_interface_keeps_question_and_feedback_math_ltr(self):
        (self.directory / 'arabic.tex').write_text(
            r'\documentclass[language=arabic]{webquiz}\title{Arabic interface}'
            r'\begin{document}\begin{question}Compute $1+2$.'
            r'\answer[significant]{3.00}\whenRight Correct: $1+2=3$.'
            r'\end{question}\begin{question}Text.\answer{hello}'
            r'\end{question}\end{document}')
        result = self.convert('arabic')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        html = (self.directory / 'arabic.html').read_text()
        self.assertIn('<html lang="ar" dir="rtl" ', html)
        self.assertRegex(html, r'aria-label="[^"]+" dir="ltr"')
        self.assertRegex(html, r'aria-label="[^"]+" dir="auto"')
        self.assertIn('<math dir="ltr"', html)
        spec = read_specifications(self.directory / 'arabic/wq-arabic.js')
        self.assertIn('<math dir="ltr"', spec['questions'][1]['feedback']['q1true'])

    def test_quizindex_urls_increment_once(self):
        (self.directory / 'index-numbering.tex').write_text(
            r'\documentclass{webquiz}\title{Index}\begin{document}'
            r'\begin{quizindex}\quiz{One}\quiz{Two}\end{quizindex}\end{document}')
        result = self.convert('index-numbering')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        html = (self.directory / 'index-numbering.html').read_text()
        self.assertIn('href="quiz1.html"', html)
        self.assertIn('href="quiz2.html"', html)
        self.assertNotIn('href="quiz4.html"', html)

    def test_printed_numeric_references_need_no_numeric_labels_or_tikz(self):
        self.install_source(ROOT / 'doc/examples/discussion-Qref.tex')
        for _ in range(2):
            result = self.compile('pdflatex', 'discussion-Qref')
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        log = self.log('discussion-Qref')
        self.assertNotRegex(log, r'Reference .* undefined')
        self.assertNotIn('tikz.sty', log)

    def test_tikz_class_option_supports_libraries_in_the_preamble(self):
        (self.directory / 'tikz-preamble.tex').write_text(
            r'\documentclass[tikz]{webquiz}\usetikzlibrary{arrows.meta}'
            r'\title{TikZ preamble}\begin{document}\begin{question}'
            r'\begin{tikzpicture}\draw[-{Latex}] (0,0)--(1,0);\end{tikzpicture}'
            r'\answer{arrow}\end{question}\end{document}')
        result = self.compile('pdflatex', 'tikz-preamble')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.convert('tikz-preamble')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(list((self.directory / 'tikz-preamble').glob('*.svg')))

    def test_online_manual_tikz_graphics_print_and_convert_with_feedback(self):
        # Five generated TikZ diagrams need extra time with eight busy workers.
        self.command_timeout = 120
        self.install_source(ROOT / 'doc/webquiz-online-manual.tex')
        result = self.compile('pdflatex', 'webquiz-online-manual')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_checkout_used('webquiz-online-manual')
        self.assertIn('pgfsys-pdftex.def', self.log('webquiz-online-manual'))
        self.assertNotIn('pst-plot', self.log('webquiz-online-manual'))
        result = self.convert('webquiz-online-manual', draft=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        spec = read_specifications(self.directory / 'webquiz-online-manual/wq-webquiz-online-manual.js')
        questions = spec['questions'][1:]
        self.assertEqual([q['answer'] for q in questions], [2, [1, 3, 4], 1, '10'])
        html = (self.directory / 'webquiz-online-manual.html').read_text()
        # The two question drawings are in HTML; the three alternative ellipse
        # drawings are deferred feedback and must also be copied to resources.
        feedback = '\n'.join(value for q in questions for value in q.get('feedback', {}).values())
        def images(fragment):
            return set(re.findall(r"""src=["']([^"']+[.]svg)["']""", fragment))
        self.assertEqual(len(images(html)), 2)
        self.assertEqual(len(images(feedback)), 3)
        for source in images(html) | images(feedback):
            svg = self.directory / unescape(source)
            self.assertTrue(svg.is_file(), source)
            self.assertIn('<svg', svg.read_text())

    def test_display_as_image_attributes_and_group_scope(self):
        (self.directory / 'image-scope.tex').write_text(r'''\documentclass{webquiz}
\usepackage[version=4]{mhchem}
\begin{document}
\begin{question}
Before: \ce{H2O}.
\begingroup
\DisplayAsImage[style="vertical-align: middle;" class="chemistry"]{ce}
Styled: \ce{N2 + 3H2 <=> 2NH3}.
\DisplayAsImage[style="color: red;"]{ce}
Reconfigured: \ce{H2O}.
\begingroup
\DisplayAsImage[style="color: blue;"]{ce}
Inner: \ce{H2O}.
\endgroup
Outer: \ce{H2O}.
\endgroup
After: \ce{H2O}.
\begingroup
\DisplayAsImage{ce}
Default: \ce{H2O}.
\endgroup
\answer{ammonia}
\end{question}
\end{document}
''', encoding='utf-8')
        result = self.convert('image-scope', draft=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        html = (self.directory / 'image-scope.html').read_text(encoding='utf-8')
        class Images(HTMLParser):
            def __init__(self):
                super().__init__()
                self.images = []
            def handle_starttag(self, tag, attributes):
                if tag == 'img':
                    self.images.append(dict(attributes))
        parser = Images()
        parser.feed(html)
        self.assertEqual(len(parser.images), 5)
        styled, reconfigured, inner, outer, default = parser.images
        self.assertEqual(reconfigured['style'], 'color: red;')
        self.assertEqual(inner['style'], 'color: blue;')
        self.assertEqual(outer['style'], 'color: red;')
        self.assertEqual(styled['style'], 'vertical-align: middle;')
        self.assertEqual(styled['class'], 'chemistry')
        self.assertEqual(styled['alt'], '')
        self.assertNotIn('style', default)
        self.assertNotIn('style=', styled['alt'])
        for image in parser.images:
            svg = self.directory / image['src']
            self.assertEqual(svg.suffix, '.svg')
            self.assertGreater(svg.stat().st_size, 0)
        self.assertIn('mhchem-ce', html.split('Before:', 1)[1].split('Styled:', 1)[0])
        self.assertIn('mhchem-ce', html.split('After:', 1)[1].split('Default:', 1)[0])

    def test_source_paths_keep_assets_beside_the_html(self):
        destination = self.directory / 'questions with spaces'
        destination.mkdir()
        (destination / 'lesson.tex').write_text(
            r'\documentclass{webquiz}\begin{document}\begin{question}'
            r'Write oui.\answer{oui}\end{question}\end{document}', encoding='utf-8')
        result = self.convert('questions with spaces/lesson')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((destination / 'lesson.html').is_file())
        self.assertTrue((destination / 'lesson/wq-lesson.js').is_file())
        self.assertFalse((destination / 'lesson.html.orig').exists())

    def test_url_percent_escapes_and_plain_question_discussion_links(self):
        for name in ('montypython', 'discussion-ref', 'discussion-Qref'):
            with self.subTest(example=name):
                self.install_source(ROOT / 'doc/examples' / (name + '.tex'))
                result = self.convert(name, draft=False)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                html = (self.directory / (name + '.html')).read_text(encoding='utf-8')
                if name == 'montypython':
                    self.assertIn("film_Monty%20Python's%20The%20Meaning", unescape(html))
                elif name == 'discussion-ref':
                    self.assertEqual(html.count('onClick="gotoSourceQuestion(1);'), 4)
                    self.assertEqual(html.count('onClick="gotoSourceQuestion(-1);'), 4)
                    self.assertNotIn('gotoSourceQuestion(<', html)
                    self.assertIn('>First bit</span>', html)
                else:
                    self.assertEqual(html.count('onClick="gotoQuestion(1);'), 4)
                    self.assertIn('onClick="gotoSourceQuestion(-1);"', html)
                if name != 'montypython':
                    class References(HTMLParser):
                        def handle_starttag(self, tag, attributes):
                            attrs = dict(attributes)
                            if attrs.get('onclick', '').startswith(('gotoSourceQuestion(', 'gotoQuestion(')):
                                if tag == 'a':
                                    self.outer.assertEqual(attrs.get('href'), '#')
                                    self.outer.assertIn('return false;', attrs['onclick'])
                                elif tag == 'span':
                                    self.outer.assertEqual(attrs.get('role'), 'button')
                                    self.outer.assertEqual(attrs.get('tabindex'), '0')
                    parser = References(); parser.outer = self; parser.feed(html)


    @unittest.skipUnless(all(shutil.which(tool) for tool in ('pst2pdf', 'dvips', 'gs', 'pdf2svg')),
                         'Optional PSTricks smoke test requires pst2pdf, dvips, gs and pdf2svg')
    def test_pst2pdf_example_builds_a_real_svg_in_a_clean_directory(self):
        from xml.etree import ElementTree
        self.install_source(ROOT / 'doc/examples/pst2pdf.tex')
        result = self.convert('pst2pdf')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        svg = self.directory / 'pst2pdf/pst2pdf-fig-1.svg'
        self.assertTrue(svg.is_file(), 'The chart was not generated')
        root = ElementTree.parse(svg).getroot()
        self.assertEqual(root.tag, '{http://www.w3.org/2000/svg}svg')
        self.assertGreater(len(list(root.iter())), 10, 'The chart is empty')
        html = (self.directory / 'pst2pdf.html').read_text(encoding='utf-8')
        match = re.search(r'data="(pst2pdf/image-[0-9a-f]{64}\.svg)"', html)
        self.assertIsNotNone(match, 'HTML must use the immutable diagram')
        self.assertEqual((self.directory / match[1]).read_bytes(), svg.read_bytes())
        spec = read_specifications(self.directory / 'pst2pdf/wq-pst2pdf.js')
        self.assertEqual(spec['questions'][1]['answer'], 1)

    def test_release_date_formats_are_safe_with_prerelease_versions(self):
        # The ini date must become a numeric LaTeX file date, even when the
        # readable release date has spaces and the version contains a dash.
        self.env['TEXINPUTS'] = str(self.directory) + os.pathsep + self.env['TEXINPUTS']
        ini = (ROOT / 'latex/webquiz.ini').read_text(encoding='utf-8')
        (self.directory / 'date.tex').write_text(r'''\documentclass{webquiz}
\typeout{WEBQUIZ-RELEASE-DATE=\WebQuizReleaseDate}
\begin{document}Date test.\end{document}
''', encoding='utf-8')
        for date, numeric in [('17 June 2025 CEST', '2025/06/17'),
                              ('3 January 2025 UTC', '2025/01/03'),
                              ('2025-06-17', '2025/06/17')]:
            with self.subTest(date=date):
                custom = re.sub(r'(?m)^release date\s*=.*$', 'release date = ' + date, ini)
                custom = re.sub(r'(?m)^version\s*=.*$', 'version = 6.0.0-r1', custom)
                (self.directory / 'webquiz.ini').write_text(custom, encoding='utf-8')
                result = self.compile('pdflatex', 'date')
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('WEBQUIZ-RELEASE-DATE=' + numeric, self.log('date'))


# Each case/engine remains separately visible in unittest output and failures.
def add_case_tests():
    for case in CASES:
        for engine in case.engines:
            def check(self, case=case, engine=engine):
                if engine == 'webquiz':
                    self.check_conversion(case)
                else:
                    self.check_printable(case, engine)
            check.__doc__ = f'{case.name} ({engine})'
            setattr(LatexTests, 'test_' + engine + '_' + case.name.replace('-', '_'), check)


add_case_tests()

if __name__ == '__main__':
    unittest.main()
