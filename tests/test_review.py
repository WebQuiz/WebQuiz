"""Regressions found during review of settings, HTML generation and result recording."""
from contextlib import redirect_stdout
import csv
from html.parser import HTMLParser
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
import webquiz_util as util
import webquiz_templates as templates
import webquiz_layout as layout
from webquiz_makequiz import MakeWebQuiz
from webquiz_xml import QuizHandler

SPEC = importlib.util.spec_from_file_location('webquiz_review_cli', ROOT / 'webquiz/webquiz.py')
cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cli)
SPEC = importlib.util.spec_from_file_location('webquiz_review_record', ROOT / 'webquiz/webquiz_record.py')
recorder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(recorder)


def settings():
    with patch.object(cli.WebQuizSettings, 'read_webquizrc'):
        instance = cli.WebQuizSettings()
        instance.debugging = False
        return instance


class ReviewTests(unittest.TestCase):
    def test_utf8_metadata_and_rc_values_keep_equals_and_url_fragments(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'métadonnées'
            path.write_text('description = français = 日本語\n', encoding='utf-8')
            self.assertEqual(util.MetaData(path).description, 'français = 日本語')
            path.write_text('webquiz-url = https://example.org/assets?v=6#content # comment\n'
                            'feedback = false\ntime-limit = 7\n', encoding='utf-8')
            instance = settings()
            instance.read_webquizrc(path)
            self.assertEqual(instance['webquiz_url'], 'https://example.org/assets?v=6#content')
            self.assertIs(instance['feedback'], False)
            self.assertEqual(instance['time_limit'], 7)

    def test_url_override_has_priority_and_does_not_modify_the_rcfile(self):
        with tempfile.TemporaryDirectory() as directory:
            rcfile = Path(directory) / 'settings'
            contents = 'webquiz-url = /from-rc-file/\n'
            rcfile.write_text(contents)
            result = subprocess.run([sys.executable, str(ROOT / 'webquiz/webquiz.py'),
                '--rcfile', str(rcfile), '--webquiz-url', 'https://example.org/preview/',
                '--settings', 'webquiz-url'], text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), 'https://example.org/preview/')
            self.assertEqual(rcfile.read_text(), contents)
            invalid = subprocess.run([sys.executable, str(ROOT / 'webquiz/webquiz.py'),
                '--webquiz-url', '', '--settings'], text=True, capture_output=True)
            self.assertEqual(invalid.returncode, 2)
            self.assertIn('--webquiz-url must not be empty', invalid.stderr)

    def test_settings_queries_are_read_only_and_print_only_the_value(self):
        instance = settings()
        with tempfile.TemporaryDirectory() as directory:
            rcfile = Path(directory) / 'settings'
            contents = 'theme = blue\nfeedback = false\n'
            rcfile.write_text(contents)
            instance.read_webquizrc(rcfile)
            for name, expected in [('theme', 'blue'), ('feedback', 'False'),
                                   ('marking-api', ''), ('version', instance['version'])]:
                with self.subTest(name=name), redirect_stdout(io.StringIO()) as output, \
                     patch('builtins.input', side_effect=AssertionError('unexpected prompt')):
                    instance.list_settings(name)
                self.assertEqual(output.getvalue(), str(expected) + '\n')
                self.assertEqual(rcfile.read_text(), contents)

    def test_settings_assignments_persist_without_prompts(self):
        instance = settings()
        with tempfile.TemporaryDirectory() as directory:
            rcfile = Path(directory) / 'settings'
            instance.user_rcfile = str(rcfile)
            for assignment, key, expected in [
                    ('theme=blue', 'theme', 'blue'),
                    ('feedback=false', 'feedback', False),
                    ('time-limit=7', 'time_limit', 7),
                    ('marking-api=https://example.org/mark?quiz=1&lang=fr',
                     'marking_api', 'https://example.org/mark?quiz=1&lang=fr'),
                    ('marking-api=', 'marking_api', '')]:
                with self.subTest(assignment=assignment), redirect_stdout(io.StringIO()), \
                     patch('builtins.input', side_effect=AssertionError('unexpected prompt')):
                    instance.list_settings(assignment)
                    restored = settings()
                    restored.read_webquizrc(rcfile)
                    self.assertEqual(restored[key], expected)
                    self.assertEqual(restored['theme'], 'blue')

    def test_invalid_settings_assignments_leave_rcfile_unchanged(self):
        instance = settings()
        with tempfile.TemporaryDirectory() as directory:
            rcfile = Path(directory) / 'settings'
            contents = 'theme = blue\n'
            rcfile.write_text(contents)
            instance.read_webquizrc(rcfile)
            for assignment in ['unknown', 'unknown=value', 'version=0',
                               'feedback=', 'feedback=maybe', 'time-limit=-1',
                               'time-limit=many', 'engine=unknown']:
                with self.subTest(assignment=assignment), redirect_stdout(io.StringIO()), \
                     patch('builtins.input', side_effect=AssertionError('unexpected prompt')), \
                     self.assertRaises(SystemExit) as failure:
                    instance.list_settings(assignment)
                self.assertEqual(failure.exception.code, 1)
                self.assertEqual(rcfile.read_text(), contents)

    def test_settings_save_failure_reports_the_path_without_prompting(self):
        instance = settings()
        instance.rcfile = '/unwritable/webquizrc'
        with patch.object(cli.tempfile, 'NamedTemporaryFile', side_effect=PermissionError('denied')), \
             patch.object(Path, 'mkdir'), \
             patch('builtins.input', side_effect=AssertionError('unexpected prompt')), \
             redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit):
            instance.list_settings('theme=blue')
        self.assertIn(instance.rcfile, output.getvalue())
        self.assertIn('--rcfile', output.getvalue())

    def test_settings_instances_do_not_share_mutations(self):
        first = settings()
        first['theme'] = 'blue'
        self.assertEqual(settings()['theme'], 'default')
        self.assertEqual(first['theme'], 'blue')

    def test_settings_editor_accepts_https_and_valid_engine(self):
        instance = settings()
        values = {'webquiz_url': 'https://example.org/assets', 'engine': 'lua'}
        with patch.object(instance, 'keys', return_value=list(values)), \
             patch('builtins.input', side_effect=values.values()), \
             patch.object(instance, 'write_webquizrc'), patch.object(instance, 'list_settings'), \
             redirect_stdout(io.StringIO()):
            instance.edit_settings()
        self.assertEqual(instance['webquiz_url'], values['webquiz_url'])
        self.assertEqual(instance['engine'], 'lua')

    def test_commands_preserve_unicode_arguments_and_current_environment(self):
        with patch.dict(os.environ, {'WEBQUIZ_REVIEW': 'français'}):
            result = util.run([sys.executable, '-c',
                'import os,sys; print(os.environ["WEBQUIZ_REVIEW"]); print(sys.argv[1])', 'path with spaces/é.tex'])
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.decode().splitlines(), ['français', 'path with spaces/é.tex'])
        with patch.object(util.subprocess, 'check_output', return_value='/français/a b'.encode()) as command:
            self.assertEqual(util.kpsewhich('lang;literal.lang'), '/français/a b')
            self.assertEqual(command.call_args.args[0], ['kpsewhich', 'lang;literal.lang'])

    def test_miktex_variable_queries_do_not_invoke_the_windows_shell(self):
        # GitHub #7: cmd.exe failed even though invoking kpsewhich directly
        # succeeded. Preserve the argument-list call and paths with spaces.
        for variable in ('TEXMFMAIN', 'TEXMFLOCAL'):
            with self.subTest(variable=variable), patch.object(
                    util.subprocess, 'check_output',
                    return_value=b'C:/Program Files/MiKTeX\r\n') as command:
                self.assertEqual(util.kpsewhich('-var-value ' + variable),
                                 'C:/Program Files/MiKTeX')
                command.assert_called_once_with(['kpsewhich', '-var-value', variable])

    def test_errors_outside_except_do_not_raise_another_error_or_exit_successfully(self):
        with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as failure:
            util.webquiz_error(False, 'failed', OSError('no errno'))
        self.assertEqual(failure.exception.code, 1)

    def test_diagnostics_work_when_tex_tools_are_missing(self):
        with patch.object(util.subprocess, 'run', side_effect=FileNotFoundError('missing')), \
             redirect_stdout(io.StringIO()) as output:
            util.webquiz_diagnostics(SimpleNamespace(version='review'))
        self.assertIn('WebQuiz: review', output.getvalue())
        self.assertIn('unavailable', output.getvalue())

    def test_xml_organisation_urls_are_preserved_and_bad_columns_rejected(self):
        parser = QuizHandler(settings())
        parser.startElement('department', {'url': 'https://example.org/department'})
        parser.characters('Département')
        parser.endElement('department')
        self.assertEqual(parser.department, 'Département')
        self.assertEqual(parser.department_url, 'https://example.org/department')
        for columns in ('0', '-1', '1.5', 'two', '', None):
            with self.subTest(columns=columns):
                invalid = QuizHandler(settings())
                invalid.start_question({})
                with redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit):
                    invalid.start_choice({'type': 'single', 'columns': columns})
                self.assertIn('choice columns must be a positive integer', output.getvalue())
        for columns in ('1', '2', '+2', '002', ' 2 '):
            with self.subTest(columns=columns):
                valid = QuizHandler(settings())
                valid.start_question({})
                valid.start_choice({'type': 'single', 'columns': columns})
                self.assertEqual(valid.question_list[-1].columns, int(columns))

    def test_xml_answer_whitespace_matches_visible_html_text(self):
        for model, expected in (('  Implicit\ncafé  ', 'Implicit café'),
                                ('New\r\n  York\tCity', 'New York City'),
                                ('École\u00a0de\u00a0Paris', 'École\u00a0de\u00a0Paris'),
                                ('A&nbsp;B', 'A&nbsp;B')):
            with self.subTest(model=model):
                parser = QuizHandler(settings())
                parser.start_question({})
                parser.start_answer({'comparison': 'string', 'prompt': 'true'})
                parser.text = model
                parser.end_answer()
                self.assertEqual(parser.question_list[-1].answer, expected)

    def test_translated_handlers_and_index_with_quotes_remain_valid(self):
        if not __import__('shutil').which('node'):
            self.skipTest('Node.js required')
        # Parse the actual HTML attribute, as a browser does, before compiling it.
        class Attributes(HTMLParser):
            handlers = []
            def handle_starttag(self, tag, attributes):
                self.handlers.extend(value for key, value in attributes if key.lower().startswith('on'))
        message = 'Dites "c’est l’été" </script> 🧪'
        language = util.MetaData(ROOT / 'latex/webquiz-english.lang')
        html = templates.starting_page.format(**language,
            your_name_js=__import__('html').escape(util.script_json(message), quote=True))
        parser = Attributes()
        parser.feed(html)
        result = subprocess.run(['node', '-e', 'for (const s of JSON.parse(process.argv[1])) new Function(s)',
                                 json.dumps(parser.handlers)], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('</script>', util.script_json(message))
        bootstrap = templates.webquiz_init.format(number_questions=1, number_discussions=0,
                                                   quiz_name_json=util.script_json("quiz's name"),
                                                   specifications_url_json=util.script_json("quiz's name/wq-safe.js"),
                                                   load_messages_json=util.script_json({
                                                       'quizLoadFailed': message, 'runtimeLoadFailed': message}))
        self.assertIn("typeof window.webQuizInit", bootstrap)
        self.assertIn('webquiz_failed', bootstrap)

    def test_arabic_page_and_inputs_set_direction_without_reversing_math(self):
        quiz = SimpleNamespace(breadcrumbs='', css='', header='', quiz_header='',
            quiz_questions='', side_menu='', webquiz_init='', quiz=SimpleNamespace(title='RTL'),
            language={'html_lang': 'ar'})
        self.assertIn('<html lang="ar" dir="rtl" ', layout.write_web_page(quiz))
        quiz.language['html_lang'] = 'ar-EG'
        self.assertIn('dir="rtl"', layout.write_web_page(quiz))
        quiz.language['html_lang'] = 'nl'
        self.assertIn('<html lang="nl" dir="ltr" ', layout.write_web_page(quiz))
        fragment = '<math\n display="inline"><mi>x</mi></math><math dir="rtl"><mi>y</mi></math>'
        isolated = util.isolate_math(fragment)
        self.assertIn('<math dir="ltr"\n display="inline">', isolated)
        self.assertIn('<math dir="rtl">', isolated)
        self.assertEqual(util.isolate_math(isolated), isolated)
        self.assertEqual(util.isolate_math('<math title="x > y" dir="rtl">'),
                         '<math title="x > y" dir="rtl">')

    def test_missing_runtime_displays_the_translated_bootstrap_message(self):
        message = 'Impossible de charger « le quiz » — 日本語 </script>'
        bootstrap = templates.webquiz_init.format(number_questions=0, number_discussions=0,
            quiz_name_json=util.script_json('quiz'), specifications_url_json=util.script_json('quiz/wq-safe.js'),
            load_messages_json=util.script_json({
                'quizLoadFailed': 'Données indisponibles', 'runtimeLoadFailed': message}))
        code = bootstrap.split('>', 1)[1].rsplit('</script>', 1)[0]
        result = subprocess.run(['node', '-e', """
const vm = require('node:vm'), fs = require('node:fs');
const messages = [];
const context = {window: {}, document: {querySelector: () => null, createElement: () => ({setAttribute() {}}),
    documentElement: {dataset: {}}, head: {appendChild() {}},
    body: {appendChild: node => messages.push(node.textContent)}}};
vm.runInNewContext(fs.readFileSync(0, 'utf8'), context);
setImmediate(() => process.stdout.write(JSON.stringify(messages)));
"""], input=code, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [message])

    def test_uninstaller_preserves_unrelated_launchers_and_handles_missing_rcfile(self):
        for owned in (False, True):
            with self.subTest(owned=owned), tempfile.TemporaryDirectory() as directory:
                directory = Path(directory)
                texmf = directory / 'texmf'
                installed = texmf / 'scripts/webquiz'
                installed.mkdir(parents=True)
                (installed / 'webquiz.py').write_text('installed script')
                executable = directory / 'webquiz'
                if owned:
                    executable.symlink_to(installed / 'webquiz.py')
                else:
                    executable.write_text('unrelated launcher')
                instance = cli.WebQuizSettings.__new__(cli.WebQuizSettings)
                instance.debugging = False
                instance.user_rcfile = str(directory / 'missing-webquizrc')
                with patch.object(cli.webquiz_util, 'kpsewhich', return_value=str(texmf)),                      patch.object(cli.shutil, 'which', return_value=str(directory / 'pdflatex')),                      patch.object(cli.subprocess, 'run'):
                    instance.tex_uninstall()
                self.assertEqual(executable.exists(), not owned)
                self.assertFalse(installed.exists())

    def test_result_recorder_keeps_csv_names_and_rejects_traversal(self):
        payload = {'quiz': 'français', 'ID': 'Zoë, "李"\n🧪',
                   'columns': ['Student', 'Q1', 'Total'], 'values': ['Zoë, "李"\n🧪', 1, 1]}
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / 'results'
            recorder.record_results(payload, destination)
            recorder.record_results(payload, destination)
            with (destination / 'français.csv').open(encoding='utf-8', newline='') as stream:
                rows = list(csv.reader(stream))
            self.assertEqual(rows, [payload['columns'], [payload['ID'], '1', '1'], [payload['ID'], '1', '1']])
            for name in ('../escape', '/absolute', '..\\escape', ''):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    recorder.record_results({**payload, 'quiz': name}, destination)


if __name__ == '__main__':
    unittest.main()
