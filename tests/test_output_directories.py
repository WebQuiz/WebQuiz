"""Public quiz resources and trusted API configuration publish separately."""
from contextlib import chdir, redirect_stdout
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
import webquiz_layout
import webquiz_makequiz
import webquiz_util
from test_review import settings
from specifications import read_specifications

XML = '''<webquiz {attributes}><title>Quiz école</title>
<question><text><![CDATA[Question <img src="drawing.svg"/>]]></text>
<answer comparison="string" prompt="true"><text>{answer}</text></answer></question>
<question><text>Choice?</text><choice type="single" columns="1">
<item correct="false" symbol="a"><text>No</text></item>
<item correct="true" symbol="b"><text>Yes</text></item>
</choice></question></webquiz>'''


def decode(path):
    return read_specifications(path)


class OutputDirectoryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='webquiz-output-')
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name).resolve()
        self.source = self.directory / 'authoring école'
        self.source.mkdir()
        (self.source / 'drawing.svg').write_text('<svg>source diagram</svg>')
        (self.source / 'quiz.css').write_text('/* author stylesheet */')
        self.web = self.directory / 'public quizzes'
        self.api = self.directory / 'private keys'
        self.metadata = webquiz_util.MetaData(ROOT / 'latex/webquiz.ini')
        self.settings = settings()
        self.settings.settings['web_directory']['value'] = '../public quizzes'
        self.settings.settings['api_directory']['value'] = '../private keys'
        self.options = SimpleNamespace(write_web_page=webquiz_layout.write_web_page,
            talk=lambda message: None, draft=True, engine='latex', shell_escape=False,
            make4ht_options='', debugging=False)

    def build(self, attributes='marking_api="/record"', answer='école'):
        Path('quiz.xml').write_text(XML.format(attributes=attributes, answer=answer), encoding='utf-8')
        return webquiz_makequiz.MakeWebQuiz('quiz', 'quiz.xml', self.options,
                                           self.settings, self.metadata)

    def test_store_routes_all_public_resources_and_private_schema_without_answers(self):
        with chdir(self.source):
            maker = self.build()
            page = (self.web / 'quiz.html').read_text()
            specs = decode(self.web / 'quiz/wq-quiz.js')
            config = json.loads((self.api / 'quiz.json').read_text())
            self.assertEqual(specs['markingMode'], 'store')
            self.assertEqual(specs['questions'][1]['answer'], 'école')
            self.assertEqual(config['format'], 'webquiz-marking')
            self.assertEqual(config['marking_mode'], 'store')
            self.assertEqual(config['quiz_version'], specs['quizVersion'])
            self.assertEqual(config['questions'], [{'type': 'input'}, {'type': 'single', 'choices': 2}])
            self.assertNotIn('results_directory', config)
            self.assertEqual((self.web / 'quiz/quiz.css').read_text(), '/* author stylesheet */')
            self.assertEqual(Path('quiz.css').read_text(), '/* author stylesheet */')
            image = re.search(r'src="(quiz/image-[a-f0-9]+\.svg)"', page)[1]
            self.assertEqual((self.web / image).read_text(), '<svg>source diagram</svg>')
            self.assertNotIn('public quizzes', page)
            self.assertNotIn('private keys', page)
            public_data = json.dumps(specs, ensure_ascii=False)
            self.assertNotIn('public quizzes', public_data)
            self.assertNotIn('private keys', public_data)
            for name in ('web_directory', 'api_directory', 'results_directory'):
                self.assertNotIn(name, specs)
            self.assertFalse(Path('quiz.html').exists())
            self.assertFalse(list(self.web.rglob('*.json')))
            self.assertEqual(maker.answer_key_path.resolve(), self.api / 'quiz.json')

    def test_grade_routes_answer_config_with_only_question_controls_in_public_spec(self):
        with chdir(self.source):
            self.build('marking_mode="grade" marking_api="/record"')
            specs = decode(self.web / 'quiz/wq-quiz.js')
            config = json.loads((self.api / 'quiz.json').read_text())
            self.assertEqual(config['marking_mode'], 'grade')
            self.assertEqual(config['questions'][0]['answer'], 'école')
            self.assertEqual(specs['questions'][1], {'type': 'input'})
            self.assertNotIn('école', json.dumps(specs))
            self.assertFalse((self.web / '.webquiz-private').exists())
            self.assertEqual(self.api.stat().st_mode & 0o777, 0o700)
            self.assertTrue(all(path.stat().st_mode & 0o777 == 0o600 for path in self.api.glob('*.json')))

    def test_no_api_self_study_rebuilds_use_fresh_keys_without_private_files(self):
        with chdir(self.source):
            self.build('')
            first = (self.web / 'quiz/wq-quiz.js').read_bytes()
            first_spec = decode(self.web / 'quiz/wq-quiz.js')
            self.build('')
            self.assertNotEqual((self.web / 'quiz/wq-quiz.js').read_bytes(), first)
            self.assertEqual(decode(self.web / 'quiz/wq-quiz.js'), first_spec)
            self.assertNotIn('quizVersion', decode(self.web / 'quiz/wq-quiz.js'))
            self.assertFalse(self.api.exists())

    def test_document_and_cli_directories_override_rc_with_source_relative_paths(self):
        with chdir(self.source):
            self.settings.cli_overrides = {'api_directory': '../CLI keys', 'marking_mode': 'store'}
            self.build('web_directory="../document web" api_directory="ignored" '
                       'marking_mode="grade" marking_api="/record"')
            public = self.directory / 'document web'
            api = self.directory / 'CLI keys'
            self.assertTrue((public / 'quiz.html').is_file())
            config = json.loads((api / 'quiz.json').read_text())
            self.assertEqual(config['marking_mode'], 'store')
            self.assertNotIn('results_directory', config)
            self.assertFalse((self.source / 'ignored').exists())
            self.assertFalse(self.web.exists())
            self.assertFalse(self.api.exists())

    def test_private_config_has_no_results_destination(self):
        with chdir(self.source):
            self.build('marking_api="/record"')
            config = json.loads((self.api / 'quiz.json').read_text())
            self.assertEqual(set(config), {'format', 'version', 'quiz', 'quiz_version',
                                           'marking_mode', 'questions'})

    def test_api_directory_must_be_outside_explicit_public_root(self):
        for path in ('../public quizzes', '../public quizzes/hidden', '../public quizzes/quiz/keys'):
            with self.subTest(path=path), chdir(self.source), redirect_stdout(io.StringIO()) as output:
                self.settings.settings['api_directory']['value'] = path
                with self.assertRaises(SystemExit):
                    self.build()
                self.assertIn('api-directory must be outside', output.getvalue())
                self.assertFalse(self.web.exists())

    def test_symlink_cannot_hide_api_directory_inside_public_root(self):
        with chdir(self.source), redirect_stdout(io.StringIO()) as output:
            self.web.mkdir()
            Path('keys').symlink_to(self.web, target_is_directory=True)
            self.settings.settings['api_directory']['value'] = 'keys'
            with self.assertRaises(SystemExit):
                self.build()
            self.assertIn('outside web-directory', output.getvalue())
            self.assertFalse((self.web / 'quiz.html').exists())

    def test_grade_migration_checks_actual_public_destination(self):
        with chdir(self.source), redirect_stdout(io.StringIO()) as output:
            self.build('')
            page = (self.web / 'quiz.html').read_bytes()
            with self.assertRaises(SystemExit):
                self.build('marking_mode="grade" marking_api="/record"')
            self.assertIn('../public quizzes/quiz/wq-', output.getvalue())
            self.assertEqual((self.web / 'quiz.html').read_bytes(), page)
            self.assertFalse(self.api.exists())

    def test_failed_html_switch_rolls_back_stable_files_across_output_roots(self):
        with chdir(self.source):
            self.build('marking_mode="grade" marking_api="/record"')
            html = (self.web / 'quiz.html').read_bytes()
            alias = (self.web / 'quiz/wq-quiz.js').read_bytes()
            config = (self.api / 'quiz.json').read_bytes()
            old_version = json.loads(config)['quiz_version']
            replace = webquiz_makequiz.os.replace
            def fail_html(source, target):
                if Path(target) == Path('../public quizzes/quiz.html'):
                    raise OSError('Cannot switch HTML')
                return replace(source, target)
            with patch.object(webquiz_makequiz.os, 'replace', side_effect=fail_html), \
                    self.assertRaisesRegex(OSError, 'Cannot switch HTML'):
                self.build('marking_mode="grade" marking_api="/record"', answer='changed')
            self.assertEqual((self.web / 'quiz.html').read_bytes(), html)
            self.assertEqual((self.web / 'quiz/wq-quiz.js').read_bytes(), alias)
            self.assertEqual((self.api / 'quiz.json').read_bytes(), config)
            self.assertEqual((self.api / ('quiz-' + old_version + '.json')).read_bytes(), config)
            self.assertFalse(list(self.directory.rglob('.*-backup-*')))

    def test_isolated_tex_build_keeps_author_source_pdf_and_publishes_only_to_web_root(self):
        with chdir(self.source):
            Path('quiz.tex').write_text('Author source')
            Path('quiz.pdf').write_bytes(b'Author PDF')
            def compiler(command):
                build = Path(command[command.index('--build-dir') + 1])
                self.assertTrue(build.resolve().is_relative_to(self.source))
                self.assertFalse(build.resolve().is_relative_to(self.web))
                (build / 'quiz.html').write_text(XML.format(attributes='', answer='école'))
                (build / 'drawing.svg').write_text('<svg>compiled drawing</svg>')
                return subprocess.CompletedProcess(command, 0)
            self.options.run = compiler
            webquiz_makequiz.MakeWebQuiz('quiz', 'quiz.tex', self.options, self.settings, self.metadata)
            self.assertTrue((self.web / 'quiz.html').is_file())
            self.assertEqual(Path('quiz.pdf').read_bytes(), b'Author PDF')
            self.assertEqual(Path('quiz.tex').read_text(), 'Author source')
            self.assertFalse(Path('quiz.html').exists())
            self.assertFalse(list(Path('.').glob('.webquiz-build-*')))

    def test_cli_output_roots_resolve_from_input_directory_not_invocation_directory(self):
        source = XML.format(attributes='marking_mode="store" marking_api="/class-record"', answer='école')
        (self.source / 'quiz.xml').write_text(source, encoding='utf-8')
        rc = self.directory / 'webquizrc'
        rc.write_text('webquiz-url=/WebQuiz\nweb-directory=ignored-web\n'
                      'api-directory=ignored-keys\nresults-directory=server-results\n')
        result = subprocess.run([sys.executable, str(ROOT / 'webquiz/webquiz.py'),
            '-qq', '--rcfile', str(rc), '--web-directory', '../CLI web',
            '--api-directory', '../CLI keys',
            '--marking-mode', 'grade', '--marking-api', '/CLI-record',
            str(self.source / 'quiz.xml')], cwd=self.directory,
            text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        spec = decode(self.directory / 'CLI web/quiz/wq-quiz.js')
        config = json.loads((self.directory / 'CLI keys/quiz.json').read_text())
        self.assertEqual(spec['markingMode'], 'grade')
        self.assertEqual(spec['markingApi'], '/CLI-record')
        self.assertNotIn('results_directory', config)
        self.assertEqual(config['questions'][0]['answer'], 'école')
        self.assertEqual((self.source / 'quiz.xml').read_text(), source)
        self.assertFalse((self.source / 'quiz.html').exists())
        self.assertFalse((self.directory / 'ignored-web').exists())
        self.assertFalse((self.directory / 'ignored-keys').exists())

    def test_quiz_index_is_published_beside_output_html(self):
        with chdir(self.source):
            def formatter(maker):
                maker.pending_outputs[Path('quizindex.js')] = b'index data'
                return webquiz_layout.write_web_page(maker)
            self.options.write_web_page = formatter
            self.build('')
            self.assertEqual((self.web / 'quizindex.js').read_bytes(), b'index data')
            self.assertFalse(Path('quizindex.js').exists())


if __name__ == '__main__':
    unittest.main()
