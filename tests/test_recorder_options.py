"""Server-side configuration and store/grade trust-boundary regressions."""
import base64
import copy
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'webquiz'))
import webquiz_grading as grading
import webquiz_record as recorder

VERSION = 'b' * 64


class RecorderOptionsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='webquiz-recorder-options-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.api = self.root/'private API'
        self.api.mkdir()
        self.rcfile = self.root/'server.webquizrc'
        self.rcfile.write_text('api-directory = "private API"\n', encoding='utf-8')
        self.config = dict(format='webquiz-marking', version=1, quiz='quiz',
                           quiz_version=VERSION, marking_mode='store',
                           questions=[dict(type='input')])
        self.value = dict(mode='store', quiz='quiz', quiz_version=VERSION,
                          columns=['Student', 'Q1', 'Total'], values=['Alice', 1, 1],
                          attempt_id='attempt-0001')
        self.write_config()

    def write_config(self):
        text = json.dumps(self.config, ensure_ascii=False)
        (self.api/'quiz.json').write_text(text, encoding='utf-8')
        (self.api/f'quiz-{VERSION}.json').write_text(text, encoding='utf-8')

    def grade(self):
        self.config.update(marking_mode='grade', questions=[
            dict(type='input', comparison='string', answer='école')])
        self.write_config()
        self.value = dict(mode='grade', quiz='quiz', quiz_version=VERSION,
                          ID='Alice', attempt_id='attempt-0001', answers=['école'])

    def cgi(self, value=None, *, options=None, environment=None, raw=None):
        data = (json.dumps(self.value if value is None else value, ensure_ascii=False).encode('utf-8')
                if raw is None else raw)
        env = {**os.environ, 'CONTENT_LENGTH': str(len(data)), 'REQUEST_METHOD': 'POST',
               'CONTENT_TYPE': 'application/json',
               'QUERY_STRING': '', 'HOME': str(self.root), **(environment or {})}
        # Keep these tests independent of a developer's personal configuration.
        command = [sys.executable, str(ROOT/'webquiz/webquiz_record.py'), '--rcfile', str(self.rcfile)]
        return subprocess.run(command + (options or []), input=data, capture_output=True,
                              cwd=self.root, env=env, timeout=10)

    def success(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(b'Status:', result.stdout, result.stdout)
        self.assertEqual(json.loads(result.stdout.split(b'\n\n', 1)[1]),
                         dict(status='success', message='Data saved'))

    def test_store_uses_private_rc_directory_and_defaults_to_results_subdirectory(self):
        self.success(self.cgi())
        with (self.api/'results/quiz.csv').open(newline='', encoding='utf-8') as source:
            self.assertEqual(list(csv.reader(source)), [self.value['columns'], ['Alice', '1', '1']])
        self.assertFalse((self.root/'results').exists())
        self.assertEqual((self.api/'results/quiz.csv').stat().st_mode & 0o777, 0o600)

    def test_receiver_cli_results_directory_overrides_rc_and_quiz_config_is_ignored(self):
        self.rcfile.write_text('api-directory = "private API"\nresults-directory = rc-results\n')
        self.config['results_directory'] = 'quiz-results'
        self.write_config()
        self.success(self.cgi())
        self.assertTrue((self.api/'rc-results/quiz.csv').exists())
        self.assertFalse((self.api/'quiz-results').exists())
        self.success(self.cgi(options=['--results-directory', 'cli-results']))
        self.assertTrue((self.api/'cli-results/quiz.csv').exists())
        self.assertFalse((self.api/'quiz-results').exists())

    def test_stale_quiz_results_fields_never_change_receiver_destination(self):
        for mode in ('store', 'grade'):
            if mode == 'grade':
                self.grade()
            self.rcfile.write_text('api-directory = "private API"\nresults-directory = rc-' + mode + '\n')
            for value in ('quiz-results', '~/quiz-results', '', 9, None, {'path': 'quiz-results'}, '\x00'):
                with self.subTest(mode=mode, value=value):
                    self.config['results_directory'] = value
                    self.write_config()
                    self.success(self.cgi())
            self.assertTrue((self.api/('rc-' + mode)/'quiz.csv').exists())
        self.assertFalse((self.api/'quiz-results').exists())
        self.assertFalse((self.root/'quiz-results').exists())

    def test_default_results_directory_ignores_stale_per_quiz_destination(self):
        self.config['results_directory'] = str(self.root/'quiz-results')
        self.write_config()
        self.success(self.cgi())
        self.assertTrue((self.api/'results/quiz.csv').exists())
        self.assertFalse((self.root/'quiz-results').exists())

    def test_rc_results_directory_is_used_when_not_in_private_quiz_config(self):
        self.rcfile.write_text('api-directory = "private API"\nresults-directory = "résultats de classe"\n')
        self.success(self.cgi())
        self.assertTrue((self.api/'résultats de classe/quiz.csv').exists())

    def test_api_directory_expands_home_for_both_rc_and_cli(self):
        self.rcfile.write_text('api-directory = "~/private API"\n')
        self.success(self.cgi())
        self.rcfile.write_text('api-directory = unavailable\n')
        self.success(self.cgi(options=['--api-directory', '~/private API']))
        self.assertTrue((self.api/'results/quiz.csv').exists())
        self.assertFalse((self.root/'~').exists())

    def test_results_directory_expands_home_for_server_rc_and_cli_settings(self):
        self.rcfile.write_text('api-directory = "private API"\nresults-directory = ~/rc-results\n')
        self.success(self.cgi())
        self.assertTrue((self.root/'rc-results/quiz.csv').exists())
        self.success(self.cgi(options=['--results-directory', '~/cli-results']))
        self.assertTrue((self.root/'cli-results/quiz.csv').exists())
        self.assertFalse((self.api/'~').exists())

    def test_cli_api_directory_overrides_rc_without_importing_tex_modules(self):
        self.rcfile.write_text('api-directory = does-not-exist\n')
        self.success(self.cgi(options=['--api-directory', str(self.api)], environment={'PATH': ''}))

    def test_receiver_help_works_without_a_tex_installation(self):
        result = subprocess.run([sys.executable, str(ROOT/'webquiz/webquiz_record.py'), '--help'],
                                capture_output=True, env={**os.environ, 'PATH': ''}, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'--api-directory', result.stdout)
        self.assertNotIn(b'responses', result.stdout)

    def test_old_deployment_environment_variables_have_no_effect(self):
        self.success(self.cgi(environment={'WEBQUIZ_ANSWER_KEYS': '/not/a/key/directory',
                                          'WEBQUIZ_RESULTS': str(self.root/'wrong-results'),
                                          'WEBQUIZ_RECORD_MODE': 'not-a-mode'}))
        self.assertTrue((self.api/'results/quiz.csv').exists())
        self.assertFalse((self.root/'wrong-results').exists())

    def test_missing_private_config_fails_closed_for_a_store_request(self):
        (self.api/f'quiz-{VERSION}.json').unlink()
        self.assertIn(b'500 Internal Server Error', self.cgi().stdout)
        self.assertFalse((self.api/'results').exists())

    def test_store_rejects_wrong_question_count_and_raw_answers(self):
        for change in (dict(columns=['Student', 'Q1', 'Q2', 'Total'], values=['Alice', 1, 1, 2]),
                       dict(answers=['a response'])):
            with self.subTest(change=change):
                self.assertIn(b'400 Bad Request', self.cgi({**self.value, **change}).stdout)
        self.assertFalse((self.api/'results').exists())

    def test_discussion_only_store_config_accepts_zero_total_and_rejects_fake_marks(self):
        self.config['questions'] = []
        self.write_config()
        self.value.update(columns=['Student', 'Total'], values=['Alice', 0])
        self.success(self.cgi())
        for changes in (dict(values=['Alice', 1]),
                        dict(columns=['Student', 'Q1', 'Total'], values=['Alice', 0, 0])):
            with self.subTest(changes=changes):
                result = self.cgi({**self.value, 'attempt_id': 'attempt-0002', **changes})
                self.assertIn(b'400 Bad Request', result.stdout)
        with (self.api/'results/quiz.csv').open(newline='', encoding='utf-8') as source:
            self.assertEqual(list(csv.reader(source)), [['Student', 'Total'], ['Alice', '0']])
        with self.assertRaises(ValueError):
            grading.validate_marking_config({**self.config, 'marking_mode': 'grade'})

    def test_grade_rejects_forged_store_mode_omitted_mode_and_score_fields(self):
        self.grade()
        values = [{**self.value, 'mode': 'store'}, {k: v for k, v in self.value.items() if k != 'mode'},
                  {**self.value, 'columns': ['Student', 'Q1', 'Total'], 'values': ['Alice', 1, 1]},
                  dict(mode='store', quiz='quiz', quiz_version=VERSION,
                       columns=['Student', 'Q1', 'Total'], values=['Alice', 1, 1])]
        for value in values:
            with self.subTest(value=value):
                self.assertIn(b'400 Bad Request', self.cgi(value).stdout)
        self.assertFalse((self.api/'results').exists())

    def test_cli_mode_is_a_constraint_and_cannot_downgrade_private_grade_mode(self):
        self.grade()
        for value in (self.value, {**self.value, 'mode': 'store'}):
            self.assertIn(b'400 Bad Request', self.cgi(value, options=['--marking-mode', 'store']).stdout)
        self.success(self.cgi(options=['--marking-mode', 'grade']))

    def test_grade_mode_and_responses_and_marks_are_saved_without_disclosure(self):
        self.grade()
        result = self.cgi()
        self.success(result)
        self.assertNotIn(b'answer', result.stdout)
        with (self.api/'results/quiz.csv').open(newline='', encoding='utf-8') as source:
            rows = list(csv.reader(source))
        self.assertEqual(rows[0][-3:], ['Q1 response', 'Q1 mark', 'Total'])
        self.assertEqual(rows[1][-3:], ['"école"', '1', '1'])

    def test_grade_requires_version_and_never_falls_back_to_stable_current_key(self):
        self.grade()
        unversioned = {k: v for k, v in self.value.items() if k != 'quiz_version'}
        self.assertIn(b'400 Bad Request', self.cgi(unversioned).stdout)
        (self.api/f'quiz-{VERSION}.json').unlink()
        self.assertIn(b'500 Internal Server Error', self.cgi().stdout)
        self.assertFalse((self.api/'results').exists())

    def test_invalid_modes_are_rejected_in_cli_rc_and_private_config(self):
        self.assertIn(b'500 Internal Server Error', self.cgi(options=['--marking-mode', 'responses']).stdout)
        self.rcfile.write_text('api-directory = "private API"\nmarking-mode = typo\n')
        self.assertIn(b'500 Internal Server Error', self.cgi().stdout)
        self.rcfile.write_text('api-directory = "private API"\n')
        self.config['marking_mode'] = 'typo'
        self.write_config()
        self.assertIn(b'500 Internal Server Error', self.cgi().stdout)
        self.assertFalse((self.api/'results').exists())

    def test_per_quiz_mode_takes_precedence_over_server_rc_default(self):
        self.grade()
        self.rcfile.write_text('api-directory = "private API"\nmarking-mode = store\n')
        self.success(self.cgi())

    def test_client_filesystem_paths_cannot_override_private_configuration(self):
        self.success(self.cgi({**self.value, 'api_directory': '/arbitrary',
                               'results_directory': str(self.root/'injected'),
                               'marking_mode': 'grade'}))
        self.assertTrue((self.api/'results/quiz.csv').exists())
        self.assertFalse((self.root/'injected').exists())

    def test_indexed_query_cannot_inject_recorder_arguments(self):
        result = self.cgi(options=['--api-directory', '/arbitrary'],
                          environment={'QUERY_STRING': '--api-directory+/arbitrary'})
        self.assertIn(b'400 Bad Request', result.stdout)
        self.assertFalse((self.api/'results').exists())

    def test_non_post_request_is_rejected(self):
        self.assertIn(b'400 Bad Request', self.cgi(environment={'REQUEST_METHOD': 'GET'}).stdout)
        self.assertFalse((self.api/'results').exists())

    def test_unicode_json_uses_utf8_byte_lengths_and_roundtrips_through_csv(self):
        self.value['ID'] = self.value['values'][0] = 'Zoë 李 🧪, "A"\nL’école'
        self.success(self.cgi(environment={'CONTENT_TYPE': 'Application/JSON; charset=UTF-8'}))
        with (self.api/'results/quiz.csv').open(newline='', encoding='utf-8') as source:
            self.assertEqual(list(csv.reader(source))[1][0], self.value['ID'])

    def test_non_json_media_types_are_rejected_without_recording(self):
        for media_type in ('', 'text/plain', 'application/x-www-form-urlencoded', 'application/jsonp'):
            with self.subTest(media_type=media_type):
                self.assertIn(b'400 Bad Request', self.cgi(environment={'CONTENT_TYPE': media_type}).stdout)
        self.assertFalse((self.api/'results').exists())

    def test_malformed_non_utf8_legacy_and_nonobject_bodies_are_rejected(self):
        payload = json.dumps(self.value, ensure_ascii=False)
        invalid = [b'{', b'{"ID":"\xff"}', payload.encode('utf-16'),
                   base64.b64encode(payload.encode('utf-8')),
                   b'[]', b'null', b'"a string"']
        for body in invalid:
            with self.subTest(body=body[:30]):
                self.assertIn(b'400 Bad Request', self.cgi(raw=body).stdout)
        self.assertFalse((self.api/'results').exists())

    def test_malformed_legacy_field_types_return_json_400_without_changing_results(self):
        self.success(self.cgi())
        directory = self.api / 'results'
        before = {path.relative_to(directory): path.read_bytes()
                  for path in directory.rglob('*') if path.is_file()}
        legacy = dict(mode='store', quiz='quiz', quiz_version=VERSION,
                      attempt_id='attempt-0002', ID='Alice',
                      headers='Student,Q1,Total', results='Alice,1,1')
        for field in ('headers', 'results', 'ID'):
            for invalid in (None, {}, [], 1, 1.5, True):
                with self.subTest(field=field, invalid=invalid):
                    result = self.cgi({**legacy, field: invalid})
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stderr, b'')
                    self.assertTrue(result.stdout.startswith(b'Status: 400 Bad Request\n'))
                    self.assertEqual(json.loads(result.stdout.split(b'\n\n', 1)[1]),
                                     dict(status='error', message='Invalid quiz results'))
                    self.assertEqual({path.relative_to(directory): path.read_bytes()
                        for path in directory.rglob('*') if path.is_file()}, before)
        self.success(self.cgi(legacy))
        with (directory / 'quiz.csv').open(newline='', encoding='utf-8') as source:
            self.assertEqual(list(csv.reader(source)),
                             [self.value['columns'], ['Alice', '1', '1'], ['Alice', '1', '1']])

    def test_request_budget_counts_the_whole_utf8_body_and_accepts_its_exact_limit(self):
        body = json.dumps(self.value, ensure_ascii=False).encode('utf-8')
        padded = body + b' ' * (grading.MAX_REQUEST_BYTES - len(body))
        self.assertEqual(len(padded), grading.MAX_REQUEST_BYTES)
        self.success(self.cgi(raw=padded))
        directory = self.api / 'results'
        before = {path.relative_to(directory): path.read_bytes()
                  for path in directory.rglob('*') if path.is_file()}
        result = self.cgi(raw=padded + b' ')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'Status: 400 Bad Request', result.stdout)
        self.assertEqual(result.stderr, b'')
        self.assertEqual({path.relative_to(directory): path.read_bytes()
            for path in directory.rglob('*') if path.is_file()}, before)

    def test_answer_budget_counts_unicode_code_points_and_keeps_the_receiver_bound(self):
        self.grade()
        self.value['answers'] = ['🧪' * grading.MAX_TEXT]
        body = json.dumps(self.value, ensure_ascii=False).encode('utf-8')
        self.assertLess(len(body), grading.MAX_REQUEST_BYTES)
        self.success(self.cgi(raw=body))
        directory = self.api / 'results'
        before = {path.relative_to(directory): path.read_bytes()
                  for path in directory.rglob('*') if path.is_file()}
        self.value['answers'][0] += '🧪'
        result = self.cgi()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'Status: 400 Bad Request', result.stdout)
        self.assertEqual(result.stderr, b'')
        self.assertEqual({path.relative_to(directory): path.read_bytes()
            for path in directory.rglob('*') if path.is_file()}, before)

    def test_student_label_budget_uses_the_shared_code_point_limit(self):
        self.grade()
        self.value['ID'] = '🧪' * grading.MAX_TEXT
        self.success(self.cgi())
        directory = self.api / 'results'
        before = {path.relative_to(directory): path.read_bytes()
                  for path in directory.rglob('*') if path.is_file()}
        self.value['ID'] += '🧪'
        self.value['attempt_id'] = 'attempt-0002'
        result = self.cgi()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'Status: 400 Bad Request', result.stdout)
        self.assertEqual(result.stderr, b'')
        self.assertEqual({path.relative_to(directory): path.read_bytes()
            for path in directory.rglob('*') if path.is_file()}, before)

    def test_incomplete_and_oversized_requests_are_rejected_without_recording(self):
        self.assertIn(b'400 Bad Request', self.cgi(raw=b'{',
            environment={'CONTENT_LENGTH': '100'}).stdout)
        self.assertIn(b'400 Bad Request', self.cgi(raw=b'{}',
            environment={'CONTENT_LENGTH': str(1024 * 1024 + 1)}).stdout)
        self.assertFalse((self.api/'results').exists())

    def test_version_key_mismatch_and_symlink_and_oversize_files_are_rejected(self):
        path = self.api/f'quiz-{VERSION}.json'
        for corrupt in ({**self.config, 'quiz_version': 'c'*64},
                        {**self.config, 'quiz': 'other'}):
            with self.subTest(corrupt=corrupt):
                path.write_text(json.dumps(corrupt))
                self.assertIn(b'500 Internal Server Error', self.cgi().stdout)
        path.unlink()
        path.symlink_to(self.api/'quiz.json')
        self.assertIn(b'500 Internal Server Error', self.cgi().stdout)
        path.unlink()
        path.write_bytes(b' ' * (1024 * 1024 + 1))
        self.assertIn(b'500 Internal Server Error', self.cgi().stdout)
        self.assertFalse((self.api/'results').exists())

    def test_store_config_cannot_contain_model_answers(self):
        for change in (dict(questions=[dict(type='input', answer='secret')]),
                       dict(questions=[dict(type='input', comparison='string')]),
                       dict(questions=[dict(type='single', choices=True)])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                grading.validate_marking_config({**self.config, **change})

    def test_store_csv_neutralizes_formula_identifiers_and_preserves_retry_identity(self):
        self.value['values'][0] = '=SUM(1,2)'
        self.success(self.cgi())
        changed = copy.deepcopy(self.value)
        changed['values'][0] = "'=SUM(1,2)"
        self.assertIn(b'400 Bad Request', self.cgi(changed).stdout)
        with (self.api/'results/quiz.csv').open(newline='', encoding='utf-8') as source:
            rows = list(csv.reader(source))
        self.assertEqual(rows[1][0], "'=SUM(1,2)")

    def test_store_retry_cannot_reuse_an_attempt_for_a_different_quiz_version(self):
        self.success(self.cgi())
        config = {**self.config, 'quiz_version': 'c'*64}
        (self.api/('quiz-' + 'c'*64 + '.json')).write_text(json.dumps(config))
        result = self.cgi({**self.value, 'quiz_version': 'c'*64})
        self.assertIn(b'400 Bad Request', result.stdout)
        with (self.api/'results/quiz.csv').open(newline='', encoding='utf-8') as source:
            self.assertEqual(len(list(csv.reader(source))), 2)

    def test_relative_api_paths_use_explicit_rc_directory_or_current_directory(self):
        with patch.object(recorder.Path, 'cwd', return_value=self.root/'somewhere'):
            options, api, settings = recorder._recorder_options(['--rcfile', str(self.rcfile)])
            self.assertEqual(api, self.api.resolve())
            with patch('webquiz_config.user_rcfile', return_value=self.rcfile):
                options, api, settings = recorder._recorder_options([])
                self.assertEqual(api, self.root/'somewhere/private API')


if __name__ == '__main__':
    unittest.main()
