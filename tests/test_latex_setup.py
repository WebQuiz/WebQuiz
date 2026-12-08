"""Preamble settings share class validation and reach native and browser quizzes."""
import json
import sys

from latex_support import LatexTestCase, ROOT
from specifications import read_specifications

BODY = r'\begin{question}One.\answer{1}\end{question}'


class LatexSetupTests(LatexTestCase):
    def test_source_order_and_included_settings_override_class_values(self):
        (self.directory / 'course-settings.tex').write_text(
            r'\WebQuizSetup{feedback,onepage,randomquestions,store=SESSIONSTORAGE,time=12}')
        self.write_document('settings', BODY,
            options='12pt,nofeedback,separatepages,randomparts,store=local',
            preamble=r'''\input{course-settings}
\WebQuizSetup{time=7,feedback=false}
\typeout{SETUP-FEEDBACK=\WebQuizSettings{feedback value}}
\typeout{SETUP-PAGES=\WebQuizSettings{onepage value}}
\typeout{SETUP-QUESTIONS=\WebQuizSettings{shufflequestions value}}
\typeout{SETUP-PARTS=\WebQuizSettings{shuffleparts value}}
\typeout{SETUP-STORE=\WebQuizSettings{store}}
\typeout{SETUP-TIME=\WebQuizSettings{time}}
\makeatletter\typeout{SETUP-FONTSIZE=\f@size}\makeatother''')
        result = self.compile('pdflatex', 'settings')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for key, value in dict(FEEDBACK='false', PAGES='true', QUESTIONS='true',
                               PARTS='false', STORE='session', TIME='7', FONTSIZE='12').items():
            self.assertIn('SETUP-' + key + '=' + value, result.stdout)

    def test_class_and_setup_produce_equivalent_quiz_settings(self):
        options = ('feedback=false,onepage,randomparts,store=session,time=9,'
                   'layout=reading,answerwidth=25,checkon=change,menustyle=drawer,showprogress=false')
        self.write_document('class-settings', BODY, options=options)
        self.write_document('setup-settings', BODY, preamble=r'\WebQuizSetup{' + options + '}')
        for name in ('class-settings', 'setup-settings'):
            result = self.convert(name, retain_xml=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        attributes = [{key: value for key, value in self.read_xml(name).attrib.items() if key != 'src'}
                      for name in ('class-settings', 'setup-settings')]
        self.assertEqual(*attributes)
        left, right = (self.read_spec(name) for name in ('class-settings', 'setup-settings'))
        for key in ('feedback', 'onePage', 'shuffleQuestions', 'shuffleParts', 'store', 'timeLimit',
                    'checkOn', 'menuStyle', 'showProgress'):
            self.assertEqual(left[key], right[key], key)

    def test_unknown_invalid_and_body_settings_fail_without_replacing_html(self):
        for setup in ('onepaeg', '12pt', 'feedback=perhaps', 'store=sesion', 'markingmode=other'):
            with self.subTest(setup=setup):
                self.write_document('invalid-setup', BODY, preamble=r'\WebQuizSetup{' + setup + '}')
                result = self.compile('pdflatex', 'invalid-setup')
                self.assertNotEqual(result.returncode, 0, result.stdout)
        self.write_document('late-setup', r'\WebQuizSetup{onepage}' + BODY)
        old = self.directory / 'late-setup.html'
        old.write_text('working quiz')
        result = self.convert('late-setup')
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn('preamble', result.stdout + result.stderr)
        self.assertEqual(old.read_text(), 'working quiz')

    def test_setup_loads_tikz_before_its_libraries_and_generates_a_diagram(self):
        self.write_document('setup-tikz', r'''\begin{question}
\begin{tikzpicture}\draw[-{Stealth}] (0,0)--(1,1);\end{tikzpicture}
\answer{1}\end{question}''',
            preamble=r'\WebQuizSetup{tikz}\usetikzlibrary{arrows.meta}')
        native = self.compile('pdflatex', 'setup-tikz')
        self.assertEqual(native.returncode, 0, native.stdout + native.stderr)
        converted = self.convert('setup-tikz', draft=False)
        self.assertEqual(converted.returncode, 0, converted.stdout + converted.stderr)
        images = list((self.directory / 'setup-tikz').glob('*.svg'))
        self.assertTrue(images)
        self.assertTrue(all('<svg' in image.read_text() for image in images))

    def test_grade_setup_routes_the_private_answer_key_outside_the_web_directory(self):
        web, api = self.directory / 'public', self.directory / 'private'
        self.write_document('private-setup', BODY, preamble=(
            r'\WebQuizSetup{markingmode=grade,markingapi={/record},'
            + 'webdirectory={' + web.as_posix() + '},apidirectory={' + api.as_posix() + '}}'))
        result = self.convert('private-setup')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        public = read_specifications(web / 'private-setup/wq-private-setup.js')
        private = json.loads((api / 'private-setup.json').read_text())
        self.assertEqual(public['markingMode'], 'grade')
        self.assertEqual(public['questions'][1], {'type': 'input'})
        self.assertEqual(private['questions'][0]['answer'], '1')
        self.assertFalse(list(web.rglob('*.json')))

    def test_command_line_overrides_setup_and_setup_overrides_rc(self):
        self.write_document('priority', BODY, preamble=r'\WebQuizSetup{language=french,theme=blue,layout=reading,webdirectory=document-web}')
        result = self.convert('priority', extra_settings='theme = fresh\nlayout = wide\nweb-directory = rc-web\n')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        page = self.directory / 'document-web/priority.html'
        self.assertIn('<html lang="fr"', page.read_text())
        self.assertIn('webquiz-blue.css', page.read_text())
        self.assertIn('data-webquiz-layout="reading"', page.read_text())
        result = self.run_command([sys.executable, str(ROOT / 'webquiz/webquiz.py'), '-qq', '-d',
            '--latex', '--rcfile', str(self.directory / 'webquizrc'),
            '--web-directory', 'command-web', 'priority.tex'])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        page = self.directory / 'command-web/priority.html'
        self.assertIn('<html lang="fr"', page.read_text())
        self.assertIn('webquiz-blue.css', page.read_text())
        self.assertIn('data-webquiz-layout="reading"', page.read_text())
