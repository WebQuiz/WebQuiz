"""Retries must not append the same identified attempt more than once."""
from contextlib import chdir, redirect_stdout
import csv
import importlib.util
import io
import json
import os
import sqlite3
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'webquiz'))
SPEC = importlib.util.spec_from_file_location('webquiz_dedup_recorder', ROOT/'webquiz/webquiz_record.py')
recorder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(recorder)

PROCESS = r'''
import importlib.util,json,sys
from pathlib import Path
# Match direct script execution: recorder dependencies live beside its source.
sys.path.insert(0,str(Path(sys.argv[1]).resolve().parent))
spec=importlib.util.spec_from_file_location('recorder',sys.argv[1])
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
print(json.dumps(m.record_results(json.loads(sys.argv[3]),sys.argv[2])))
'''


def payload(attempt='attempt-0001', name='quiz', student='Chloé, "A"\nLaboratory #1'):
    value=dict(quiz=name,columns=['Student','Q1','Q2','Total'],values=[student,1,0,1])
    if attempt is not None:
        value['attempt_id']=attempt
    return value


class SubmissionDedupTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory(prefix='webquiz-dedup-')
        self.addCleanup(self.temporary.cleanup)
        self.directory=Path(self.temporary.name)

    def record(self,value):
        return recorder.record_results(value,self.directory)

    def rows(self,name='quiz'):
        with (self.directory/(name+'.csv')).open(newline='',encoding='utf-8') as source:
            return list(csv.reader(source))

    def journal(self,name='quiz'):
        with sqlite3.connect(self.directory/(name+'.sqlite3')) as database:
            attempts=dict(database.execute('SELECT attempt_id,digest FROM submissions WHERE attempt_id IS NOT NULL'))
            pending=database.execute('''SELECT submissions.sequence FROM submissions JOIN streams USING(stream)
                WHERE sequence > exported_sequence LIMIT 1''').fetchone()
            return dict(attempts=attempts,pending=pending)

    def test_duplicate_acknowledgements_keep_one_unicode_csv_row(self):
        value=payload()
        self.assertTrue(self.record(value))
        self.assertFalse(self.record(value))
        self.assertFalse(self.record(json.loads(json.dumps(value))))
        self.assertEqual(self.rows(),[value['columns'],list(map(str,value['values']))])
        state=self.journal()
        self.assertIsNone(state['pending'])
        self.assertEqual(len(state['attempts']),1)
        self.assertEqual((self.directory/'quiz.sqlite3').stat().st_mode & 0o777,0o600)
        self.assertFalse((self.directory/'quiz.attempts.json').exists())
        self.assertFalse(list(self.directory.glob('.webquiz-attempts-*')))

    def test_new_ids_are_separate_attempts_even_for_identical_student_and_scores(self):
        first=payload('attempt-0001')
        second=payload('attempt-0002')
        self.assertTrue(self.record(first))
        self.assertTrue(self.record(second))
        self.assertEqual(len(self.rows()),3)
        self.assertEqual(set(self.journal()['attempts']),{'attempt-0001','attempt-0002'})

    def test_same_id_is_independent_for_different_quizzes(self):
        self.assertTrue(self.record(payload(name='first')))
        self.assertTrue(self.record(payload(name='second')))
        self.assertEqual(len(self.rows('first')),2)
        self.assertEqual(len(self.rows('second')),2)

    def test_missing_or_empty_csv_never_acknowledges_an_existing_journal(self):
        for missing in (True,False):
            for attempt in ('attempt-0001','attempt-0002'):
                with self.subTest(missing=missing,attempt=attempt):
                    name='case-'+str(missing)+'-'+attempt
                    original=payload(name=name)
                    self.record(original)
                    source=self.directory/(name+'.csv')
                    if missing:
                        source.unlink()
                    else:
                        source.write_bytes(b'')
                    journal_path=self.directory/(name+'.sqlite3')
                    before=journal_path.read_bytes()
                    with self.assertRaisesRegex(OSError,'CSV is missing'):
                        self.record(payload(attempt,name=name))
                    self.assertFalse(source.exists()) if missing else self.assertEqual(source.read_bytes(),b'')
                    self.assertEqual(journal_path.read_bytes(),before)

    def test_a_csv_truncated_to_a_valid_header_is_not_silently_reused(self):
        self.record(payload())
        source=self.directory/'quiz.csv'
        source.write_text('Student,Q1,Q2,Total\r\n',encoding='utf-8',newline='')
        before=source.read_bytes()
        journal_path=self.directory/'quiz.sqlite3'
        journal_before=journal_path.read_bytes()
        for attempt in ('attempt-0001','attempt-0002'):
            with self.subTest(attempt=attempt),self.assertRaisesRegex(OSError,'truncated'):
                self.record(payload(attempt))
        self.assertEqual(source.read_bytes(),before)
        self.assertEqual(journal_path.read_bytes(),journal_before)

    def test_older_journal_without_a_size_still_rejects_a_missing_csv(self):
        path=self.directory/'quiz.attempts.json'
        state=dict(version=1,attempts={'attempt-0001':'a'*64},pending=None)
        path.write_text(json.dumps(state))
        with self.assertRaisesRegex(OSError,'CSV is missing'):
            self.record(payload())

    def test_conflicting_reuse_does_not_modify_existing_files(self):
        self.record(payload())
        before={p.name:p.read_bytes() for p in self.directory.iterdir()}
        changed=payload(student='Another student')
        with self.assertRaisesRegex(ValueError,'reused with different'):
            self.record(changed)
        self.assertEqual({p.name:p.read_bytes() for p in self.directory.iterdir()},before)

    def test_invalid_attempt_ids_are_rejected_without_creating_outputs(self):
        for attempt in (None,False,7,[],{},'short','a'*129,'../../../path','à'*8,'bad\nidentifier'):
            with self.subTest(attempt=attempt):
                value=payload()
                value['attempt_id']=attempt
                with self.assertRaisesRegex(ValueError,'identifier'):
                    self.record(value)
                self.assertEqual(list(self.directory.iterdir()),[])

    def test_legacy_requests_still_append_each_time(self):
        value=payload(None)
        self.assertTrue(self.record(value))
        self.assertTrue(self.record(value))
        self.assertEqual(len(self.rows()),3)
        self.assertFalse((self.directory/'quiz.attempts.json').exists())
        # The older comma-separated protocol remains accepted as well.
        legacy={'quiz':'old','ID':'Alpha, Beta','headers':'Student, Q1, Total',
                'results':'Alpha, Beta, 1, 1'}
        self.record(legacy)
        self.record(legacy)
        self.assertEqual(self.rows('old'),[['Student','Q1','Total'],['Alpha, Beta','1','1'],['Alpha, Beta','1','1']])

    def test_partial_utf8_append_is_completed_once_before_retry(self):
        original=recorder._append_bytes
        def partial(quiz,contents):
            raw=bytes(contents)
            boundary=raw.index(b'\xc3')+1
            quiz.seek(0,os.SEEK_END)
            quiz.write(raw[:boundary])
            quiz.flush()
            os.fsync(quiz.fileno())
            raise OSError('process interrupted during UTF-8 write')
        value=payload()
        with patch.object(recorder,'_append_bytes',side_effect=partial), \
             self.assertRaisesRegex(OSError,'interrupted'):
            self.record(value)
        self.assertIsNotNone(self.journal()['pending'])
        self.assertFalse(self.record(value))
        self.assertEqual(self.rows(),[value['columns'],list(map(str,value['values']))])
        self.assertIsNone(self.journal()['pending'])
        self.assertFalse(self.record(value))

    def test_full_append_followed_by_journal_commit_failure_does_not_duplicate(self):
        def fail_commit(*arguments):
            raise OSError('commit failed after CSV append')
        value=payload()
        with patch.object(recorder,'_finish_export',side_effect=fail_commit), \
             self.assertRaisesRegex(OSError,'commit failed'):
            self.record(value)
        self.assertEqual(len(self.rows()),2)
        self.assertIsNotNone(self.journal()['pending'])
        self.assertFalse(self.record(value))
        self.assertEqual(len(self.rows()),2)
        self.assertIsNone(self.journal()['pending'])

    def test_lost_ack_after_durable_commit_also_does_not_duplicate(self):
        original=recorder._finish_export
        def fail_after_commit(*arguments):
            original(*arguments)
            raise OSError('response was lost after commit')
        value=payload()
        with patch.object(recorder,'_finish_export',side_effect=fail_after_commit), \
             self.assertRaisesRegex(OSError,'response was lost'):
            self.record(value)
        self.assertIsNone(self.journal()['pending'])
        self.assertFalse(self.record(value))
        self.assertEqual(len(self.rows()),2)

    def test_conflicting_csv_tail_is_not_guessed_at_or_modified(self):
        def partial(quiz,contents):
            quiz.write(bytes(contents)[:5]);quiz.flush()
            raise OSError('interrupted')
        value=payload()
        with patch.object(recorder,'_append_bytes',side_effect=partial),self.assertRaises(OSError):
            self.record(value)
        with (self.directory/'quiz.csv').open('ab') as output:
            output.write(b' unexpected edit')
        before={p.name:p.read_bytes() for p in self.directory.iterdir()}
        with self.assertRaisesRegex(OSError,'changed during a pending'):
            self.record(value)
        self.assertEqual({p.name:p.read_bytes() for p in self.directory.iterdir()},before)

    def test_a_legacy_request_recovers_prior_pending_attempt_before_appending(self):
        value=payload()
        def partial(quiz,contents):
            quiz.write(bytes(contents)[:5]);quiz.flush()
            raise OSError('interrupted')
        with patch.object(recorder,'_append_bytes',side_effect=partial),self.assertRaises(OSError):
            self.record(value)
        old=payload(None,student='Legacy student')
        self.assertTrue(self.record(old))
        self.assertEqual(len(self.rows()),3)
        self.assertEqual(self.rows()[1][0],value['values'][0])
        self.assertEqual(self.rows()[2][0],'Legacy student')
        self.assertFalse(self.record(value))
        self.assertEqual(len(self.rows()),3)

    def test_mismatched_headers_do_not_update_the_journal_or_csv(self):
        self.record(payload())
        before={p.name:p.read_bytes() for p in self.directory.iterdir()}
        changed=dict(quiz='quiz',attempt_id='attempt-0002',columns=['Student','Q1','Total'],values=['Alice',1,1])
        with self.assertRaisesRegex(ValueError,'columns'):
            self.record(changed)
        self.assertEqual({p.name:p.read_bytes() for p in self.directory.iterdir()},before)

    def test_existing_valid_csv_without_a_trailing_newline_is_preserved(self):
        (self.directory/'quiz.csv').write_text('Student,Q1,Q2,Total\nAlice,1,0,1',encoding='utf-8')
        self.record(payload())
        self.assertEqual(len(self.rows()),3)
        self.assertEqual(self.rows()[1],['Alice','1','0','1'])

    def concurrent_records(self,values):
        processes=[]
        for value in values:
            processes.append(subprocess.Popen([sys.executable,'-c',PROCESS,
                str(ROOT/'webquiz/webquiz_record.py'),str(self.directory),json.dumps(value)],
                text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'}))
        results=[]
        for process in processes:
            output,error=process.communicate(timeout=20)
            self.assertEqual(process.returncode,0,error)
            results.append(json.loads(output))
        return results

    def test_concurrent_retries_have_one_header_and_one_result(self):
        value=payload()
        results=self.concurrent_records([value]*8)
        self.assertEqual(results.count(True),1)
        self.assertEqual(results.count(False),7)
        self.assertEqual(self.rows(),[value['columns'],list(map(str,value['values']))])

    def test_concurrent_distinct_ids_preserve_every_attempt_and_one_header(self):
        values=[payload('attempt-'+str(index).zfill(4)) for index in range(8)]
        self.assertEqual(self.concurrent_records(values),[True]*8)
        self.assertEqual(len(self.rows()),9)
        self.assertEqual(len(self.journal()['attempts']),8)
        for value in values:
            self.assertFalse(self.record(value))
        self.assertEqual(len(self.rows()),9)

    def test_invalid_journal_fails_without_rewriting_either_file(self):
        self.record(payload())
        path=self.directory/'quiz.attempts.json'
        for invalid in ('{broken JSON',json.dumps({'version':True,'attempts':{},'pending':None})):
            with self.subTest(invalid=invalid):
                path.write_text(invalid)
                before={p.name:p.read_bytes() for p in self.directory.iterdir()}
                with self.assertRaisesRegex(OSError,'journal'):
                    self.record(payload('attempt-0002'))
                self.assertEqual({p.name:p.read_bytes() for p in self.directory.iterdir()},before)

    def test_duplicate_cgi_requests_both_return_success(self):
        encoded=json.dumps(payload(), ensure_ascii=False).encode('utf-8')
        config = dict(format='webquiz-marking', version=1, quiz='quiz',
                      quiz_version='a'*64, marking_mode='store',
                      questions=[{'type':'input'}, {'type':'input'}])
        api = self.directory/'.webquiz-private'
        api.mkdir()
        (api/'quiz.json').write_text(json.dumps(config))
        with chdir(self.directory):
            for _ in range(2):
                with patch.dict(os.environ,{'CONTENT_LENGTH':str(len(encoded)), 'CONTENT_TYPE':'application/json',
                                           'REQUEST_METHOD':'POST', 'QUERY_STRING':''}), \
                     patch.object(recorder.sys,'stdin',SimpleNamespace(buffer=io.BytesIO(encoded))), \
                     redirect_stdout(io.StringIO()) as output:
                    recorder.main([])
                self.assertNotIn('Status: 400',output.getvalue())
                self.assertEqual(json.loads(output.getvalue().split('\n\n',1)[1])['status'],'success')
            with Path('.webquiz-private/results/quiz.csv').open(newline='',encoding='utf-8') as source:
                self.assertEqual(len(list(csv.reader(source))),2)


if __name__=='__main__':
    unittest.main()
