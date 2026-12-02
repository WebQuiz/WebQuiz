"""Manual option labels expose valid choices without changing surrounding text."""
import re
import shutil
from xml.etree import ElementTree

from latex_support import LatexTestCase, ROOT


class ManualOptionLabelTests(LatexTestCase):
    def test_each_class_choice_has_the_same_values_in_its_manual_label(self):
        source = (ROOT / 'latex/webquiz.cls').read_text().split(r'\newcommand\WebQuizSettings', 1)[0]
        manual = (ROOT / 'doc/webquiz.tex').read_text()
        for key in re.findall(r'^\s+(\w+)/\.is choice,', source, re.MULTILINE):
            with self.subTest(key=key):
                choices = set(re.findall(r'^\s+' + re.escape(key) + r'/(\w+)/\.style',
                                         source, re.MULTILINE))
                label = re.search(r'\\item\[' + re.escape(key) + r'=([^]]+)\]', manual)
                self.assertIsNotNone(label, key)
                self.assertEqual(set(label[1].split(',')), choices)

    def test_rendered_values_have_a_distinct_colour_and_body_colour_is_preserved(self):
        self.assertTrue(shutil.which('pdftohtml'), 'Manual-label colour checks require Poppler pdftohtml')
        (self.directory / 'labels.tex').write_text(r'''\documentclass{article}
\hfuzz=5pt
\input{webquiz-ini.code}
\input{webquiz-doc.code}
\usepackage{hyperref}
\begin{document}
\begin{description}[font=\WebQuizOptionLabel]
\item[checkon=button,change] BodyScopeSentinel.
\item[language=\emph{lang}] Language body.
\item[feedback, nofeedback=true,false] Boolean body.
\item[answerwidth] Plain option body.
\end{description}
\begin{description}
\item[GeneralLabelSentinel] FinalScopeSentinel.
\end{description}
\end{document}
''')
        result = self.compile('pdflatex', 'labels')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn('Overfull', self.log('labels'))
        result = self.run_command(['pdftohtml', '-xml', '-stdout', '-hidden', 'labels.pdf'])
        self.assertEqual(result.returncode, 0, result.stderr)
        document = ElementTree.fromstring(result.stdout)
        colours = {font.get('id'): font.get('color') for font in document.findall('.//fontspec')}
        texts = [(''.join(text.itertext()).strip(), colours[text.get('font')])
                 for text in document.findall('.//text')]
        def colour(text):
            return next(value for contents, value in texts if contents == text)
        self.assertNotEqual(colour('checkon'), colour('= button, change'))
        self.assertEqual(colour('checkon'), colour('answerwidth'))
        self.assertEqual(colour('checkon'), colour('GeneralLabelSentinel'))
        self.assertEqual(colour('= button, change'), colour('lang'))
        self.assertEqual(colour('BodyScopeSentinel.'), '#000000')
        self.assertEqual(colour('FinalScopeSentinel.'), '#000000')
