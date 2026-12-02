"""External-marking quizzes must publish controls without their answer key."""
from contextlib import chdir, redirect_stdout
import io
import json
import os
from pathlib import Path
import re
import shutil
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
from specifications import read_specifications, encode_specifications

XML = '''<webquiz marking_mode="grade" marking_api="/mark" submit_button="false"
feedback="true"><title>Assessment</title>
<question><text>Write the password.</text>
<answer comparison="string" prompt="true"><text>secret-model-école</text></answer>
<when type="right"><text>secret-right-feedback</text></when>
<when type="wrong"><text>secret-wrong-feedback</text></when></question>
<question><text>Choose one.</text><choice type="single" columns="2">
<item correct="false" symbol="a"><text>First</text></item><feedback><text>secret-first</text></feedback>
<item correct="true" symbol="b"><text>Second</text></item><feedback><text>secret-second</text></feedback>
</choice></question>
<question><text>Choose several.</text><choice type="multiple" columns="1">
<item correct="true" symbol="a"><text>First</text></item>
<item correct="false" symbol="b"><text>Second</text></item>
<item correct="true" symbol="c"><text>Third</text></item>
</choice></question></webquiz>'''


def decode(path):
    return read_specifications(path)


class ExternalGenerationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='webquiz-external-generation-')
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.metadata = webquiz_util.MetaData(ROOT / 'latex/webquiz.ini')
        self.options = SimpleNamespace(write_web_page=webquiz_layout.write_web_page,
            talk=lambda message: None, draft=True, engine='latex', shell_escape=False,
            make4ht_options='', debugging=False)
        self.settings = settings()

    def build(self, source=XML):
        Path('quiz.xml').write_text(source, encoding='utf-8')
        return webquiz_makequiz.MakeWebQuiz('quiz', 'quiz.xml', self.options,
                                           self.settings, self.metadata)

    def public_outputs(self):
        return {str(path.relative_to(self.directory)): path.read_bytes()
                for path in [self.directory / 'quiz.html', *sorted((self.directory / 'quiz').glob('*'))]
                if path.is_file()}

    def test_browser_files_omit_answers_feedback_and_model_length(self):
        with chdir(self.directory):
            maker = self.build()
            specs = decode(Path('quiz/wq-quiz.js'))
            self.assertIs(specs['externalMarking'], True)
            self.assertEqual(specs['markingMode'], 'grade')
            self.assertIs(specs['startPage'], True)
            self.assertIs(specs['feedback'], False)
            self.assertRegex(specs['quizVersion'], r'\A[0-9a-f]{64}\Z')
            self.assertEqual(specs['questions'], [None, {'type': 'input'},
                {'type': 'single', 'choices': 2, 'columns': 2},
                {'type': 'multiple', 'choices': 3, 'columns': 1}])
            html = Path('quiz.html').read_text()
            for secret in ('secret-model', 'secret-right', 'secret-wrong', 'secret-first', 'secret-second'):
                self.assertNotIn(secret, html)
                self.assertNotIn(secret, json.dumps(specs))
            self.assertIn('size="20"', html)
            self.assertNotIn('checkAnswer(', html)
            self.assertNotIn('mathjs', html)
            self.assertNotIn('marking-key', html)
            key = json.loads(maker.answer_key_path.read_text())
            self.assertEqual(key['format'], 'webquiz-marking')
            self.assertEqual(key['quiz_version'], specs['quizVersion'])
            self.assertEqual(key['marking_mode'], 'grade')
            self.assertEqual(key['questions'], [
                {'type': 'input', 'answer': 'secret-model-école', 'comparison': 'string'},
                {'type': 'single', 'answer': 1, 'choices': 2},
                {'type': 'multiple', 'answer': [0, 2], 'choices': 3}])
            self.assertEqual(maker.answer_key_path.parent.stat().st_mode & 0o777, 0o700)
            for path in Path('.webquiz-private').glob('*.json'):
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertFalse(list(Path('quiz').glob('*.json')))

    def test_key_versions_survive_rebuilds_and_are_not_answer_hashes(self):
        with chdir(self.directory):
            first = self.build()
            first_key = first.answer_key_path.read_bytes()
            first_version = decode(Path('quiz/wq-quiz.js'))['quizVersion']
            self.build()
            second_version = decode(Path('quiz/wq-quiz.js'))['quizVersion']
            self.assertNotEqual(first_version, second_version)
            self.assertEqual(Path('.webquiz-private/quiz-' + first_version + '.json').read_bytes(), first_key)

    def test_switching_an_existing_browser_marked_quiz_requires_clean_assets(self):
        with chdir(self.directory), redirect_stdout(io.StringIO()) as output:
            self.build(XML.replace('marking_mode="grade"', 'marking_mode="store"').replace('marking_api="/mark"', 'marking_api=""'))
            public = self.public_outputs()
            with self.assertRaises(SystemExit):
                self.build()
            self.assertIn('clean public quiz directory', output.getvalue())
            self.assertEqual(self.public_outputs(), public)
            self.assertFalse(Path('.webquiz-private').exists())

    def test_unknown_or_leaking_previous_data_is_not_silently_left_public(self):
        # A recognised encrypted browser file is still answer-bearing; an
        # unrecognised file must fail closed as well.
        for previous in ('unrecognised old answer data',
                         encode_specifications({'questions': [None,
                             {'type': 'input', 'answer': 'secret'}]})):
            with self.subTest(previous=previous[:30]), chdir(self.directory), \
                    redirect_stdout(io.StringIO()) as output:
                Path('quiz').mkdir(exist_ok=True)
                Path('quiz/wq-old.js').write_text(previous)
                with self.assertRaises(SystemExit):
                    self.build()
                self.assertIn('clean public quiz directory', output.getvalue())
                self.assertEqual(Path('quiz/wq-old.js').read_text(), previous)
                self.assertFalse(Path('quiz.html').exists())

    def test_missing_marking_endpoint_fails_without_publication(self):
        with chdir(self.directory), redirect_stdout(io.StringIO()) as output:
            with self.assertRaises(SystemExit):
                self.build(XML.replace('marking_api="/mark"', 'marking_api=""'))
            self.assertIn('markingmode=grade requires a markingapi URL', output.getvalue())
            self.assertFalse(Path('quiz.html').exists())
            self.assertFalse(Path('.webquiz-private').exists())

    def test_answer_key_cannot_be_written_inside_public_quiz_assets(self):
        with chdir(self.directory), redirect_stdout(io.StringIO()) as output:
            self.settings.settings['api_directory']['value'] = 'quiz/keys'
            with self.assertRaises(SystemExit):
                self.build()
            self.assertIn('outside the public quiz directory', output.getvalue())
            self.assertFalse(Path('quiz.html').exists())
            self.assertFalse(Path('quiz/keys').exists())

    def test_publicly_readable_key_locations_fail_before_switching_html(self):
        with chdir(self.directory):
            self.build()
            html = Path('quiz.html').read_bytes()
            for path, mode, diagnostic in [
                    (Path('.webquiz-private'), 0o755, 'API directory'),
                    (Path('.webquiz-private/quiz.json'), 0o644, 'API configuration')]:
                with self.subTest(path=path):
                    original_mode = path.stat().st_mode & 0o777
                    try:
                        path.chmod(mode)
                        with self.assertRaisesRegex(OSError, diagnostic):
                            self.build()
                        self.assertEqual(Path('quiz.html').read_bytes(), html)
                    finally:
                        path.chmod(original_mode)

    def test_symlink_to_public_asset_directory_is_rejected_for_keys(self):
        with chdir(self.directory), redirect_stdout(io.StringIO()) as output:
            Path('quiz').mkdir()
            Path('keys').symlink_to('quiz', target_is_directory=True)
            self.settings.settings['api_directory']['value'] = 'keys'
            with self.assertRaises(SystemExit):
                self.build()
            self.assertIn('outside the public quiz directory', output.getvalue())
            self.assertFalse(Path('quiz.html').exists())

    def test_formatter_failure_preserves_previous_key_and_public_quiz(self):
        with chdir(self.directory):
            self.build()
            public = self.public_outputs()
            keys = {path: path.read_bytes() for path in Path('.webquiz-private').glob('*.json')}
            def fail(maker):
                raise ValueError('formatter failed')
            self.options.write_web_page = fail
            with self.assertRaisesRegex(ValueError, 'formatter failed'):
                self.build(XML.replace('secret-model-école', 'another-secret'))
            self.assertEqual(self.public_outputs(), public)
            self.assertEqual({path: path.read_bytes() for path in Path('.webquiz-private').glob('*.json')}, keys)

    def test_failed_html_switch_restores_stable_key_and_public_alias(self):
        with chdir(self.directory):
            self.build()
            previous_key = Path('.webquiz-private/quiz.json').read_bytes()
            previous_html = Path('quiz.html').read_bytes()
            previous_public = Path('quiz/wq-quiz.js').read_bytes()
            replace = webquiz_makequiz.os.replace
            def fail_html(source, target):
                if Path(target) == Path('quiz.html'):
                    raise OSError('HTML switch failed')
                return replace(source, target)
            with patch.object(webquiz_makequiz.os, 'replace', side_effect=fail_html), \
                    self.assertRaisesRegex(OSError, 'HTML switch failed'):
                self.build(XML.replace('secret-model-école', 'another-secret'))
            self.assertEqual(Path('.webquiz-private/quiz.json').read_bytes(), previous_key)
            self.assertEqual(Path('quiz/wq-quiz.js').read_bytes(), previous_public)
            self.assertEqual(Path('quiz.html').read_bytes(), previous_html)

    def test_feedback_only_diagrams_are_not_published(self):
        with chdir(self.directory):
            Path('secret-feedback.svg').write_text('<svg>secret-answer-diagram</svg>')
            source = XML.replace('secret-right-feedback',
                '<![CDATA[<object data="secret-feedback.svg"></object>]]>')
            self.build(source)
            self.assertFalse(list(Path('quiz').glob('image-*')))
            self.assertNotIn('secret-feedback', Path('quiz.html').read_text())

    def test_external_debugging_fails_and_removes_private_compiler_workspace(self):
        with chdir(self.directory), redirect_stdout(io.StringIO()) as output:
            self.options.debugging = True
            def compiler(command):
                build = Path(command[command.index('--build-dir') + 1])
                (build / 'quiz.html').write_text(XML)
                return subprocess.CompletedProcess(command, 0)
            self.options.run = compiler
            Path('quiz.tex').write_text('Author source')
            with self.assertRaises(SystemExit):
                webquiz_makequiz.MakeWebQuiz('quiz', 'quiz.tex', self.options,
                                            self.settings, self.metadata)
            self.assertIn('cannot be combined with debugging', output.getvalue())
            self.assertFalse(Path('quiz.html.orig').exists())
            self.assertFalse(Path('quiz.html').exists())
            self.assertFalse(list(Path('.').glob('.webquiz-build-*')))

    def test_numeric_models_need_no_browser_math_library(self):
        with chdir(self.directory):
            self.build(XML.replace('comparison="string"', 'comparison="number"')
                          .replace('secret-model-école', 'sqrt(9)'))
            self.assertNotIn('mathjs', Path('quiz.html').read_text())
            self.assertEqual(json.loads(Path('.webquiz-private/quiz.json').read_text())
                             ['questions'][0]['answer'], 'sqrt(9)')

    def test_oversized_private_key_is_rejected_before_publication(self):
        with chdir(self.directory), redirect_stdout(io.StringIO()) as output:
            self.build()
            public = self.public_outputs()
            keys = {path: path.read_bytes() for path in Path('.webquiz-private').glob('*.json')}
            question = ('<question><text>Question.</text><answer comparison="string" '
                        'prompt="true"><text>' + 'X' * 65536 + '</text></answer></question>')
            source = ('<webquiz marking_mode="grade" marking_api="/mark">'
                      '<title>Large assessment</title>' + question * 17 + '</webquiz>')
            with self.assertRaises(SystemExit):
                self.build(source)
            self.assertIn('API configuration exceeds the 1 MiB limit', output.getvalue())
            self.assertEqual(self.public_outputs(), public)
            self.assertEqual({path: path.read_bytes() for path in Path('.webquiz-private').glob('*.json')}, keys)

    def test_long_utf8_quiz_name_has_clear_error_before_file_publication(self):
        with chdir(self.directory), redirect_stdout(io.StringIO()) as output:
            name = 'é' * 90  # Valid source basename, too long once the key version is added.
            Path(name + '.xml').write_text(XML)
            with self.assertRaises(SystemExit):
                webquiz_makequiz.MakeWebQuiz(name, name + '.xml', self.options,
                                            self.settings, self.metadata)
            self.assertIn('Quiz name is too long for a versioned API configuration filename', output.getvalue())
            self.assertFalse(Path(name + '.html').exists())
            self.assertFalse(Path('.webquiz-private').exists())

    @unittest.skipUnless(shutil.which('make4ht'), 'TeX4ht is required')
    def test_real_latex_external_marking_option_generates_matching_private_key(self):
        with chdir(self.directory):
            Path('quiz.tex').write_text(r'''\documentclass[markingmode=grade,
markingapi={/mark},randomised,nosubmit,feedback]{webquiz}
\title{Assessment}\begin{document}
\begin{question}Compute.\answer[significant]{0.300}
\whenRight SecretFeedback123\end{question}
\begin{question}Choose.\begin{choice}\incorrect Alpha\correct Beta\end{choice}
\end{question}\end{document}''')
            rc = self.directory / 'webquizrc'
            rc.write_text('language=english\nwebquiz-url=/WebQuiz\n')
            env = dict(os.environ, TEXINPUTS=str(ROOT / 'latex') + os.pathsep,
                       PYTHONDONTWRITEBYTECODE='1')
            result = subprocess.run([sys.executable, str(ROOT / 'webquiz/webquiz.py'),
                '-qq', '-d', '--latex', '--rcfile', str(rc), 'quiz.tex'],
                env=env, text=True, capture_output=True, timeout=90)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            specs = decode(Path('quiz/wq-quiz.js'))
            self.assertIs(specs['externalMarking'], True)
            self.assertEqual(specs['markingMode'], 'grade')
            self.assertIs(specs['startPage'], True)
            self.assertIs(specs['shuffleParts'], True)
            self.assertIs(specs['shuffleQuestions'], True)
            key = json.loads(Path('.webquiz-private/quiz.json').read_text())
            self.assertEqual(key['quiz_version'], specs['quizVersion'])
            self.assertEqual(key['marking_mode'], 'grade')
            self.assertEqual(key['questions'][0]['answer'], '0.300')
            self.assertEqual(key['questions'][1]['answer'], 1)
            self.assertNotIn('SecretFeedback123', Path('quiz.html').read_text())
            self.assertNotIn('mathjs', Path('quiz.html').read_text())
            self.assertFalse(list(Path('.').glob('.webquiz-build-*')))


if __name__ == '__main__':
    unittest.main()
