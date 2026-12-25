"""Indexed receiver storage, version isolation, crash boundaries and migration."""
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
import webquiz_record as recorder


def local(attempt='attempt-0001', student='Chloé'):
    value = dict(quiz='quiz', columns=['Student', 'Q1', 'Total'], values=[student, 1, 1])
    if attempt is not None:
        value['attempt_id'] = attempt
    return value


def old_digest(value):
    return hashlib.sha256(json.dumps(dict(columns=value['columns'], values=value['values']),
        ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()


class RecorderStorageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='webquiz-indexed-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.results = self.root / 'results'
        self.results.mkdir()
        self.api = self.root / 'api'
        self.api.mkdir()

    def record(self, value=None, configured=False):
        return recorder.record_results(value or local(), self.results,
            api_directory=self.api if configured else None)

    def rows(self, relative='quiz.csv'):
        with (self.results / relative).open(encoding='utf-8', newline='') as source:
            return list(csv.reader(source))

    def config(self, version, count):
        value = dict(format='webquiz-marking', version=1, marking_mode='grade', quiz='quiz',
                     quiz_version=version, questions=[dict(type='input', comparison='string', answer='yes')
                                                    for _ in range(count)])
        (self.api / ('quiz-' + version + '.json')).write_text(json.dumps(value))
        return dict(mode='grade', quiz='quiz', quiz_version=version, ID='student',
                    attempt_id='attempt-' + version[:8], answers=['yes'] * count)

    def legacy(self, *, pending=False, partial=None, committed_size=True):
        value = local()
        contents = recorder._csv_text(value['columns'], value['values'], include_header=True).encode('utf-8')
        if pending:
            journal = dict(version=1, attempts={}, pending=dict(offset=0,
                csv_text=contents.decode('utf-8'), attempt_id=value['attempt_id'], payload_hash=old_digest(value)))
            written = contents if partial is None else contents[:partial]
            size = 0
        else:
            journal = dict(version=1, attempts={value['attempt_id']: old_digest(value)}, pending=None)
            written, size = contents, len(contents)
        if committed_size:
            journal['committed_size'] = size
        (self.results / 'quiz.csv').write_bytes(written)
        path = self.results / 'quiz.attempts.json'
        path.write_text(json.dumps(journal), encoding='utf-8')
        return path.read_bytes(), contents

    def test_different_counts_accept_both_version_arrival_orders(self):
        for first, second in [('a', 'b'), ('b', 'a')]:
            with self.subTest(first=first), tempfile.TemporaryDirectory(dir=self.root) as temporary:
                self.results = Path(temporary)
                values = {letter: self.config(letter * 64, count) for letter, count in [('a', 1), ('b', 2)]}
                self.assertTrue(self.record(values[first], configured=True))
                self.assertTrue(self.record(values[second], configured=True))
                self.assertFalse(self.record(values[first], configured=True))
                self.assertFalse(self.record(values[second], configured=True))
                self.assertEqual(len(self.rows()), 2)
                self.assertEqual(len(self.rows('quiz.versions/' + second * 64 + '.csv')), 2)
                self.assertEqual(self.rows()[1][2], first * 64)

    def test_same_header_versions_still_have_separate_exports(self):
        first, second = self.config('a' * 64, 1), self.config('b' * 64, 1)
        self.record(first, configured=True)
        self.record(second, configured=True)
        self.assertEqual(self.rows()[1][2], 'a' * 64)
        self.assertEqual(self.rows('quiz.versions/' + 'b' * 64 + '.csv')[1][2], 'b' * 64)

    def test_attempt_ids_keep_global_conflict_behavior_across_versions(self):
        first, second = self.config('a' * 64, 1), self.config('b' * 64, 2)
        second['attempt_id'] = first['attempt_id']
        self.record(first, configured=True)
        with self.assertRaisesRegex(ValueError, 'reused with different'):
            self.record(second, configured=True)
        with sqlite3.connect(self.results / 'quiz.sqlite3') as database:
            self.assertEqual(database.execute('SELECT COUNT(*) FROM submissions').fetchone()[0], 1)

    def test_commit_before_export_survives_request_failure(self):
        original = recorder._export_stream
        calls = 0
        def interrupted(*arguments):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError('interrupted after database commit')
            return original(*arguments)
        with patch.object(recorder, '_export_stream', side_effect=interrupted), self.assertRaises(OSError):
            self.record()
        with sqlite3.connect(self.results / 'quiz.sqlite3') as database:
            self.assertEqual(database.execute('SELECT COUNT(*) FROM submissions').fetchone()[0], 1)
        self.assertFalse(self.record())
        self.assertEqual(len(self.rows()), 2)

    def test_failed_database_commit_rolls_back_before_csv_append(self):
        self.record()
        original = recorder._commit_database
        def interrupted(database):
            if database.execute('SELECT COUNT(*) FROM submissions').fetchone()[0] == 2:
                raise OSError('interrupted before database commit')
            original(database)
        with patch.object(recorder, '_commit_database', side_effect=interrupted), self.assertRaises(OSError):
            self.record(local('attempt-0002'))
        self.assertEqual(len(self.rows()), 2)
        self.assertTrue(self.record(local('attempt-0002')))
        self.assertEqual(len(self.rows()), 3)

    def test_checkpoint_commit_error_after_export_retains_recoverable_record(self):
        self.record()
        original = recorder._commit_database
        def interrupted(database):
            if database.execute('SELECT exported_sequence FROM streams').fetchone()[0] == 2:
                raise OSError('export checkpoint commit failed')
            original(database)
        with patch.object(recorder, '_commit_database', side_effect=interrupted), self.assertRaises(OSError):
            self.record(local('attempt-0002'))
        self.assertEqual(len(self.rows()), 3)
        self.assertFalse(self.record(local('attempt-0002')))
        self.assertEqual(len(self.rows()), 3)

    def test_migration_preserves_original_journal_and_exact_csv_history(self):
        original, contents = self.legacy()
        self.assertFalse(self.record())
        self.assertEqual((self.results / 'quiz.attempts.json').read_bytes(), original)
        self.assertEqual((self.results / 'quiz.csv').read_bytes(), contents)
        with sqlite3.connect(self.results / 'quiz.sqlite3') as database:
            self.assertEqual(database.execute('SELECT legacy_csv FROM streams').fetchone()[0], contents)
            self.assertEqual(database.execute('SELECT COUNT(*) FROM legacy_attempts').fetchone()[0], 1)
        self.assertTrue(self.record(local('attempt-0002')))
        self.assertEqual(len(self.rows()), 3)
        self.assertEqual((self.results / 'quiz.attempts.json').read_bytes(), original)

    def test_migration_of_old_journal_without_size_preserves_retry(self):
        original, _ = self.legacy(committed_size=False)
        self.assertFalse(self.record())
        self.assertEqual((self.results / 'quiz.attempts.json').read_bytes(), original)

    def test_migration_recovers_partial_utf8_and_complete_pending_appends(self):
        for partial in (0, 23, None):
            with self.subTest(partial=partial), tempfile.TemporaryDirectory(dir=self.root) as temporary:
                self.results = Path(temporary)
                original, contents = self.legacy(pending=True, partial=partial)
                self.assertFalse(self.record())
                self.assertEqual((self.results / 'quiz.csv').read_bytes(), contents)
                self.assertEqual((self.results / 'quiz.attempts.json').read_bytes(), original)

    def test_conflicting_pending_legacy_tail_is_not_modified(self):
        original, _ = self.legacy(pending=True, partial=5)
        with (self.results / 'quiz.csv').open('ab') as output:
            output.write(b'wrong tail')
        before = (self.results / 'quiz.csv').read_bytes()
        with self.assertRaisesRegex(OSError, 'changed during a pending'):
            self.record()
        self.assertEqual((self.results / 'quiz.csv').read_bytes(), before)
        self.assertEqual((self.results / 'quiz.attempts.json').read_bytes(), original)

    def test_legacy_csv_without_journal_keeps_all_rows(self):
        contents = b'Student,Q1,Total\nPrevious,1,1'
        (self.results / 'quiz.csv').write_bytes(contents)
        self.assertTrue(self.record())
        self.assertTrue((self.results / 'quiz.csv').read_bytes().startswith(contents + b'\r\n'))
        self.assertEqual(len(self.rows()), 3)

    def test_empty_legacy_csv_without_committed_attempts_can_be_initialized(self):
        for with_journal in (False, True):
            with self.subTest(with_journal=with_journal), tempfile.TemporaryDirectory(dir=self.root) as temporary:
                self.results = Path(temporary)
                (self.results / 'quiz.csv').write_bytes(b'')
                if with_journal:
                    (self.results / 'quiz.attempts.json').write_text(json.dumps(
                        dict(version=1, attempts={}, pending=None, committed_size=0)))
                self.assertTrue(self.record())
                self.assertFalse(self.record())
                self.assertEqual(len(self.rows()), 2)

    def test_configured_migration_does_not_guess_historical_version(self):
        original, contents = self.legacy()
        self.assertTrue(self.record(self.config('b' * 64, 2), configured=True))
        self.assertEqual((self.results / 'quiz.csv').read_bytes(), contents)
        self.assertEqual(len(self.rows('quiz.versions/' + 'b' * 64 + '.csv')), 2)
        self.assertEqual((self.results / 'quiz.attempts.json').read_bytes(), original)

    def test_migrated_attempt_ids_cannot_be_reused_with_changed_results(self):
        self.legacy()
        with self.assertRaisesRegex(ValueError, 'reused with different'):
            self.record(local(student='Different'))
        self.assertEqual(len(self.rows()), 2)

    def test_missing_database_never_reimports_stale_legacy_journal(self):
        self.legacy()
        self.record(local('attempt-0002'))
        (self.results / 'quiz.sqlite3').unlink()
        before = (self.results / 'quiz.csv').read_bytes()
        with self.assertRaisesRegex(OSError, 'database is missing'):
            self.record(local('attempt-0002'))
        self.assertFalse((self.results / 'quiz.sqlite3').exists())
        self.assertEqual((self.results / 'quiz.csv').read_bytes(), before)

    def test_changed_or_deleted_legacy_journal_fails_after_migration(self):
        self.legacy()
        self.record()
        path = self.results / 'quiz.attempts.json'
        path.write_text('{}')
        with self.assertRaisesRegex(OSError, 'changed after migration'):
            self.record(local('attempt-0002'))
        path.unlink()
        with self.assertRaisesRegex(OSError, 'changed after migration'):
            self.record(local('attempt-0002'))

    def test_complete_backup_can_be_copied_with_new_file_timestamps(self):
        self.legacy()
        self.record(local('attempt-0002'))
        copied = self.root / 'copied'
        shutil.copytree(self.results, copied, copy_function=shutil.copyfile)
        self.results = copied
        self.assertFalse(self.record(local('attempt-0002')))
        self.assertFalse(self.record())
        self.assertTrue(self.record(local('attempt-0003')))
        self.assertEqual(len(self.rows()), 4)

    def test_invalid_historical_data_fails_without_overwriting_it(self):
        for content, journal in [(b'\xff', '{}'), (b'Student,Q1,Total\nx,1,1\n', '{broken')]:
            with self.subTest(content=content), tempfile.TemporaryDirectory(dir=self.root) as temporary:
                self.results = Path(temporary)
                (self.results / 'quiz.csv').write_bytes(content)
                (self.results / 'quiz.attempts.json').write_text(journal)
                with self.assertRaises(OSError):
                    self.record()
                self.assertEqual((self.results / 'quiz.csv').read_bytes(), content)
                self.assertEqual((self.results / 'quiz.attempts.json').read_text(), journal)

    def test_nonregular_and_symlink_state_paths_are_rejected(self):
        outside = self.root / 'outside'
        outside.write_bytes(b'private sentinel')
        for filename in ('quiz.sqlite3', 'quiz.sqlite3-journal', 'quiz.sqlite3-wal',
                         'quiz.sqlite3-shm', 'quiz.sqlite3.state', 'quiz.lock', 'quiz.csv',
                         'quiz.attempts.json'):
            with self.subTest(filename=filename), tempfile.TemporaryDirectory(dir=self.root) as temporary:
                self.results = Path(temporary)
                (self.results / filename).symlink_to(outside)
                with self.assertRaises(OSError):
                    self.record()
                self.assertEqual(outside.read_bytes(), b'private sentinel')
        with tempfile.TemporaryDirectory(dir=self.root) as temporary:
            self.results = Path(temporary)
            os.mkfifo(self.results / 'quiz.sqlite3')
            with self.assertRaises(OSError):
                self.record()

    def test_export_subdirectory_symlink_is_rejected(self):
        self.record(self.config('a' * 64, 1), configured=True)
        target = self.root / 'outside-exports'
        target.mkdir()
        (self.results / 'quiz.versions').symlink_to(target, target_is_directory=True)
        with self.assertRaisesRegex(OSError, 'must not be a symlink'):
            self.record(self.config('b' * 64, 2), configured=True)
        self.assertEqual(list(target.iterdir()), [])

    def test_private_permissions_and_marker_mismatch(self):
        self.results.chmod(0o777)
        self.record()
        self.assertEqual(self.results.stat().st_mode & 0o777, 0o700)
        for filename in ('quiz.sqlite3', 'quiz.sqlite3.state', 'quiz.lock', 'quiz.csv'):
            self.assertEqual((self.results / filename).stat().st_mode & 0o777, 0o600)
        (self.results / 'quiz.sqlite3.state').write_text('different generation')
        with self.assertRaisesRegex(OSError, 'do not match'):
            self.record()

    def test_interrupted_marker_install_leaves_no_partial_final_marker(self):
        marker = self.results / 'quiz.sqlite3.state'
        def interrupted(source, destination):
            self.assertEqual(Path(destination), marker)
            self.assertFalse(marker.exists())
            with sqlite3.connect(self.results / 'quiz.sqlite3') as database:
                expected = database.execute("SELECT value FROM metadata WHERE key='generation'").fetchone()[0]
            self.assertEqual(Path(source).read_bytes(), expected.encode('ascii'))
            self.assertEqual(Path(source).stat().st_mode & 0o777, 0o600)
            raise OSError('interrupted before atomic marker install')
        with patch.object(recorder.os, 'link', side_effect=interrupted), self.assertRaisesRegex(OSError, 'interrupted'):
            self.record()
        self.assertFalse(marker.exists())
        self.assertTrue((self.results / 'quiz.sqlite3').exists())
        self.assertEqual(list(self.results.glob('.webquiz-state-*')), [])
        self.assertTrue(self.record())
        self.assertFalse(self.record())
        self.assertEqual(len(self.rows()), 2)

    def test_marker_install_never_overwrites_an_existing_marker(self):
        for matching in (True, False):
            with self.subTest(matching=matching), tempfile.TemporaryDirectory(dir=self.root) as temporary:
                self.results = Path(temporary)
                marker = self.results / 'quiz.sqlite3.state'
                original = None
                def raced(source, destination):
                    nonlocal original
                    original = Path(source).read_bytes() if matching else b'another database generation'
                    marker.write_bytes(original)
                    raise FileExistsError('marker already installed')
                with patch.object(recorder.os, 'link', side_effect=raced):
                    if matching:
                        self.assertTrue(self.record())
                    else:
                        with self.assertRaisesRegex(OSError, 'do not match'):
                            self.record()
                self.assertEqual(marker.read_bytes(), original)
                self.assertEqual(list(self.results.glob('.webquiz-state-*')), [])
                if matching:
                    with patch.object(recorder.os, 'link', side_effect=AssertionError('existing marker replaced')):
                        self.assertFalse(self.record())

    def test_large_history_uses_indexed_lookups_without_json_replay(self):
        self.record()
        with patch.object(recorder, '_read_journal', side_effect=AssertionError('migration repeated')), \
             patch.object(recorder.json, 'dump', side_effect=AssertionError('whole-history JSON rewrite')):
            for index in range(2, 302):
                self.record(local(f'attempt-{index:08d}'))
            self.assertFalse(self.record())
        self.assertFalse((self.results / 'quiz.attempts.json').exists())
        with sqlite3.connect(self.results / 'quiz.sqlite3') as database:
            plan = database.execute('EXPLAIN QUERY PLAN SELECT digest FROM submissions WHERE attempt_id=?',
                                    ('attempt-0001',)).fetchall()
            self.assertTrue(any('SEARCH' in row[3] and 'INDEX' in row[3] for row in plan), plan)
            self.assertEqual(database.execute('SELECT COUNT(*) FROM submissions').fetchone()[0], 301)

    def test_concurrent_versions_and_retries_preserve_each_export(self):
        values = [self.config('a' * 64, 1), self.config('b' * 64, 2)] * 3
        script = '''import json,sys
sys.path.insert(0,sys.argv[1])
import webquiz_record as recorder
print(json.dumps(recorder.record_results(json.loads(sys.argv[4]),sys.argv[2],api_directory=sys.argv[3])))
'''
        processes = [subprocess.Popen([sys.executable, '-B', '-c', script, str(ROOT / 'webquiz'),
            str(self.results), str(self.api), json.dumps(value)], stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True) for value in values]
        accepted = []
        for process in processes:
            output, error = process.communicate(timeout=20)
            self.assertEqual(process.returncode, 0, error)
            accepted.append(json.loads(output))
        self.assertEqual(accepted.count(True), 2)
        self.assertEqual(accepted.count(False), 4)
        self.assertEqual(len(self.rows()), 2)
        others = list((self.results / 'quiz.versions').glob('*.csv'))
        self.assertEqual(len(others), 1)
        with others[0].open(newline='', encoding='utf-8') as source:
            self.assertEqual(len(list(csv.reader(source))), 2)


if __name__ == '__main__':
    unittest.main()
