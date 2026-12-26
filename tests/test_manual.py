"""The manual build uses checkout files and accepts its Unicode listings."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
import io

from tools import webquiz_build as docs

ROOT = Path(__file__).resolve().parents[1]


class ManualTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('latexmk') and shutil.which('pdflatex'), 'TeX is required')
    def test_failed_main_manual_build_retains_previous_working_pdf(self):
        with tempfile.TemporaryDirectory(prefix='webquiz-manual-failure-test-') as temporary:
            root = Path(temporary)
            doc = root / 'doc'
            doc.mkdir()
            (root / 'latex').mkdir()
            source = doc / 'webquiz.tex'
            source.write_text(r'\documentclass{article}\begin{document}Original manual.\end{document}')
            with redirect_stdout(io.StringIO()):
                docs.build_pdf(root)
            old = {suffix: (doc / ('webquiz' + suffix)).read_bytes() for suffix in ('.pdf', '.log', '.fls')}
            source.write_text(r'\documentclass{article}\begin{document}New first page.\newpage'
                              r'\UndefinedReplacementCommand\end{document}')
            with redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError):
                docs.build_pdf(root)
            for suffix, contents in old.items():
                self.assertEqual((doc / ('webquiz' + suffix)).read_bytes(), contents)
            self.assertFalse(list(doc.glob('.webquiz-pdf-*')))

    def test_pdf_build_uses_checkout_and_preserves_caller_search_paths(self):
        missing = [tool for tool in ('latexmk', 'pdflatex', 'kpsewhich') if not shutil.which(tool)]
        self.assertFalse(missing, 'Manual build tests require ' + ', '.join(missing))
        with tempfile.TemporaryDirectory(prefix='webquiz-manual-test-') as temporary:
            project = Path(temporary) / 'checkout with spaces'
            doc = project / 'doc'
            doc.mkdir(parents=True)
            (doc / 'examples').mkdir()
            shutil.copytree(ROOT / 'latex', project / 'latex')
            shutil.copytree(ROOT / 'tools', project / 'tools', ignore=shutil.ignore_patterns('__pycache__'))
            # makedoc is a compatibility wrapper around setup.py docs, so its
            # isolated checkout must contain that entry point too.
            shutil.copy2(ROOT / 'setup.py', project / 'setup.py')
            for name in ('makedoc', '.latexmkrc'):
                shutil.copy2(ROOT / 'doc' / name, doc / name)
            shutil.copy2(ROOT / 'doc/examples/french.tex', doc / 'examples/french.tex')
            (doc / 'header-test.usage').write_text(
                '# Copyright (C) Header sentinel\n# GNU General Public License\n'
                '# WebQuizBodyStart\nusage: header-test\n# WebQuizBodyEnd\n')
            old = Path(temporary) / 'older installation'
            old.mkdir()
            (old / 'webquiz-doc.code.tex').write_text(r'\errmessage{Wrong WebQuiz installation}')
            (old / 'caller-only.tex').write_text('Caller search paths still work.')
            (doc / 'webquiz.tex').write_text(r'''\documentclass{article}
\input{webquiz-ini.code}
\input{webquiz-doc.code}
\usepackage{hyperref}
\begin{document}
\input{caller-only}
\InputLatexCode{french}
\InputBashCode{header-test.usage}
\lstinputlisting[style=bashcode,language={},rangeprefix={\#\ },linerange={WebQuizBodyStart-WebQuizBodyEnd},includerangemarker=false]{webquiz-english.lang}
\end{document}
''', encoding='utf-8')
            env = dict(os.environ, TEXINPUTS=str(old) + ':', CDPATH=str(project),
                       TEXMFVAR=str(Path(temporary) / 'texmf-var'),
                       TEXMFCONFIG=str(Path(temporary) / 'texmf-config'),
                       VARTEXFONTS=str(Path(temporary) / 'fonts'))
            # Exercise latexmkrc directly before the wrapper's explicit environment.
            commands = [(['latexmk', '-pdf', '-interaction=nonstopmode', '-halt-on-error',
                          '-recorder', 'webquiz.tex'], doc),
                        ([sys.executable, str(doc / 'makedoc'), '--pdf'], Path(temporary))]
            for command, cwd in commands:
                with self.subTest(command=command[0]):
                    result = subprocess.run(command, cwd=cwd, env=env, text=True, errors='replace',
                                            capture_output=True, timeout=60)
                    self.assertEqual(result.returncode, 0, result.stdout[-4000:] + result.stderr[-2000:])
                    self.assertTrue((doc / 'webquiz.pdf').is_file())
                    inputs = {Path(line[6:]).resolve() for line in
                              (doc / 'webquiz.fls').read_text(errors='replace').splitlines()
                              if line.startswith('INPUT ')}
                    for name in ('webquiz-ini.code.tex', 'webquiz-doc.code.tex', 'webquiz.ini'):
                        self.assertIn((project / 'latex' / name).resolve(), inputs)
                    self.assertIn((old / 'caller-only.tex').resolve(), inputs)
                    self.assertNotIn((old / 'webquiz-doc.code.tex').resolve(), inputs)
                    self.assertNotIn('! ', (doc / 'webquiz.log').read_text(errors='replace'))
                    if shutil.which('pdftotext'):
                        rendered = subprocess.run(['pdftotext', '-layout', str(doc / 'webquiz.pdf'), '-'],
                                                  text=True, capture_output=True, timeout=15)
                        self.assertEqual(rendered.returncode, 0, rendered.stderr)
                        self.assertIn('Quiz Français', rendered.stdout)
                        self.assertIn('usage: header-test', rendered.stdout)
                        self.assertIn('html_lang', rendered.stdout)
                        self.assertNotRegex(rendered.stdout, r'(?m)^\s*[%#]\s*$')
                        for hidden in ('Header sentinel', 'GNU General Public License',
                                       'WebQuizBodyStart', 'WebQuizBodyEnd'):
                            self.assertNotIn(hidden, rendered.stdout)
                    # Force the wrapper to run TeX as well, rather than accepting
                    # latexmk's cached output from the direct invocation.
                    (doc / 'webquiz.pdf').unlink()


if __name__ == '__main__':
    unittest.main()
