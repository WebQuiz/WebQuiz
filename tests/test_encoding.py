"""Python-to-browser encoding regressions. Run with unittest (requires Node.js)."""
import csv
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
from webquiz_makequiz import MakeWebQuiz
from webquiz_util import MetaData
from webquiz_codec import decode_specifications
from specifications import QuizScript


class EncodingTests(unittest.TestCase):
    def generate(self, questions, discussions=(), **options):
        maker = MakeWebQuiz.__new__(MakeWebQuiz)
        maker.quiz_name = 'unicode'
        maker.pending_outputs = {}
        maker.immutable_outputs = set()
        maker.settings = {'api_directory': '.webquiz-private', 'web_directory': ''}
        maker.quiz = SimpleNamespace(
            store='local', feedback=True, hide_side_menu=False,
            marking_api='', marking_mode='store', one_page=False, shuffle_questions=False,
            time_limit=0, submit_button=False, title='Quiz', unit_name='', quiz_index=[],
            discussion_list=[SimpleNamespace(heading=d, text='') for d in discussions],
            question_list=[SimpleNamespace(**q) for q in questions],
        )
        for key, value in options.items():
            setattr(maker.quiz, key, value)
        for question in maker.quiz.question_list:
            for key, value in dict(text='Question?', after_text='', prompt=True, columns=1,
                                   feedback_right='', feedback_wrong='').items():
                if not hasattr(question, key):
                    setattr(question, key, value)
            for index, item in enumerate(getattr(question, 'items', [])):
                if not hasattr(item, 'symbol'):
                    item.symbol = str(index + 1)
                if not hasattr(item, 'text'):
                    item.text = 'Choice'
                if not hasattr(item, 'feedback'):
                    item.feedback = ''
        maker.language = MetaData(str(ROOT / 'latex/webquiz-english.lang'))
        if options.get('language_name'):
            maker.language.update(MetaData(str(ROOT / ('latex/webquiz-' + options['language_name'] + '.lang'))))
        maker.language.update({
            'no_more': 'Il n’y a plus de questions sans réponse.',
            'please_answer': 'Répondez d’abord à la question : «你好» 🧪',
        })
        maker.number_questions = len(questions)
        maker.number_discussions = len(discussions)
        maker.webquiz_debug = lambda msg: None
        maker.webquiz_error = lambda msg, err: self.fail(f'{msg}: {err}')
        with tempfile.TemporaryDirectory() as directory:
            previous = os.getcwd()
            try:
                os.chdir(directory)
                maker.add_question_javascript()
                script = QuizScript(maker.quiz_specifications, maker.quiz_specifications_key)
                self.generated_header = maker.header
                self.generated_bootstrap = maker.webquiz_init
                maker.quiz_questions = ''
                maker.add_quiz_header_and_questions()
                self.generated_html = maker.quiz_questions
            finally:
                os.chdir(previous)
        return script

    def decode(self, script):
        return decode_specifications(str(script), key=getattr(script, 'key', None))

    def browser(self, script, mode, *, runtime=None, **data):
        if not shutil.which('node'):
            self.skipTest('Node.js is needed for browser-runtime regression tests')
        result = subprocess.run(
            ['node', str(ROOT / 'tests/encoding_runtime.cjs'),
             str(runtime or ROOT / 'javascript/webquiz.js')],
            input=json.dumps({'script': script, 'mode': mode,
                'encryptionKey': getattr(script, 'key', None),
                'fixtureSpecifications': decode_specifications(str(script), key=getattr(script, 'key', None)), **data}),
            text=True, capture_output=True, timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_storage_failures_do_not_prevent_grading_and_completion(self):
        script = self.generate([dict(type='input', comparison='string', answer='école')])
        for failure in ('access', 'quota'):
            with self.subTest(failure=failure):
                self.browser(script, 'storage_failure', answer='école', storageFailure=failure)

    def test_invalid_and_changed_saved_quizzes_are_discarded(self):
        self.browser(self.lifecycle_quiz(), 'invalid_session')

    def test_quizzes_in_different_directories_do_not_share_progress(self):
        script = self.generate([dict(type='input', comparison='string', answer='école')])
        self.browser(script, 'scoped_session', answer='école', pagePath='/first/unicode.html')

    def test_history_navigation_focuses_the_selected_question(self):
        script = self.generate([dict(type='input', comparison='string', answer='x') for _ in range(2)])
        self.browser(script, 'history_focus')

    def test_response_limits_reject_before_completion_and_count_unicode_code_points(self):
        script = self.generate([dict(type='input', comparison='string', answer='x') for _ in range(4)],
            marking_mode='grade', marking_api='/mark', submit_button=True)
        self.browser(script, 'response_limits')

    def test_timed_response_limit_keeps_a_submittable_deadline_snapshot(self):
        script = self.generate([dict(type='input', comparison='string', answer='x') for _ in range(4)],
            marking_mode='grade', marking_api='/mark', submit_button=True, time_limit=1)
        self.browser(script, 'timed_response_limits')

    def test_deadline_crossing_during_submission_keeps_payload_and_saved_answers_consistent(self):
        script = self.generate([dict(type='input', comparison='string', answer='x')],
            marking_mode='grade', marking_api='/mark', submit_button=True, time_limit=1)
        for runtime in (ROOT/'javascript/webquiz.js', ROOT/'javascript/webquiz.min.js'):
            with self.subTest(runtime=runtime.name):
                self.browser(script, 'deadline_crossing_submission', runtime=runtime)

    def test_worker_timeouts_preserve_editable_ungraded_answers_and_allow_retry(self):
        script=self.generate([dict(type='input',comparison='number',answer='2')])
        self.browser(script,'worker_timeout',workerBehavior='manual')

    def test_worker_stale_replies_and_duplicate_checks_are_safe(self):
        script=self.generate([dict(type='input',comparison='number',answer='2')])
        self.browser(script,'worker_stale',workerBehavior='manual')

    def test_worker_queue_starts_each_deadline_only_on_dispatch_and_aborts_old_jobs(self):
        script=self.generate([dict(type='input',comparison='number',answer='2') for _ in range(3)],
                             marking_api='/record',submit_button=True)
        self.browser(script,'worker_queue_deadline',workerBehavior='manual')

    def test_late_numeric_reply_preserves_newer_text_question_feedback(self):
        script=self.generate([dict(type='input',comparison='number',answer='2'),
                              dict(type='input',comparison='string',answer='second')])
        self.browser(script,'worker_feedback_order',workerBehavior='manual')

    def test_worker_submission_timeout_does_not_complete_or_post(self):
        script=self.generate([dict(type='input',comparison='number',answer='2')],marking_api='/record',submit_button=True)
        self.browser(script,'worker_submission',workerBehavior='manual')

    def test_worker_check_cannot_override_the_final_deadline_snapshot(self):
        script=self.generate([dict(type='input',comparison='number',answer='2')],marking_api='/record',submit_button=True,time_limit=1)
        self.browser(script,'worker_deadline',workerBehavior='manual')

    def test_integer_comparison_rejects_truncation_and_preserves_large_integers(self):
        for answer, responses in [('18', [('18', True), ('  +0018 ', True), ('18abc', False),
                                         ('18.9', False), ('18/1', False), ('0x12', False)]),
                                  ('9007199254740993', [('9007199254740993', True),
                                                        ('9007199254740992', False)])]:
            self.browser(self.generate([dict(type='input', comparison='integer', answer=answer)]),
                         'integer', responses=responses)

    def test_multilingual_answers_and_json_escaping(self):
        answers = ['ASCII', 'français — déjà, Noël, cœur', 'Ελληνικά, čeština, 日本語',
                   '你好 🧪 🚀', 'e\u0301', 'Il dit "café" : \\alpha\nà bientôt',
                   ''.join(chr(c) for c in range(0x20, 0x400))]
        questions = [dict(type='input', comparison='string', answer=a) for a in answers]
        script = self.generate(questions)
        self.assertTrue(script.isascii())
        specs = self.decode(script)
        self.assertEqual([q['answer'] for q in specs['questions'][1:]], answers)
        # These exercise both URL-safe substitutions in the browser's atob path.
        self.assertIn('-', script)
        self.assertIn('_', script)
        self.browser(script, 'inputs', answers=answers)

    def test_feedback_is_obfuscated_and_displayed_on_demand(self):
        right = '<p>Bravo, c’est «école» 🧪 !</p><math><mi>x</mi></math>'
        wrong = '<p>Réessayez : \"école\" et \\alpha.</p>'
        single = ['Explication correcte — 日本語', 'Mauvais choix — français']
        multiple = ['Première raison 🧪', 'Deuxième raison é', 'Troisième raison 你好']
        questions = [dict(type='input', comparison='string', answer='école',
                          feedback_right=right, feedback_wrong=wrong),
                     dict(type='single', items=[SimpleNamespace(correct=c, feedback=f)
                                               for c, f in zip(('true', 'false'), single)]),
                     dict(type='multiple', items=[SimpleNamespace(correct=c, feedback=f)
                                                 for c, f in zip(('true', 'false', 'true'), multiple)])]
        script = self.generate(questions)
        for text in [right, wrong, *single, *multiple]:
            self.assertNotIn(text, self.generated_html)
            self.assertNotIn(text, script)
        for qnum in range(1, 4):
            self.assertIn(f'<div id="feedback{qnum}" class="answer" aria-live="polite"></div>', self.generated_html)
        self.assertNotIn('class="feedback"', self.generated_html)
        specs = self.decode(script)
        self.assertIn(right, specs['questions'][1]['feedback']['q1true'])
        self.assertIn(wrong, specs['questions'][1]['feedback']['q1false'])
        for text in multiple:
            self.assertIn(text, specs['questions'][3]['feedback']['q3feedback0'])
        self.browser(script, 'feedback', answer='école')

    def test_specification_is_encrypted_data_without_a_javascript_wrapper(self):
        script = self.generate([dict(type='input', comparison='string', answer='école')])
        self.decode(script)
        self.assertNotIn('WQ.manna', script)
        self.assertTrue(script.startswith('WQ1.'))
        self.browser(script, 'inputs', answers=['école'])

    def test_page_can_load_its_immutable_specification_url(self):
        script = self.generate([dict(type='input', comparison='string', answer='école')])
        self.browser(script, 'inputs', answers=['école'],
                     specificationsUrl='unicode/wq-0123456789abcdef.js')

    def test_failed_specification_load_is_reported(self):
        script = self.generate([dict(type='input', comparison='string', answer='école')])
        for failure in ['http', 'network', 'invalid', 'timeout', 'body-timeout']:
            with self.subTest(failure=failure):
                self.browser(script, 'load_failure', failure=failure)

    def test_missing_or_broken_grading_library_cannot_mark_answers_wrong(self):
        for comparison, answer in [('number', '2'), ('significant', '0.30'), ('complex', '2+3i')]:
            script = self.generate([dict(type='input', comparison=comparison, answer=answer)])
            for failure in ['missing', 'broken', 'pending-error']:
                with self.subTest(comparison=comparison, failure=failure):
                    self.browser(script, 'math_dependency', mathFailure=failure, answer=answer)

    def test_non_math_comparisons_still_work_without_mathjs(self):
        for comparison, answer in [('integer', '2'), ('string', 'école'), ('lowercase', 'école')]:
            with self.subTest(comparison=comparison):
                script = self.generate([dict(type='input', comparison=comparison, answer=answer)])
                self.browser(script, 'inputs', answers=[answer], mathFailure='missing')

    def test_grading_library_loss_after_loading_preserves_grades_and_can_recover(self):
        script = self.generate([dict(type='input', comparison='number', answer='2')])
        self.browser(script, 'lost_math', mathFailure='lost', answer='2')
        self.browser(script, 'lost_math', mathFailure='lost', answer='2', throwAfterLoad=True)

    def test_delayed_timer_uses_only_input_recorded_before_the_deadline(self):
        script = self.lifecycle_quiz(submit_button=True, time_limit=1)
        for before in [False, True]:
            for expiry in ['check', 'input', 'timer', 'submit']:
                with self.subTest(beforeDeadline=before, expiry=expiry):
                    self.browser(script, 'deadline_snapshot', beforeDeadline=before, expiry=expiry)

    def test_case_insensitive_unicode(self):
        script = self.generate([dict(type='input', comparison='lowercase', answer='ÉCOLE')])
        self.assertEqual(self.decode(script)['questions'][1]['answer'], 'école')
        self.browser(script, 'inputs', answers=['ÉcOlE'])

    def test_choices_grading_and_reload_of_zero_index(self):
        questions = [dict(type='single', items=[SimpleNamespace(correct=c)
                                               for c in ('true', 'false', 'false')]),
                     dict(type='multiple', items=[SimpleNamespace(correct=c)
                                                 for c in ('true', 'false', 'true', 'false')])]
        self.browser(self.generate(questions), 'choices')

    def test_timed_unicode_submission_and_date_reload(self):
        script = self.generate([dict(type='input', comparison='string', answer='réponse 🧪')],
                               store='sessionStorage', submit_button=True, time_limit=5,
                               marking_api='https://example.invalid/record')
        result = self.browser(script, 'timed', answer='réponse 🧪', student='Zoë 李 🧪')
        posted = json.loads(result['body'])
        self.assertEqual(posted['ID'], 'Zoë 李 🧪')
        self.assertEqual(posted['results'], 'Zoë 李 🧪, 1, 1')
        self.assertEqual(posted['mode'], 'store')
        specifications = self.decode(script)
        self.assertEqual(posted['quiz_version'], specifications['quizVersion'])
        with tempfile.TemporaryDirectory() as directory:
            api = Path(directory) / 'private'
            api.mkdir(mode=0o700)
            config = dict(format='webquiz-marking', version=1, quiz='unicode',
                          quiz_version=specifications['quizVersion'], marking_mode='store',
                          questions=[{'type': 'input'}])
            key = api / ('unicode-' + config['quiz_version'] + '.json')
            key.write_text(json.dumps(config), encoding='utf-8')
            key.chmod(0o600)
            rcfile = Path(directory) / 'webquizrc'
            rcfile.write_text('')
            recorder = subprocess.run(
                [sys.executable, str(ROOT / 'webquiz/webquiz_record.py'),
                 '--rcfile', str(rcfile), '--api-directory', str(api)],
                input=result['body'], text=True, encoding='utf-8', capture_output=True, cwd=directory,
                env={**os.environ, 'CONTENT_TYPE': 'application/json',
                     'CONTENT_LENGTH': str(len(result['body'].encode('utf-8'))),
                     'REQUEST_METHOD': 'POST', 'QUERY_STRING': ''},
            )
            self.assertEqual(recorder.returncode, 0, recorder.stderr)
            self.assertEqual(json.loads(recorder.stdout.split('\n\n', 1)[1])['status'], 'success')
            recorded = list(csv.reader(io.StringIO((api / 'results/unicode.csv').read_text(encoding='utf-8'))))
            self.assertEqual(recorded[1], ['Zoë 李 🧪', '1', '1'])

    def lifecycle_quiz(self, **options):
        return self.generate([
            dict(type='input', comparison='string', answer='école'),
            dict(type='single', items=[SimpleNamespace(correct=c) for c in ('true', 'false')]),
            dict(type='multiple', items=[SimpleNamespace(correct=c)
                                         for c in ('true', 'false', 'true')]),
        ], **options)

    def test_start_page_locks_navigation_until_start_and_restores_resumed_attempts(self):
        for time_limit in (0, 1):
            for one_page in (False, True):
                for discussion in (False, True):
                    with self.subTest(time=time_limit, one_page=one_page, discussion=discussion):
                        script = self.lifecycle_quiz(submit_button=True, time_limit=time_limit,
                            one_page=one_page, discussions=['Introduction'] if discussion else [])
                        self.browser(script, 'start_gate')

    def test_start_gate_supports_old_html_and_preserves_authored_disabled_fields(self):
        script = self.lifecycle_quiz(submit_button=True, time_limit=1)
        self.browser(script, 'start_gate', legacyNavigation=True, authorDisabled=True)

    def test_external_start_gate_works_without_browser_grading(self):
        script = self.lifecycle_quiz(marking_mode='grade', marking_api='/record', time_limit=1)
        self.browser(script, 'start_gate', mathFailure='missing')

    def test_submit_grades_current_controls_and_prevents_duplicates(self):
        script = self.lifecycle_quiz(submit_button=True, time_limit=5,
                                     marking_api='https://example.invalid/record')
        self.browser(script, 'completion')

    def test_failed_submission_can_retry_without_changing_completed_result(self):
        script = self.lifecycle_quiz(submit_button=True, time_limit=5,
                                     marking_api='https://example.invalid/record')
        for failure in ['application', 'http', 'network', 'json', 'timeout', 'body-timeout']:
            with self.subTest(failure=failure):
                self.browser(script, 'completion', postFailure=failure)
        self.browser(script, 'completion', postFailure='application', retryReload=True)

    def test_expired_reload_submits_saved_choices_without_a_timer_element(self):
        script = self.lifecycle_quiz(submit_button=True, time_limit=5,
                                     marking_api='https://example.invalid/record')
        self.browser(script, 'expired_reload', omitTimer=True)

    def test_quiz_completes_without_a_marking_server(self):
        for one_page in [False, True]:
            with self.subTest(one_page=one_page):
                script = self.lifecycle_quiz(submit_button=True, time_limit=5, one_page=one_page)
                self.browser(script, 'completion')
                self.browser(script, 'local_expiry')

    def test_untimed_submission_does_not_require_a_timer(self):
        script = self.lifecycle_quiz(submit_button=True,
                                     marking_api='https://example.invalid/record')
        self.browser(script, 'completion', omitTimer=True)

    def test_cancelling_early_submission_keeps_quiz_active(self):
        script = self.lifecycle_quiz(submit_button=True, time_limit=5,
                                     marking_api='https://example.invalid/record')
        self.browser(script, 'cancel', confirm=False)

    def test_navigation_without_feedback_and_null_history_state(self):
        for feedback in [False, True]:
            with self.subTest(feedback=feedback):
                self.browser(self.lifecycle_quiz(feedback=feedback), 'navigation')

    def test_cleared_answers_do_not_keep_old_correct_marks(self):
        self.browser(self.lifecycle_quiz(), 'cleared_answers')

    def test_discussion_math_is_typeset_when_navigating_and_survives_missing_mathjax(self):
        headings = ['Powers <math><msup><mi>x</mi><mn>2</mn></msup></math>',
                    'Fractions <math><mfrac><mn>1</mn><mn>2</mn></mfrac></math>',
                    'Plain discussion']
        for language in ('english', 'arabic'):
            with self.subTest(language=language):
                self.browser(self.generate([], discussions=headings, language_name=language),
                             'discussion_headings')

    def test_discussions_empty_quiz_and_hidden_menu(self):
        self.browser(self.generate([], discussions=['Français «你好» 🧪'],
                                   hide_side_menu=True), 'discussion')
        self.browser(self.generate([]), 'empty')

    def test_all_languages_supply_translated_completion_and_loader_messages(self):
        for path in sorted((ROOT / 'latex').glob('webquiz-*.lang')):
            with self.subTest(language=path.stem):
                language = MetaData(path)
                script = self.generate([dict(type='input', comparison='string', answer='oui')],
                                       language_name=path.stem.removeprefix('webquiz-'))
                self.assertEqual(self.decode(script)['words']['quizComplete'], language['quiz_complete'])
                self.browser(script, 'localized_completion', expected=language['quiz_complete']
                    .replace('{score}', '1').replace('{total}', '1'))
                self.browser(script, 'load_failure', failure='network', expectedWarning=language['quiz_load_failed'],
                             loadMessages={'quizLoadFailed': language['quiz_load_failed']})

    def test_older_language_files_use_missing_message_defaults(self):
        # French predates the no_more/please_answer keys. Exercise the real
        # constructor and language reader without requiring a TeX installation.
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            (directory / 'english.lang').write_text(
                'no more = No more questions\nplease answer = Please answer\n', encoding='utf-8')
            (directory / 'french.lang').write_text('answer = Réponse\n', encoding='utf-8')
            def find_language(name):
                return str(directory / name.replace('webquiz-', ''))
            def set_quiz(maker):
                maker.quiz = SimpleNamespace(language='french', discussion_list=[], question_list=[],
                                             marking_mode='store', marking_api='',
                                             web_directory='', api_directory='.webquiz-private')
            with patch('webquiz_makequiz.webquiz_util.kpsewhich', side_effect=find_language), \
                 patch.object(MakeWebQuiz, 'read_xml_file', set_quiz), \
                 patch.multiple(MakeWebQuiz, add_meta_data=lambda self: None,
                                add_question_javascript=lambda self: None,
                                add_side_menu=lambda self: None,
                                add_quiz_header_and_questions=lambda self: None,
                                add_breadcrumbs=lambda self: None):
                maker = MakeWebQuiz(str(directory / 'quiz'), 'quiz.xml',
                                    SimpleNamespace(write_web_page=lambda quiz: ''),
                                    {'webquiz_url': '/WebQuiz'}, None)
            self.assertEqual(maker.language['please_answer'], 'Please answer')
            self.assertEqual(maker.language.answer, 'Réponse')
            self.assertEqual(maker.language['answer'], 'Réponse')

    def test_navigation_keeps_only_the_current_question_visible_as_a_block(self):
        script = self.generate([dict(type='input', comparison='string', answer=a)
                                for a in ['one', 'two']], language_name='arabic')
        for rtl in (False, True):
            self.browser(script, 'block_display', rtl=rtl)

    def test_onepage_shuffling_moves_questions_updates_labels_and_markers(self):
        script = self.generate([dict(type='input', comparison='string', answer=a)
                                for a in ['one', 'two', 'three']],
                               one_page=True, discussions=['Introduction'])
        self.browser(script, 'onepage_order')

    def test_comparisons_ignore_rounding_noise_and_outer_spaces_only(self):
        cases = [
            ('significant', '0.300', [('0.1+0.2', False), ('.3', True), ('3e-1', True), ('0.3004', True), ('0.301', False), ('0.2994', False)]),
            ('significant', '0.97', [('0.971', True), ('0.974', True), ('0.975', False)]),
            ('significant', '2.68', [('2.675', True), ('2.674', False)]),
            ('significant', '1.00e3', [('999.5', True), ('1004', True), ('1005', False)]),
            ('significant', '-0.300', [('-0.1-0.2', False), ('-0.3', True), ('0.3', False), ('-0.301', False)]),
            ('significant', '0.000', [('0', True), ('-0', True), ('0.00001', False)]),
            ('significant', '3/4', [('0.75', True), ('0.751', False), ('3/4', True), ('1-1/4', False)]),
            ('significant', '0.0000120', [('0.00001204', True), ('0.0000121', False)]),
            # A quiz must not do students' calculations for them.
            ('number', '0.3', [('0.3', True), ('+ 0.30 ', True), ('0.1+0.2', False), ('(0.3)', False), ('3/10', False), ('0.300001', False)]),
            ('number', '18', [('18', True), ('18.0', True), ('36/2', False), ('9*2', False)]),
            ('number', '3/4', [('3/4', True), (' 6 / 8 ', True), ('0.75', True), ('1/2+1/4', False), ('1.5/2', False), ('3/0', False)]),
            ('number', '-3/4', [('-3/4', True), ('3/4', False)]),
            ('number', '0.1+0.2', [('0.3', True), ('0.1+0.2', False)]),
            ('number', '0', [('0', True), ('0/5', False), ('0.1+0.2-0.3', False), ('0.0001', False)]),
            ('expression', '0.3', [('0.3', True), ('0.1+0.2', True), ('3/10', True), ('0.300001', False), ('0.1+', False)]),
            ('expression', '0', [('0.1+0.2-0.3', True), ('0.0001', False)]),
            ('complex', '3+3i', [('3+3i', True), ('1+2+3i', False), ('3+1i+2i', False)]),
            ('number', '9007199254740991', [('9007199254740990', False)]),
            ('number', '1.6e-19', [('1.7e-19', False), ('0', False)]),
            ('string', 'New York', [(' New York ', True), ('New  York', False), ('new york', False)]),
            ('lowercase', 'Paris', [('PARIS ', True)]),
            ('normalised', "O'Brien", [(' O\u2019Brien', True)]),
            ('significant', '0.300', [('Infinity', False), ('NaN', False), ('[0.3]', False), ('bad syntax', False)]),
        ]
        for method, answer, responses in cases:
            with self.subTest(method=method, answer=answer):
                script = self.generate([dict(type='input', comparison=method, answer=answer)])
                self.browser(script, 'numeric', responses=responses)

    def test_solutions_do_not_give_away_marks_that_are_being_recorded(self):
        questions = [dict(type='input', comparison='string', answer=a, solutions=f'Because <b>{a}</b>.') for a in ('one', 'two')]
        for after, expected, options in (
                (3, dict(practice=True), {}), (0, dict(practice=True), dict(solution_after=0)),
                (1, dict(practice=True), dict(solution_after=1)), (3, {}, dict(submit_button=True)),
                (3, {}, dict(time_limit=5)), (3, dict(hidden=True), dict(feedback=False))):
            with self.subTest(after=after, **options):
                script = self.generate(questions, **options)
                self.assertIn('<details id="solution1"', self.generated_html)
                self.assertNotIn('Because', self.generated_html)
                self.browser(script, 'solutions', after=after, **expected)
        self.generate([dict(type='input', comparison='string', answer='one')])
        self.assertNotIn('<details', self.generated_html)

    def test_private_quizzes_never_publish_solutions(self):
        script = self.generate([dict(type='input', comparison='string', answer='one', solutions='Private reasoning')],
                               marking_mode='grade', marking_api='https://example.com/mark', submit_button=True, feedback=False)
        self.assertNotIn('Private reasoning', json.dumps(self.decode(script)))
        self.assertNotIn('<details', self.generated_html)

    def test_start_again_clears_only_attempts_that_may_be_restarted(self):
        for finish, options in ((False, {}), (False, dict(submit_button=True)), (True, dict(submit_button=True)),
                                (True, dict(time_limit=5)), (True, dict(time_limit=5, store='session')),
                                (True, dict(submit_button=True, marking_api='https://example.com/record'))):
            with self.subTest(finish=finish, **options):
                self.browser(self.lifecycle_quiz(**options), 'start_again', finish=finish)

    def test_feedback_is_available_once_a_quiz_is_complete(self):
        for options in (dict(time_limit=5), dict(submit_button=True), dict(time_limit=5, one_page=True)):
            with self.subTest(**options):
                self.browser(self.lifecycle_quiz(**options), 'completed_feedback')
        with self.subTest(feedback=False):
            self.browser(self.lifecycle_quiz(time_limit=5, feedback=False), 'completed_feedback', hidden=True)

    def test_shuffled_choices_keep_grading_feedback_and_saved_answers_together(self):
        questions = [dict(type='single', columns=2, items=[SimpleNamespace(correct=c)
                        for c in ('false', 'false', 'true', 'false')]),
                     dict(type='multiple', columns=3, items=[SimpleNamespace(correct=c)
                        for c in ('true', 'false', 'true')])]
        for store in ('local', 'session'):
            for time_limit in (0, 1):
                with self.subTest(store=store, time_limit=time_limit):
                    script = self.generate(questions, shuffle_parts=True, store=store, time_limit=time_limit)
                    self.assertIs(self.decode(script)['shuffleParts'], True)
                    self.browser(script, 'shuffle_parts', randomZero=True)
                    self.browser(script, 'shuffle_parts', randomZero=True, choiceLabels=True)

    def test_labelled_references_use_source_numbers_after_shuffling_and_resume(self):
        script = self.generate([dict(type='input', comparison='string', answer=a)
                                for a in ['addition', 'multiplication', 'subtraction']],
                               discussions=['Introduction'])
        self.browser(script, 'references')
        script = self.generate([dict(type='input', comparison='string', answer=a)
                                for a in ['one', 'two', 'three']])
        self.browser(script, 'selection_resume')

    def test_explicit_question_order_keeps_answers_private(self):
        answers = ['un', 'deux', 'trois', 'quatre']
        script = self.generate([dict(type='input', comparison='string', answer=a)
                                for a in answers], shuffle_questions=True)
        self.browser(script, 'inputs', answers=answers, shuffled=True, order=[4, 3, 2, 1])

    def test_shuffled_one_page_session(self):
        answers = ['un', 'deux', 'trois', 'quatre']
        script = self.generate([dict(type='input', comparison='string', answer=a)
                                for a in answers], shuffle_questions=True, one_page=True)
        self.browser(script, 'inputs', answers=answers, shuffled=True)


if __name__ == '__main__':
    unittest.main()
