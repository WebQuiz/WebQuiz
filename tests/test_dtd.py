"""Validate the bundled XML vocabulary against hand-written and TeX4ht quizzes."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DTD = ROOT / 'webquiz/webquiz.dtd'

MINIMAL = '''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE webquiz>
<webquiz><title><text>A small quiz</text></title>
<question><text><![CDATA[What is <em>one</em> plus one?]]></text>
<answer comparison="integer" prompt="true"><text>2</text></answer>
<when type="right"><text>Correct.</text></when>
<when type="wrong"><text>Try again.</text></when>
</question></webquiz>'''


class DtdTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('xmllint'):
            raise RuntimeError('DTD regression tests require xmllint (libxml2)')

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='webquiz-dtd-test-')
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)

    def validate(self, xml):
        source = self.directory / 'quiz.xml'
        source.write_text(xml, encoding='utf-8')
        return subprocess.run(['xmllint', '--nonet', '--noout', '--dtdvalid', str(DTD), str(source)],
                              capture_output=True, text=True, timeout=15)

    def test_dtd_is_self_contained_and_accepts_cdata_quiz_text(self):
        result = self.validate(MINIMAL)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_invalid_webquiz_structure_and_attributes_are_rejected(self):
        invalid = {
            'unknown root setting': MINIMAL.replace('<webquiz>', '<webquiz marking_ap="/mark">'),
            'retired private marking attribute': MINIMAL.replace('<webquiz>', '<webquiz external_marking="true">'),
            'invalid marking mode': MINIMAL.replace('<webquiz>', '<webquiz marking_mode="maybe">'),
            'invalid submit boolean': MINIMAL.replace('<webquiz>', '<webquiz submit_button="yes">'),
            'missing comparison': MINIMAL.replace(' comparison="integer"', ''),
            'invalid feedback kind': MINIMAL.replace('type="right"', 'type="maybe"'),
            'feedback inside choice item': MINIMAL.replace(
                '<answer comparison="integer" prompt="true"><text>2</text></answer>',
                '<choice type="single" columns="1"><item correct="true" symbol="a">'
                '<text>2</text><feedback><text>Yes.</text></feedback></item></choice>'),
        }
        for issue, xml in invalid.items():
            with self.subTest(issue=issue):
                result = self.validate(xml)
                self.assertNotEqual(result.returncode, 0, issue + ' passed DTD validation')
                self.assertNotIn('Could not parse DTD', result.stderr, result.stderr)

    def convert_and_validate(self, latex):
        missing = [tool for tool in ('make4ht', 'kpsewhich') if not shutil.which(tool)]
        if missing:
            self.fail('DTD integration tests require ' + ', '.join(missing))
        source = self.directory / 'quiz.tex'
        source.write_text(latex, encoding='utf-8')
        env = dict(os.environ,
                   TEXINPUTS=str(ROOT / 'latex') + os.pathsep + os.environ.get('TEXINPUTS', '') + os.pathsep,
                   TEXMFVAR=str(self.directory / 'texmf-var'),
                   TEXMFCONFIG=str(self.directory / 'texmf-config'),
                   VARTEXFONTS=str(self.directory / 'fonts'))
        result = subprocess.run(['make4ht', '--config', 'webquiz.cfg', '--mode', 'draft', source.name],
                                cwd=self.directory, env=env, text=True, errors='replace',
                                capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        log = source.with_suffix('.log').read_text(encoding='utf-8', errors='replace')
        self.assertNotRegex(log, r'(?m)^! ', log[-4000:])
        # TeX4ht currently emits this XML vocabulary with an .html suffix.
        generated = source.with_suffix('.html').read_text(encoding='utf-8')
        self.assertIn('<webquiz ', generated)
        result = self.validate(generated)
        self.assertEqual(result.returncode, 0, result.stderr + '\n' + generated)
        return generated

    def test_generated_questions_discussions_feedback_and_math_metadata(self):
        generated = self.convert_and_validate(r'''\documentclass[language=french,randomised,submit,
  time=30,store=session,hidesidemenu,onepage,theme=darkblue]{webquiz}
\title{Symboles $\frac{x^2+1}{\sqrt{x}}$}
\UnitCode{Math101}\UnitName{Algèbre}\UnitURL{/math101}
\Department{Mathématiques}\Institution{Université}
\begin{document}
\begin{discussion}[Début][Calculer $x^2$]
Lisez les instructions.
\end{discussion}
\begin{question}
Choisissez.\begin{choice}[multiple,columns=2]
\correct $2$\feedback Oui.
\incorrect $3$\feedback Non.
\correct $4$
\end{choice}
Une remarque après les choix.

Encore une remarque.
\end{question}
\begin{question}
Calculer $1/3$.\answer[significant]{0.333}
Après la réponse.\whenRight Bien.\whenWrong Réessayez.
\end{question}
\begin{discussion}[Fin]C'est fini.\end{discussion}
\end{document}
''')
        self.assertIn("shuffle_parts='true'", generated)
        self.assertIn("marking_api='DeFaUlT'", generated)
        self.assertIn('<math ', generated)
        self.assertIn('<feedback>', generated)

    def test_generated_quiz_index_and_its_anchors(self):
        generated = self.convert_and_validate(r'''\documentclass[language=french]{webquiz}
\title{Index des quiz}
\begin{document}
\begin{quizindex}
\quiz[algebre.html]{Algèbre}
\quiz*[geometrie.html]{Géométrie $x^2$}
\end{quizindex}
\end{document}
''')
        self.assertIn('<index_item ', generated)
        self.assertIn("prompt='false'", generated)
        self.assertIn('<a ', generated)


if __name__ == '__main__':
    unittest.main()
