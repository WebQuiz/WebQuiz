#!/usr/bin/env python3
"""Check MathML token output before and after documentation and drawing content.

Copyright (C) Andrew Mathas, University of Sydney.
Distributed under the GNU General Public License, version 3 or later.
This file is part of the WebQuiz system.
"""
from pathlib import Path
import shutil
import unittest

from latex_support import LatexTestCase, ROOT
from tools.webquiz_pages import Resources


class MathmlTests(LatexTestCase):
    def check_tokens(self, name, middle='', preamble='', options=''):
        self.write_document(name, r'''\begin{discussion}[Mathematics]
Before: $x+1$.
''' + middle + r'''
After: $y+2$.
\end{discussion}
\begin{question}Compute $z+3$.\answer[integer]{4}
\whenRight $1+3=4$.\whenWrong $z=1$.
\end{question}''', preamble=preamble, options=options)
        result = self.convert(name, retain_xml=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        html = (self.directory / (name + '.html')).read_text(encoding='utf-8')
        spec = self.read_spec(name)
        fragments = [html, *spec['questions'][1]['feedback'].values()]
        try:
            for fragment in fragments:
                Resources().feed(fragment)
        except ValueError as error:
            # Retain native compiler evidence when testing another TeX distribution.
            destination = ROOT / 'build/manual-diagnostics' / name
            destination.mkdir(parents=True, exist_ok=True)
            for path in self.directory.rglob('*'):
                if path.is_file() and path.suffix in ('.xml', '.html', '.log', '.lg', '.dvi', '.4ct'):
                    target = destination / path.relative_to(self.directory)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, target)
            support = destination / 'tex4ht-support'
            support.mkdir(exist_ok=True)
            for name in ('tex4ht.sty', 'html-mml.4ht', 'mathml.4ht', 'svg-option.4ht',
                         'pgf.4ht', 'pgfsys-tex4ht.def', 'graphics.4ht'):
                result = self.run_command(['kpsewhich', name])
                source = Path(result.stdout.strip())
                if result.returncode == 0 and source.is_file():
                    shutil.copyfile(source, support / name)
            self.fail(str(error) + '\n' + fragment[:7000])
        self.assertIn('<mi', html)
        self.assertIn('<mn', html)
        self.assertIn('<mo', html)

    def test_plain_mathematics(self):
        self.check_tokens('plain-mathml')

    def test_mathematics_after_documentation_listings(self):
        self.check_tokens('listing-mathml', r'''Inline code: \LaTeXCode|\answer[number]{2}|.
Before the listing: $u+5$.
\begin{latexcode}
\documentclass{webquiz}
\begin{question}Compute $x+1$.\answer[integer]{2}\end{question}
\end{latexcode}''', preamble=r'''\input{webquiz-doc.code.tex}
\newcommand\WebQuiz{WebQuiz\xspace}''')

    def test_mathematics_after_a_tikz_picture(self):
        self.check_tokens('picture-mathml', r'''\begin{tikzpicture}
\draw (0,0) circle (1);
\end{tikzpicture}
Between pictures: $w+4$.
\begin{tikzpicture}\draw (0,0) rectangle (1,1);\end{tikzpicture}''',
                          preamble=r'\usepackage{tikz}', options='tikz')

    def test_mathematics_after_display_as_image(self):
        self.check_tokens('command-picture-mathml', r'''\DisplayAsImage{boxedword}
\boxedword{Demo}''', preamble=r'\newcommand\boxedword[1]{\textbf{#1}}')

    def test_older_image_closing_configuration_is_repaired(self):
        self.check_tokens('old-image-mathml', r'''\begin{tikzpicture}
\draw (0,0) circle (1);\end{tikzpicture}''', options='tikz', preamble=r'''
\usepackage{tikz}
\makeatletter
\ExplSyntaxOn
\cs_new_protected:Npn \WQ@oldImageMathClass {
  \tl_replace_all:cnn {a:IMG} {\PauseMathClass} {}
  \tl_replace_all:cnn {b:IMG} {\PauseMathClass} {}
  \tl_put_right:cn {b:IMG} {\PauseMathClass}
  \tl_set:cn {c:IMG} {\EndPauseMathClass"~}
  \tl_replace_all:cnn {e:IMG} {\EndPauseMathClass} {}
}
\ExplSyntaxOff
\AtBeginDocument{\ifdefined\HCode
  \WQ@oldImageMathClass
  \WQ@fixPictureMathClass
  \WQ@fixPictureMathClass
\fi}
\makeatother''')
        html = (self.directory / 'old-image-mathml.html').read_text()
        self.assertNotIn(r'\special', html)


if __name__ == '__main__':
    unittest.main()
