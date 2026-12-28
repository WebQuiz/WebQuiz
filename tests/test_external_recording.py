"""Private keys, response-only submissions and server-side marking regressions."""
from contextlib import redirect_stdout
import copy
import csv
import io
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
import webquiz_grading as grading
import webquiz_record as recorder

VERSION = 'a' * 64
PROCESS = '''
import json,sys
sys.path.insert(0,sys.argv[1])
import webquiz_record
print(json.dumps(webquiz_record.record_results(json.loads(sys.argv[4]),sys.argv[2],api_directory=sys.argv[3])))
'''


def model(answer='école', comparison='string'):
    return dict(type='input', comparison=comparison, answer=answer)


class ExternalRecordingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='webquiz-external-record-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.keys = self.root / 'private-keys'
        self.keys.mkdir()
        self.results = self.root / 'results'
        self.key = dict(format='webquiz-marking', version=1, quiz='quiz', marking_mode='grade',
                        quiz_version=VERSION, questions=[model()])
        self.value = dict(mode='grade', quiz='quiz', ID='Chloé, "A"\nLab #1',
                          attempt_id='attempt-0001', quiz_version=VERSION, answers=['école'])
        self.write_key()

    def write_key(self):
        path = self.keys / ('quiz-' + VERSION + '.json')
        path.write_text(json.dumps(self.key, ensure_ascii=False), encoding='utf-8')
        (self.keys/'quiz.json').write_text(json.dumps(self.key, ensure_ascii=False), encoding='utf-8')
        return path

    def record(self, value=None, *, mark=True):
        return recorder.record_results(self.value if value is None else value, self.results,
                                       api_directory=self.keys, mark=mark)

    def rows(self):
        with (self.results / 'quiz.csv').open(encoding='utf-8', newline='') as source:
            return list(csv.reader(source))

    @unittest.skipUnless(shutil.which('node'), 'Node.js is needed to compare ECMAScript whitespace')
    def test_text_answer_whitespace_matches_ecmascript_instead_of_python_strip(self):
        points = [0x0009, 0x000A, 0x000B, 0x000C, 0x000D, 0x0020, 0x00A0, 0x1680,
                  *range(0x2000, 0x200B), 0x2028, 0x2029, 0x202F, 0x205F, 0x3000, 0xFEFF,
                  0x0085, 0x001C, 0x001D, 0x001E, 0x001F, 0x180E, 0x200B]
        script = ("const fs=require('node:fs');"
                  "const points=JSON.parse(fs.readFileSync(0,'utf8'));"
                  "console.log(JSON.stringify(points.map(p=>String.fromCodePoint(p).trim()==='')));")
        result = subprocess.run(['node', '-e', script], input=json.dumps(points),
                                text=True, capture_output=True, check=True, timeout=10)
        browser_trims = json.loads(result.stdout)
        for comparison in ('string', 'lowercase', 'normalised'):
            for point, trimmed in zip(points, browser_trims):
                character = chr(point)
                with self.subTest(comparison=comparison, code_point=hex(point)):
                    self.assertEqual(grading.compare_answer(character + 'yes' + character,
                                                           model('yes', comparison)), trimmed)
                    self.assertEqual(grading.compare_answer('yes',
                        model(character + 'yes' + character, comparison)), trimmed)
                    self.assertTrue(grading.compare_answer(character + 'yes' + character,
                        model(character + 'yes' + character, comparison)))

    def test_recorded_text_grades_preserve_the_browser_whitespace_policy(self):
        self.key['questions'] = [model('école', comparison)
                                for comparison in ('string', 'lowercase', 'normalised')]
        self.write_key()
        for index, (point, mark) in enumerate(((0xFEFF, '1'), (0x00A0, '1'),
                                             (0x0085, '0'), (0x001C, '0'))):
            with self.subTest(code_point=hex(point)):
                character = chr(point)
                value = {**self.value, 'attempt_id': 'whitespace-' + str(index),
                         'answers': [character + 'école' + character] * 3}
                self.assertTrue(self.record(value))
                row = self.rows()[-1]
                self.assertEqual(row[4::2], [mark] * 3)
                self.assertEqual(row[-1], str(3 * int(mark)))

    def test_private_key_marks_unicode_and_preserves_raw_responses(self):
        self.assertTrue(self.record())
        self.assertEqual(self.rows(), [
            ['Student', 'Attempt', 'Quiz version', 'Q1 response', 'Q1 mark', 'Total'],
            [self.value['ID'], 'attempt-0001', VERSION, '"école"', '1', '1'],
        ])
        self.assertFalse(self.record())
        self.assertEqual(len(self.rows()), 2)
        self.assertEqual(self.results.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.results/'quiz.csv').stat().st_mode & 0o777, 0o600)

    def test_choice_indices_are_source_indices_and_multiple_order_is_irrelevant(self):
        self.key['questions'] = [dict(type='single', choices=4, answer=2),
                                 dict(type='multiple', choices=4, answer=[0, 3])]
        self.write_key()
        self.value['answers'] = [2, [3, 0]]
        self.record()
        self.assertEqual(self.rows()[1][3:], ['2', '1', '[3,0]', '1', '2'])

    def test_unanswered_and_incorrect_responses_score_zero(self):
        self.key['questions'] = [model(), model('2', 'integer'),
                                 dict(type='single', choices=2, answer=0),
                                 dict(type='multiple', choices=2, answer=[])]
        self.write_key()
        self.value['answers'] = [None, '2.1', None, []]
        self.record()
        self.assertEqual(self.rows()[1][4::2], ['0', '0', '0', '1'])
        self.assertEqual(self.rows()[1][-1], '1')

    def test_manual_recording_preserves_answers_without_marks(self):
        self.key['questions'] = [model('unsupported(2)', 'number')]
        self.write_key()
        self.value['answers'] = ['some answer']
        self.record(mark=False)
        self.assertEqual(self.rows()[0], ['Student', 'Attempt', 'Quiz version', 'Q1 response'])
        self.assertEqual(self.rows()[1][-1], '"some answer"')
        self.assertFalse(self.record(mark=False))

    def test_unsupported_model_is_an_error_instead_of_an_incorrect_grade(self):
        self.key['questions'] = [model('unsupported(2)', 'number')]
        self.write_key()
        with self.assertRaisesRegex(OSError, 'invalid or unsupported'):
            self.record()
        self.assertFalse(self.results.exists())

    def test_numeric_integer_complex_and_significant_comparisons(self):
        cases = [
            ('string', 'école', 'école', True), ('string', 'école', ' école ', True), ('string', 'New York', 'New  York', False),
            ('lowercase', 'ÉCOLE', 'éCoLe ', True),
            ('integer', '+0002', '2', True), ('integer', '2', '2.0', False),
            ('integer', '9007199254740993', '9007199254740992', False),
            ('number', '0.3', '0.1+0.2', False), ('number', '0.3', '+ 0.30', True), ('expression', '0.3', '0.1+0.2', True), ('number', '0.3', '0.300001', False),
            ('expression', '0', 'sin(pi)', True), ('number', '0', '0.0001', False),
            ('number', '9007199254740991', '9007199254740990', False), ('number', '1.6e-19', '1.7e-19', False), ('number', '0.75', '3/4', False), ('number', '3/4', '6 / 8', True), ('number', '-3/4', '-0.75', True), ('number', '3/4', '3/0', False), ('number', '18', '36/2', False),
            ('number', '8', '2^3', False), ('number', '2^3', '8', True), ('expression', '8', '2^3', True), ('expression', '2', 'sqrt(4)', True),
            ('expression', '0', 'sin(0)', True), ('expression', '1', 'log(e)', True),
            ('expression', '2', 'log(100,10)', True),
            ('expression', '1', '-5 % 3', True), ('expression', '2', '8 % 3', True),
            ('significant', '0.3', '0.1+0.2', False),
            ('significant', '0.3', '0.26', True), ('significant', '0.3', '0.35', False),
            ('significant', '0.300', '0.3004', True), ('significant', '0.300', '0.301', False),
            ('significant', '-0.3', '-0.35', False),
            ('significant', '0', '0.0001', False),
            ('significant', '3/4', '0.74999', False),
            ('complex', '2+3i', '2 + 3i', True), ('complex', '-i', '-1i', True),
            ('complex', '2e2-3e-2i', '200 - 0.03 i', True),
            ('complex', '2+3i', '3i + 2', True), ('complex', '3+3i', '1+2+3i', False),
            ('complex', '2+3i', '2-3i', False),
        ]
        for comparison, answer, response, expected in cases:
            with self.subTest(comparison=comparison, answer=answer, response=response):
                question = model(answer, comparison)
                self.key['questions'] = [question]
                grading.validate_marking_config(self.key)
                self.assertEqual(grading.compare_answer(response, question), expected)

    def test_numeric_parser_rejects_code_nonfinite_and_expensive_expressions(self):
        invalid = ['__import__("os").system("id")', '(1).__class__',
                   '[x for x in range(9)]', 'sqrt.__call__(4)', 'abs(x=1)',
                   'True', 'None', 'nan', 'Infinity', '1e999', '1/0',
                   '(-1)^0.5', '2^1000000000', '1+' * 1000 + '1',
                   'sqrt(' * 40 + '4' + ')' * 40, '0xff', '1_000', '3 % -2']
        for value in invalid:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    grading.evaluate_number(value)
                self.assertFalse(grading.compare_answer(value, model('2', 'expression')))

    def test_complex_parser_does_not_join_separate_numeric_tokens(self):
        for value in ('1 2', '2 3i', '1 .2', '2 + 3 e2i', '2e +2i'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                grading.evaluate_complex(value)
        self.assertEqual(grading.evaluate_complex(' 2 + 3 i '), complex(2, 3))

    def test_external_endpoint_rejects_client_scores_including_legacy_bypass(self):
        legacy = dict(quiz='quiz', columns=['Student', 'Q1', 'Total'], values=['Alice', 1, 1])
        for value in [legacy, {**self.value, 'columns': legacy['columns'], 'values': legacy['values']},
                      {**self.value, 'results': 'Alice,1,1'}, {**self.value, 'mode': 'scores'}]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.record(value)
        self.assertFalse(self.results.exists())

    def test_missing_key_does_not_fall_back_to_current_alias(self):
        self.write_key().rename(self.keys / 'quiz.json')
        with self.assertRaisesRegex(OSError, 'unavailable'):
            self.record()
        self.assertFalse(self.results.exists())

    def test_mismatched_quiz_or_version_is_rejected(self):
        for field, value in [('quiz', 'other'), ('quiz_version', 'b' * 64), ('version', True),
                             ('format', 'not-a-webquiz-key')]:
            with self.subTest(field=field):
                original = copy.deepcopy(self.key)
                self.key[field] = value
                self.write_key()
                with self.assertRaises(OSError):
                    self.record()
                self.key = original
        self.assertFalse(self.results.exists())

    def test_symlink_key_is_rejected_even_when_it_points_inside_the_store(self):
        path = self.write_key()
        target = self.keys / 'different-key.json'
        path.rename(target)
        path.symlink_to(target)
        with self.assertRaises(OSError):
            self.record()
        self.assertFalse(self.results.exists())

    def test_malformed_keys_are_rejected_before_recording(self):
        bad = [None, {}, {**self.key, 'questions': []},
               {**self.key, 'questions': [dict(type='single', choices=2, answer=True)]},
               {**self.key, 'questions': [dict(type='multiple', choices=2, answer=[[0]])]},
               {**self.key, 'questions': [dict(type='multiple', choices=2, answer=[0, 0])]}]
        path = self.write_key()
        for key in bad:
            with self.subTest(key=key):
                path.write_text(json.dumps(key))
                with self.assertRaises(OSError):
                    self.record()
        path.write_text('{invalid JSON')
        with self.assertRaises(OSError):
            self.record()
        self.assertFalse(self.results.exists())

    def test_invalid_responses_and_identifiers_create_no_csv(self):
        bad = [[], ['école', 'extra'], True, {}, [7], [False], [['école']]]
        for answers in bad:
            with self.subTest(answers=answers), self.assertRaises(ValueError):
                self.record({**self.value, 'answers': answers})
        for field, value in [('quiz', '../quiz'), ('quiz', 'quiz/../../secret'),
                             ('quiz_version', '../secret'), ('attempt_id', None), ('ID', 1), ('ID', ''), ('ID', '  ')]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.record({**self.value, field: value})
        self.assertFalse(self.results.exists())

    def test_multiple_responses_reject_duplicate_boolean_and_outside_indices(self):
        self.key['questions'] = [dict(type='multiple', choices=3, answer=[0])]
        self.write_key()
        for response in [[0, 0], [True], [-1], [3], [[0]], '0']:
            with self.subTest(response=response), self.assertRaises(ValueError):
                self.record({**self.value, 'answers': [response]})
        self.assertFalse(self.results.exists())

    def test_same_attempt_with_changed_response_is_rejected_even_with_same_mark(self):
        self.record()
        before = {p.name: p.read_bytes() for p in self.results.iterdir()}
        with self.assertRaisesRegex(ValueError, 'different results'):
            self.record({**self.value, 'answers': ['ÉCOLE']})
        self.assertEqual({p.name: p.read_bytes() for p in self.results.iterdir()}, before)

    def test_csv_text_cannot_become_a_spreadsheet_formula(self):
        self.value['ID'] = '=HYPERLINK("https://example.invalid")'
        self.value['answers'] = ['=SUM(1,2)']
        self.record(mark=False)
        self.assertTrue(self.rows()[1][0].startswith("'="))
        self.assertEqual(json.loads(self.rows()[1][3]), '=SUM(1,2)')

    def test_spreadsheet_display_normalization_does_not_hide_identity_changes(self):
        self.value['ID'] = '=same'
        self.record()
        with self.assertRaisesRegex(ValueError, 'different results'):
            self.record({**self.value, 'ID': "'=same"})
        self.assertEqual(len(self.rows()), 2)

    def test_partial_response_write_is_recovered_once(self):
        original = recorder._append_bytes
        def partial(quiz, contents):
            quiz.write(bytes(contents)[:17])
            quiz.flush()
            raise OSError('interrupted')
        with patch.object(recorder, '_append_bytes', side_effect=partial), self.assertRaises(OSError):
            self.record()
        self.assertFalse(self.record())
        self.assertEqual(len(self.rows()), 2)

    def test_concurrent_external_retries_produce_one_result(self):
        processes = [subprocess.Popen([sys.executable, '-c', PROCESS, str(ROOT/'webquiz'),
                      str(self.results), str(self.keys), json.dumps(self.value)],
                     text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(6)]
        outcomes = []
        for process in processes:
            output, error = process.communicate(timeout=20)
            self.assertEqual(process.returncode, 0, error)
            outcomes.append(json.loads(output))
        self.assertEqual(outcomes.count(True), 1)
        self.assertEqual(outcomes.count(False), 5)
        self.assertEqual(len(self.rows()), 2)

    def cgi(self, payload, mode=None):
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        command = [sys.executable, str(ROOT/'webquiz/webquiz_record.py'),
                   '--api-directory', str(self.keys), '--results-directory', str(self.results)]
        if mode is not None:
            command += ['--marking-mode', mode]
        return subprocess.run(command, input=data, capture_output=True, cwd=self.root,
                              env={**os.environ, 'CONTENT_LENGTH': str(len(data)),
                                   'CONTENT_TYPE': 'application/json',
                                   'REQUEST_METHOD': 'POST', 'QUERY_STRING': ''})

    def test_cgi_acknowledges_without_disclosing_marks_or_models(self):
        response = self.cgi(self.value)
        self.assertEqual(response.returncode, 0, response.stderr)
        text = response.stdout.decode()
        self.assertEqual(json.loads(text.split('\n\n', 1)[1]),
                         {'status': 'success', 'message': 'Data saved'})
        self.assertNotIn('école', text)
        self.assertNotIn('Total', text)
        self.assertEqual(self.rows()[1][-1], '1')
        self.assertEqual(self.cgi(self.value).stdout, response.stdout)
        self.assertEqual(len(self.rows()), 2)

    def test_cgi_configuration_and_submission_failures(self):
        self.assertIn(b'400 Bad Request', self.cgi(self.value, mode='store').stdout)
        self.assertFalse(self.results.exists())
        self.assertIn(b'500 Internal Server Error', self.cgi(self.value, mode='unknown').stdout)
        self.assertIn(b'400 Bad Request', self.cgi({**self.value, 'answers': []}).stdout)
        self.write_key().unlink()
        self.assertIn(b'500 Internal Server Error', self.cgi(self.value).stdout)


if __name__ == '__main__':
    unittest.main()
