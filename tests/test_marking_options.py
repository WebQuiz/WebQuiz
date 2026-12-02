"""Settings migration, strict marking modes and CLI/document/config precedence."""
from contextlib import redirect_stdout
import importlib.util
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import warnings

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
from webquiz_config import read_settings_file, validate_marking_mode
from webquiz_xml import QuizHandler
SPEC = importlib.util.spec_from_file_location('marking_options_cli', ROOT / 'webquiz/webquiz.py')
cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cli)


def settings():
    return cli.WebQuizSettings(load_personal=False)


class MarkingOptionsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='webquiz-marking-options-')
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)

    def test_shared_rc_reader_does_not_load_conversion_or_run_tex(self):
        config = self.directory / 'webquizrc'
        config.write_text('marking-mode = grade\nmarking-api = "https://example.org/?a=b#c # literal" # comment\n'
                          'api-directory = "private #1"\n')
        code = r'''
import sys
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
with patch('subprocess.run', side_effect=AssertionError('TeX invoked')), patch('subprocess.check_output', side_effect=AssertionError('TeX invoked')):
    import webquiz_config
    assert webquiz_config.read_settings_file(sys.argv[2])['marking_mode'] == 'grade'
assert not any(name in sys.modules for name in ('webquiz','webquiz_xml','webquiz_makequiz'))
'''
        result = subprocess.run([sys.executable, '-c', code, str(ROOT / 'webquiz'), str(config)],
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(read_settings_file(config)['marking_api'], 'https://example.org/?a=b#c # literal')

    def test_retired_rc_settings_migrate_without_exposing_private_answers(self):
        config = self.directory / 'webquizrc'
        config.write_text('external-marking = true\nanswer-key-directory = "private keys"\n')
        with warnings.catch_warnings(record=True) as recorded:
            warnings.simplefilter('always')
            loaded = read_settings_file(config)
        self.assertEqual(loaded, {'marking_mode':'grade', 'api_directory':'private keys'})
        self.assertEqual(len(recorded), 2)
        config.write_text('external-marking = true\nmarking-mode = store\n')
        with self.assertRaisesRegex(ValueError, 'conflicting'):
            read_settings_file(config)

    def test_published_random_order_rc_setting_migrates_without_changing_parts(self):
        config = self.directory / 'webquizrc'
        for old, expected in (('TRUE', True), ('False', False)):
            with self.subTest(old=old):
                content = 'random-order = ' + old + '\nshuffle-parts = true\n'
                config.write_text(content)
                with warnings.catch_warnings(record=True) as recorded:
                    warnings.simplefilter('always')
                    loaded = read_settings_file(config)
                self.assertEqual(loaded, {'shuffle_questions':str(expected).lower(),
                                          'shuffle_parts':'true'})
                self.assertEqual(len(recorded), 1)
                self.assertIn('use shuffle-questions', str(recorded[0].message))
                with self.assertWarnsRegex(UserWarning, 'random-order is deprecated'):
                    instance = cli.WebQuizSettings(rcfile=config)
                self.assertIs(instance['shuffle_questions'], expected)
                self.assertIs(instance['shuffle_parts'], True)
                quiz = QuizHandler(instance)
                quiz.start_webquiz({})
                self.assertIs(quiz.shuffle_questions, expected)
                self.assertIs(quiz.shuffle_parts, True)
                self.assertEqual(config.read_text(), content)
                with redirect_stdout(io.StringIO()):
                    instance.list_settings('theme=blue')
                saved = read_settings_file(config)
                self.assertNotIn('random_order', saved)
                self.assertEqual(saved.get('shuffle_questions', 'false').lower(), str(expected).lower())
                self.assertEqual(saved['shuffle_parts'].lower(), 'true')

    def test_published_and_current_random_order_settings_agree_case_insensitively(self):
        config = self.directory / 'webquizrc'
        for old, current in (('tRuE', 'TRUE'), ('FALSE', 'false')):
            with self.subTest(old=old, current=current):
                config.write_text('random-order = ' + old + '\nshuffle-questions = ' + current + '\n')
                with warnings.catch_warnings(record=True) as recorded:
                    warnings.simplefilter('always')
                    loaded = read_settings_file(config)
                self.assertEqual(loaded, {'shuffle_questions':old.lower()})
                self.assertEqual(len(recorded), 1)
                with self.assertWarns(UserWarning):
                    instance = cli.WebQuizSettings(rcfile=config)
                self.assertIs(instance['shuffle_questions'], old.lower() == 'true')

    def test_invalid_or_conflicting_published_random_order_settings_fail(self):
        config = self.directory / 'webquizrc'
        cases = [('random-order = ' + value + '\n', 'random-order must be true or false')
                 for value in ('', '1', 'yes', 'on')]
        cases += [('random-order = true\nshuffle-questions = maybe\n',
                   'shuffle-questions must be true or false'),
                  ('random-order = true\nshuffle-questions = FALSE\n', 'conflicting'),
                  ('random-order = false\nshuffle-questions = TRUE\n', 'conflicting')]
        for content, message in cases:
            with self.subTest(content=content):
                config.write_text(content)
                with self.assertRaisesRegex(ValueError, message):
                    read_settings_file(config)
                with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
                    cli.WebQuizSettings(rcfile=config)
                self.assertEqual(config.read_text(), content)

    def test_invalid_modes_rejected_in_reader_settings_and_xml(self):
        for mode in ('', 'external', 'GRADE', 'false'):
            with self.subTest(mode=mode):
                with self.assertRaises(ValueError):
                    validate_marking_mode(mode)
                instance = settings()
                with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
                    instance['marking_mode'] = mode
                config = self.directory / 'webquizrc'
                config.write_text('marking-mode = ' + mode + '\n')
                with self.assertRaises(ValueError):
                    read_settings_file(config)
                with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
                    QuizHandler(instance).start_webquiz({'marking_mode':mode})

    def test_cli_document_rc_and_factory_precedence(self):
        config = self.directory / 'webquizrc'
        config.write_text('marking-mode = grade\nmarking-api = /rc\nweb-directory = rc-web\n'
                          'api-directory = rc-api\n')
        instance = cli.WebQuizSettings(rcfile=config)
        self.assertEqual(settings()['marking_mode'], 'store')
        quiz = QuizHandler(instance)
        quiz.start_webquiz({'marking_mode':'DeFaUlT', 'marking_api':'DeFaUlT'})
        self.assertEqual((quiz.marking_mode, quiz.marking_api), ('grade', '/rc'))
        document = dict(marking_mode='store', marking_api='/document', web_directory='document-web',
                        api_directory='document-api')
        quiz = QuizHandler(instance)
        quiz.start_webquiz(document)
        for name, value in document.items():
            self.assertEqual(getattr(quiz, name), value)
        self.assertEqual(quiz.document_overrides, document)
        overrides = dict(marking_mode='grade', marking_api='/cli', web_directory='cli-web',
                         api_directory='cli-api')
        instance.cli_overrides = overrides
        quiz = QuizHandler(instance)
        quiz.start_webquiz(document)
        for name, value in overrides.items():
            self.assertEqual(getattr(quiz, name), value)
        self.assertEqual(quiz.document_overrides, document)
        # CLI flags also work when older hand-written XML omits the attributes.
        quiz = QuizHandler(instance)
        quiz.start_webquiz({})
        self.assertEqual(quiz.api_directory, 'cli-api')

    def test_retired_xml_option_and_internal_attribute_injection_fail(self):
        for attributes in ({'external_marking':'true'}, {'results_directory':'csv'},
                           {'cli_overrides':'store'}, {'defaults':'store'}):
            with self.subTest(attributes=attributes), redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
                QuizHandler(settings()).start_webquiz(attributes)

    def test_new_run_flags_override_config_without_writing_it(self):
        config = self.directory / 'webquizrc'
        content = 'marking-mode = store\nmarking-api = /rc\napi-directory = private\n'
        config.write_text(content)
        for name, value in (('marking-mode','grade'), ('marking-api','/new'),
                            ('web-directory','site'), ('api-directory','keys')):
            with self.subTest(name=name):
                result = subprocess.run([sys.executable, str(ROOT/'webquiz/webquiz.py'), '--rcfile', str(config),
                    '--'+name, value, '--settings', name], text=True, capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(result.stdout.strip(), value)
                self.assertEqual(config.read_text(), content)
        result = subprocess.run([sys.executable, str(ROOT/'webquiz/webquiz.py'), '--rcfile', str(config),
            '--marking-mode','wrong','--settings','marking-mode'], text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(config.read_text(), content)

    def test_normal_settings_assignment_persists_new_options(self):
        config = self.directory / 'webquizrc'
        config.write_text('marking-mode = store\n')
        instance = cli.WebQuizSettings(rcfile=config)
        for name, value in (('marking-mode','grade'), ('marking-api','/receiver'),
                            ('web-directory','public'), ('api-directory','private')):
            with redirect_stdout(io.StringIO()):
                instance.list_settings(name + '=' + value)
            self.assertEqual(cli.WebQuizSettings(rcfile=config)[name.replace('-','_')], value)


    def test_results_destination_is_not_a_converter_flag_or_setting(self):
        self.assertNotIn('results_directory', settings().settings)
        result = subprocess.run([sys.executable, str(ROOT/'webquiz/webquiz.py'), '--help'],
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0)
        self.assertNotIn('--results-directory', result.stdout)
        result = subprocess.run([sys.executable, str(ROOT/'webquiz/webquiz.py'),
            '--results-directory', 'csv', '--settings'], text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 2)
        self.assertIn('unrecognized arguments', result.stderr)

    def test_receiver_only_rc_entry_is_preserved_without_becoming_a_quiz_setting(self):
        config = self.directory / 'webquizrc'
        config.write_text('results-directory = "résultats #1 /a=b"\nmarking-mode = grade\n')
        instance = cli.WebQuizSettings(rcfile=config)
        self.assertNotIn('results_directory', instance.settings)
        self.assertEqual(instance.receiver_settings, {'results_directory': 'résultats #1 /a=b'})
        quiz = QuizHandler(instance)
        quiz.start_webquiz({})
        self.assertFalse(hasattr(quiz, 'results_directory'))
        with redirect_stdout(io.StringIO()) as output:
            instance.list_settings()
        self.assertNotIn('results-directory', output.getvalue())
        with redirect_stdout(io.StringIO()):
            instance.list_settings('theme=blue')
        self.assertEqual(read_settings_file(config)['results_directory'], 'résultats #1 /a=b')
        self.assertEqual(cli.WebQuizSettings(rcfile=config)['theme'], 'blue')


if __name__ == '__main__':
    unittest.main()
