#!/usr/bin/env python3
# ------------------------------------------------------------------------------
#     WebQuiz | Native quiz-reference validation and MathML regressions
# ------------------------------------------------------------------------------
#     Copyright (C) Andrew Mathas, University of Sydney
#     Distributed under the GNU General Public License (GPL), version 3 or later.
#     https://www.gnu.org/licenses/
#     This file is part of the WebQuiz system.
#     <Andrew.Mathas@sydney.edu.au>
# ------------------------------------------------------------------------------
"""Reference captions retain mathematics; navigation uses validated source IDs."""
from latex_support import LatexTestCase, diagnostic_text
from test_latex_constructs import Page


class LatexReferenceTests(LatexTestCase):
    def test_forward_math_captions_links_and_numeric_source_ids(self):
        self.write_document('math-references', r'''
\renewcommand\thequestion{\Roman{question}}
\newcommand\Target{+0002}
\begin{question}
\dref{d:math} \dref*{d:math}
\dref[Explicit button]{d:math} \dref*[Explicit link]{d:math}
\qref{q:later} \qref*{q:later}
\Qref{\Target}\Qref*{\Target}
\answer{one}
\end{question}
\begin{discussion}[A $x^2$][Full $x^2$]\label{d:math}Lesson.\end{discussion}
\begin{question}\label{q:later}Later.\answer{two}\end{question}
''', preamble=r'\usepackage{hyperref}')
        printed = self.compile('pdflatex', 'math-references')
        self.assertEqual(printed.returncode, 0, printed.stdout + printed.stderr)
        result = self.convert('math-references', draft=False, retain_xml=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        xml = self.read_xml('math-references')
        fragment = xml.find('question/text').text
        self.assertEqual(fragment.count('<msup>'), 2, fragment)
        html = (self.directory/'math-references.html').read_text()
        page = Page(html)
        discussion = [node for node in page.nodes if node.attrs.get('onclick','').startswith('gotoSourceQuestion(-1)')]
        self.assertEqual(len(discussion), 4)
        self.assertIn('x', discussion[0].text)
        for node in discussion:
            self.assertFalse([child for child in node.walk() if child is not node and child.tag == 'a'])
        targets = [node.attrs['onclick'] for node in page.nodes if 'onclick' in node.attrs]
        self.assertIn('gotoSourceQuestion(2);', targets)
        self.assertIn('gotoSourceQuestion(2);return false;', targets)
        self.assertIn('gotoQuestion(2);', targets)
        self.assertIn('gotoQuestion(2);return false;', targets)
        self.assertNotIn('gotoQuestion(+0002)', html)
        self.assertNotIn('gotoSourceQuestion(II)', html)
        final_log=next(self.directory.glob('.webquiz-build-*/math-references.log')).read_text()
        self.assertNotIn('Reference `', final_log)
        self.assertTrue(any(node.text == 'II' and node.attrs.get('onclick','').startswith('gotoSourceQuestion(2)') for node in page.nodes))

    def test_draft_forward_refs_are_valid_and_do_not_emit_zero_targets(self):
        self.write_document('draft-forward', r'''
\begin{discussion}Read \qref{q:later} or \Qref{1}.\end{discussion}
\begin{question}\label{q:later}Later.\answer{x}\end{question}''')
        result = self.convert('draft-forward', draft=True, retain_xml=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        html = (self.directory/'draft-forward.html').read_text()
        self.assertNotIn('gotoSourceQuestion(0)', html)
        self.assertIn('gotoQuestion(1);', html)
        final_log=next(self.directory.glob('.webquiz-build-*/draft-forward.log')).read_text()
        self.assertIn('undefined', final_log)

    def test_missing_named_refs_fail_without_replacing_working_quizzes(self):
        for number, command in enumerate((r'\qref{missing-question}', r'\dref*{missing-discussion}')):
            for draft in (False, True):
                name = 'missing-' + str(number) + str(int(draft))
                self.write_document(name, r'\begin{question}' + command + r'\answer{x}\end{question}')
                output = self.directory/(name+'.html');output.write_text('Working old quiz')
                result = self.convert(name, draft=draft)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('Undefinedquizreference', diagnostic_text(result.stdout+result.stderr))
                self.assertEqual(output.read_text(), 'Working old quiz')

    def test_removed_labels_are_not_rescued_by_a_stale_auxiliary_file(self):
        self.write_document('stale-label', r'''\begin{question}
\label{q:gone}\qref{q:gone}\answer{x}\end{question}''')
        for _ in range(2):
            result=self.compile('pdflatex','stale-label')
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        source=self.directory/'stale-label.tex'
        source.write_text(source.read_text().replace(r'\label{q:gone}',''))
        result=self.compile('pdflatex','stale-label')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('Undefinedquizreference',diagnostic_text(result.stdout+result.stderr))

    def test_numbered_reference_syntax_is_validated_in_print_and_web(self):
        for number, target in enumerate(('abc','0','-1','1.5','1+1','')):
            with self.subTest(target=target):
                name='bad-target-'+str(number)
                self.write_document(name,r'\begin{question}\Qref{' + target + r'}\answer{x}\end{question}')
                result=self.compile('pdflatex',name)
                self.assertNotEqual(result.returncode,0,result.stdout)
                self.assertIn('Qreftargetmustbeapositiveinteger',diagnostic_text(result.stdout+result.stderr))
        result=self.convert('bad-target-0')
        self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('Qreftargetmustbeapositiveinteger',diagnostic_text(result.stdout+result.stderr))

    def test_numbered_bounds_are_checked_after_all_questions_and_capture_macro_values(self):
        self.write_document('valid-bounds', r'''\newcommand\Target{2}
\begin{discussion}\Qref{\Target}\def\Target{999}\end{discussion}
\begin{question}First.\answer{one}\end{question}
\begin{question}Second.\answer{two}\end{question}''')
        result=self.compile('pdflatex','valid-bounds')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        for number,target in enumerate(('3','999999999999999999999999999999')):
            name='out-of-range-'+str(number)
            self.write_document(name,r'\begin{question}\Qref{' + target + r'}\answer{x}\end{question}')
            result=self.compile('pdflatex',name)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('doesnotidentifyaquestion',diagnostic_text(result.stdout+result.stderr))
            self.assertNotIn('Number too big',result.stdout+result.stderr)
        result=self.convert('out-of-range-0',draft=False)
        self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('doesnotidentifyaquestion',diagnostic_text(result.stdout+result.stderr))


if __name__=='__main__':
    import unittest
    unittest.main()
