#!/usr/bin/env python3

r'''
------------------------------------------------------------------------------
    webquiz_record | Online quizzes generated from LaTeX using python and TeX4ht
                   | Example cgi script for recording quiz results
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL)
                  http://www.gnu.org/licenses/

    This file is part of the WebQuiz system.

    <andrew.mathas@gmail.com>
------------------------------------------------------------------------------
'''

import argparse
import csv
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import tempfile

from webquiz_grading import MAX_REQUEST_BYTES, MAX_TEXT


_ATTEMPT_ID = re.compile(r'[A-Za-z0-9._-]{8,128}\Z')
_DIGEST = re.compile(r'[0-9a-f]{64}\Z')


def _sync_directory(directory):
    """Persist a newly created state/export directory entry before acknowledgement."""
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _read_journal(path):
    """Read the old JSON format once, during migration; never rewrite it."""
    try:
        with _private_file(path, os.O_RDONLY, 'rb') as source:
            journal = json.load(source)
    except FileNotFoundError:
        return {'version': 1, 'attempts': {}, 'pending': None, 'committed_size': 0}
    except (UnicodeError, ValueError) as error:
        raise OSError('Invalid quiz attempt journal') from error
    if (not isinstance(journal, dict) or type(journal.get('version')) is not int or journal.get('version') != 1 or
            not isinstance(journal.get('attempts'), dict) or 'pending' not in journal):
        raise OSError('Invalid quiz attempt journal')
    committed_size = journal.get('committed_size', 0)
    if type(committed_size) is not int or committed_size < 0:
        raise OSError('Invalid quiz attempt journal size')
    for attempt, digest in journal['attempts'].items():
        if (not isinstance(attempt, str) or not _ATTEMPT_ID.fullmatch(attempt) or
                not isinstance(digest, str) or not _DIGEST.fullmatch(digest)):
            raise OSError('Invalid quiz attempt journal')
    pending = journal['pending']
    if pending is not None:
        if (not isinstance(pending, dict) or type(pending.get('offset')) is not int or
                pending['offset'] < committed_size or not isinstance(pending.get('csv_text'), str) or
                not pending['csv_text'].endswith('\n') or
                not isinstance(pending.get('attempt_id'), str) or
                not _ATTEMPT_ID.fullmatch(pending['attempt_id']) or
                not isinstance(pending.get('payload_hash'), str) or
                not _DIGEST.fullmatch(pending['payload_hash'])):
            raise OSError('Invalid pending quiz attempt')
        existing = journal['attempts'].get(pending['attempt_id'])
        if existing is not None:
            raise OSError('Quiz attempt is both committed and pending')
    return journal


def _append_bytes(quiz, contents):
    """Complete and fsync one CSV append while the caller holds the lock."""
    quiz.seek(0, os.SEEK_END)
    remaining = memoryview(contents)
    while remaining:
        count = quiz.write(remaining)
        if not count:
            raise OSError('Unable to append quiz results')
        remaining = remaining[count:]
    quiz.flush()
    os.fsync(quiz.fileno())


def _recover_legacy_pending(quiz, journal):
    """Complete an interrupted append exactly once, including partial UTF-8."""
    pending = journal['pending']
    if pending is None:
        return
    try:
        expected = pending['csv_text'].encode('utf-8')
    except UnicodeError as error:
        raise OSError('Invalid pending quiz attempt') from error
    quiz.seek(0, os.SEEK_END)
    size = quiz.tell()
    offset = pending['offset']
    if offset > size or size - offset > len(expected):
        raise OSError('Quiz CSV changed during a pending append')
    quiz.seek(offset)
    current = quiz.read(len(expected) + 1)
    if not expected.startswith(current):
        raise OSError('Quiz CSV changed during a pending append')
    # If the append completed before a crash or lost acknowledgement, do not
    # repeat it. A partial append resumes from the exact byte boundary.
    _append_bytes(quiz, expected[len(current):])
    journal['committed_size'] = quiz.seek(0, os.SEEK_END)
    journal['attempts'][pending['attempt_id']] = pending['payload_hash']
    journal['pending'] = None


def _existing_header(quiz):
    quiz.seek(0)
    text = io.TextIOWrapper(quiz, encoding='utf-8', newline='')
    try:
        return next(csv.reader(text), None)
    except UnicodeError as error:
        raise OSError('Invalid UTF-8 in the existing quiz CSV') from error
    finally:
        # The binary file owns the lock and must remain open for the append.
        text.detach()


def _csv_text(headers, row, *, include_header=False, separator=False):
    output = io.StringIO(newline='')
    if separator:
        output.write('\r\n')
    writer = csv.writer(output)
    if include_header:
        writer.writerow(headers)
    writer.writerow(row)
    return output.getvalue()


_DATABASE_ID = 0x57515A31  # WQZ1; reject unrelated or unsupported databases.


def _private_file(path, flags, mode):
    """Open a private regular file without following a final-component symlink."""
    descriptor = os.open(path, flags | getattr(os, 'O_NOFOLLOW', 0) |
                         getattr(os, 'O_NONBLOCK', 0), 0o600)
    try:
        info = os.fstat(descriptor)
        current = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(current.st_mode) or
                (info.st_dev, info.st_ino) != (current.st_dev, current.st_ino)):
            raise OSError('Recorder state must be a regular non-symlink file')
        if flags & (os.O_RDWR | os.O_WRONLY):
            os.fchmod(descriptor, 0o600)
        return os.fdopen(descriptor, mode)
    except BaseException:
        os.close(descriptor)
        raise


def _journal_stamp(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return ''
    if not stat.S_ISREG(info.st_mode):
        raise OSError('Legacy attempt journal must be a regular non-symlink file')
    return json.dumps([info.st_size, info.st_mtime_ns])


def _journal_hash(path):
    try:
        with _private_file(path, os.O_RDONLY, 'rb') as source:
            return hashlib.file_digest(source, 'sha256').hexdigest()
    except FileNotFoundError:
        return ''


def _commit_database(database):
    """One durable SQLite transaction; kept separate for crash-boundary tests."""
    database.commit()


def _open_database(path, marker):
    # SQLite opens its own descriptor, so validate/precreate its file first and
    # check all sidecar names before connecting. The private directory and quiz
    # lock must be owned by the receiver; do not share them with other writers.
    if marker.exists() or marker.is_symlink():
        if not path.exists() or path.is_symlink() or path.stat().st_size == 0:
            raise OSError('Recorder database is missing; restore its complete backup')
    for suffix in ('', '-journal', '-wal', '-shm'):
        candidate = Path(str(path) + suffix)
        if candidate.is_symlink() or (candidate.exists() and not candidate.is_file()):
            raise OSError('Unsafe recorder database or sidecar path')
        if suffix and candidate.exists():
            with _private_file(candidate, os.O_RDWR, 'r+b'):
                pass
    with _private_file(path, os.O_RDWR | os.O_CREAT, 'r+b') as descriptor:
        info = os.fstat(descriptor.fileno())
        database = sqlite3.connect(path.resolve().as_uri() + '?mode=rw', uri=True,
                                   timeout=30, isolation_level=None)
        try:
            current = path.lstat()
            if (info.st_dev, info.st_ino) != (current.st_dev, current.st_ino):
                raise OSError('Recorder database changed while opening')
            database.execute('PRAGMA trusted_schema=OFF')
            database.execute('PRAGMA foreign_keys=ON')
            database.execute('PRAGMA synchronous=FULL')
            application = database.execute('PRAGMA application_id').fetchone()[0]
            if application == 0:
                if marker.exists() or database.execute(
                        "SELECT 1 FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchone():
                    raise OSError('Unrecognized recorder database')
                database.executescript('''
                    BEGIN IMMEDIATE;
                    PRAGMA application_id=1464949297;
                    PRAGMA user_version=1;
                    CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                    CREATE TABLE streams (
                        stream TEXT PRIMARY KEY, headers TEXT NOT NULL,
                        filename TEXT NOT NULL UNIQUE, exported_size INTEGER NOT NULL,
                        exported_sequence INTEGER NOT NULL DEFAULT 0,
                        legacy_csv BLOB);
                    CREATE TABLE submissions (
                        sequence INTEGER PRIMARY KEY, stream TEXT NOT NULL REFERENCES streams(stream),
                        attempt_id TEXT UNIQUE, digest TEXT NOT NULL,
                        offset INTEGER NOT NULL, csv_text BLOB NOT NULL);
                    CREATE INDEX stream_exports ON submissions(stream, sequence);
                    CREATE TABLE legacy_attempts (attempt_id TEXT PRIMARY KEY, digest TEXT NOT NULL);
                ''')
                database.execute('INSERT INTO metadata VALUES (?, ?)',
                                 ('generation', os.urandom(16).hex()))
                _commit_database(database)
            elif application != _DATABASE_ID or database.execute('PRAGMA user_version').fetchone()[0] != 1:
                raise OSError('Unsupported recorder database')
            return database
        except BaseException:
            database.close()
            raise


def _database_marker(database, marker):
    generation = database.execute("SELECT value FROM metadata WHERE key='generation'").fetchone()
    if generation is None:
        raise OSError('Incomplete recorder database initialization')
    expected = generation[0].encode('ascii')
    try:
        with _private_file(marker, os.O_RDWR, 'r+b') as source:
            actual = source.read(129)
    except FileNotFoundError:
        temporary = None
        try:
            # Never expose a partially written final marker: a crash before
            # installation leaves only an unused temporary file. link() is an
            # atomic, no-replace install on this POSIX receiver, unlike replace().
            with tempfile.NamedTemporaryFile(dir=marker.parent, prefix='.webquiz-state-',
                                             delete=False) as output:
                temporary = Path(output.name)
                os.fchmod(output.fileno(), 0o600)
                output.write(expected)
                output.flush()
                os.fsync(output.fileno())
            try:
                os.link(temporary, marker)
            except FileExistsError:
                # The quiz lock serializes receiver requests. Still preserve
                # and validate any marker installed by another local writer.
                with _private_file(marker, os.O_RDWR, 'r+b') as source:
                    if source.read(129) != expected:
                        raise OSError('Recorder database and recovery marker do not match')
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
            _sync_directory(marker.parent)
    else:
        if actual != expected:
            raise OSError('Recorder database and recovery marker do not match')


def _migrate_legacy(database, directory, name):
    """Import old data once, preserving its CSV bytes and its original journal.

    The old journal has no version/row association, so its attempt IDs remain
    globally reserved. Historical configured CSVs become a separate legacy
    stream rather than guessing their version from the next arriving request.
    """
    journal_path = directory / (name + '.attempts.json')
    migrated = database.execute("SELECT value FROM metadata WHERE key='legacy_journal'").fetchone()
    stamp = _journal_stamp(journal_path)
    if migrated is not None:
        if stamp != migrated[0]:
            original = database.execute("SELECT value FROM metadata WHERE key='legacy_journal_digest'").fetchone()
            # Restoring/copying a complete backup can alter timestamps. Recheck
            # contents once in that case, never rereading history on the normal
            # request path. A missing or genuinely changed journal fails closed.
            if original is None or _journal_hash(journal_path) != original[0] or _journal_stamp(journal_path) != stamp:
                raise OSError('Legacy attempt journal changed after migration; stop old receiver processes')
            database.execute("UPDATE metadata SET value=? WHERE key='legacy_journal'", (stamp,))
        return
    original_digest = _journal_hash(journal_path)
    journal = _read_journal(journal_path)
    csv_path = directory / (name + '.csv')
    try:
        output = _private_file(csv_path, os.O_RDWR, 'r+b')
    except FileNotFoundError:
        if journal['attempts'] or journal['pending'] is not None or journal.get('committed_size', 0):
            raise OSError('Quiz CSV is missing while its attempt journal remains')
        snapshot, headers = b'', None
    else:
        with output as quiz:
            fcntl.flock(quiz, fcntl.LOCK_EX)
            if quiz.seek(0, os.SEEK_END) < journal.get('committed_size', 0):
                raise OSError('Quiz CSV is missing or truncated while its attempt journal remains')
            _recover_legacy_pending(quiz, journal)
            quiz.seek(0)
            snapshot = quiz.read()
        try:
            records = csv.reader(io.StringIO(snapshot.decode('utf-8'), newline=''), strict=True)
            headers = next(records, None)
            count = 0
            if headers is not None:
                for row in records:
                    if len(row) != len(headers):
                        raise ValueError('Inconsistent historical CSV columns')
                    count += 1
            if count < len(journal['attempts']):
                raise ValueError('Historical CSV has fewer rows than committed attempts')
        except (UnicodeError, csv.Error, ValueError) as error:
            raise OSError('Invalid historical quiz CSV') from error
        if headers is None and journal['attempts']:
            raise OSError('Quiz CSV is missing while its attempt journal remains')
    if _journal_stamp(journal_path) != stamp:
        raise OSError('Legacy attempt journal changed during migration')
    database.execute('BEGIN IMMEDIATE')
    try:
        if headers is not None:
            database.execute('INSERT INTO streams VALUES (?, ?, ?, ?, 0, ?)',
                ('@legacy', json.dumps(headers), name + '.csv', len(snapshot), snapshot))
        database.executemany('INSERT INTO legacy_attempts VALUES (?, ?)', journal['attempts'].items())
        database.execute('INSERT INTO metadata VALUES (?, ?)', ('legacy_journal', stamp))
        database.execute('INSERT INTO metadata VALUES (?, ?)', ('legacy_journal_digest', original_digest))
        _commit_database(database)
    except BaseException:
        database.rollback()
        raise


def _stream_path(directory, filename):
    relative = Path(filename)
    if relative.is_absolute() or '..' in relative.parts or len(relative.parts) > 2:
        raise OSError('Invalid CSV export path in recorder database')
    path = directory / relative
    if path.parent != directory:
        if path.parent.is_symlink():
            raise OSError('CSV export directory must not be a symlink')
        if not path.parent.exists():
            path.parent.mkdir(mode=0o700)
            _sync_directory(directory)
        if not path.parent.is_dir():
            raise OSError('CSV export directory is unavailable')
        if path.parent.stat().st_mode & 0o077:
            path.parent.chmod(0o700)
    return path


def _ensure_stream(database, directory, name, version, headers):
    stream = version or ''
    current = database.execute('SELECT headers FROM streams WHERE stream=?', (stream,)).fetchone()
    if current is None:
        # Unconfigured local callers can keep appending an imported legacy CSV.
        if not version and database.execute("SELECT 1 FROM streams WHERE stream='@legacy'").fetchone():
            current = database.execute("SELECT headers FROM streams WHERE stream='@legacy'").fetchone()
            stream = '@legacy'
        else:
            first = database.execute('SELECT 1 FROM streams LIMIT 1').fetchone() is None
            filename = name + '.csv' if first else name + '.versions/' + (version or 'unversioned') + '.csv'
            path = _stream_path(directory, filename)
            if path.is_symlink() or (path.exists() and (not first or path.stat().st_size != 0)):
                # An untracked export might contain data from a missing backup.
                raise OSError('Untracked CSV export already exists')
            database.execute('INSERT INTO streams(stream,headers,filename,exported_size) VALUES (?,?,?,0)',
                             (stream, json.dumps(headers), filename))
            return stream
    if json.loads(current[0]) != headers:
        raise ValueError('Quiz columns do not match the existing results header')
    return stream


def _finish_export(database, stream, sequence, size):
    database.execute('BEGIN IMMEDIATE')
    try:
        database.execute('UPDATE streams SET exported_size=?,exported_sequence=? WHERE stream=?',
                         (size, sequence, stream))
        _commit_database(database)
    except BaseException:
        database.rollback()
        raise


def _export_stream(database, directory, stream):
    """Resume only unexported records, comparing any partial CSV tail exactly."""
    headers, filename, committed_size, sequence = database.execute(
        'SELECT headers,filename,exported_size,exported_sequence FROM streams WHERE stream=?',
        (stream,)).fetchone()
    path = _stream_path(directory, filename)
    created = not path.exists()
    try:
        output = _private_file(path, os.O_RDWR | (os.O_CREAT if committed_size == 0 else 0), 'r+b')
    except FileNotFoundError as error:
        raise OSError('Quiz CSV is missing or truncated; restore its complete backup') from error
    with output as quiz:
        fcntl.flock(quiz, fcntl.LOCK_EX)
        if created:
            _sync_directory(path.parent)
        size = quiz.seek(0, os.SEEK_END)
        if size < committed_size:
            raise OSError('Quiz CSV is missing or truncated; restore its complete backup')
        for sequence, offset, expected in database.execute(
                'SELECT sequence,offset,csv_text FROM submissions WHERE stream=? AND sequence>? ORDER BY sequence',
                (stream, sequence)):
            if offset != committed_size or size - offset > len(expected):
                raise OSError('Quiz CSV changed during a pending append')
            quiz.seek(offset)
            current = quiz.read(len(expected) + 1)
            if not expected.startswith(current):
                raise OSError('Quiz CSV changed during a pending append')
            _append_bytes(quiz, expected[len(current):])
            size = committed_size = offset + len(expected)
            _finish_export(database, stream, sequence, size)
        if size != committed_size:
            raise OSError('Quiz CSV changed outside the recorder')
        if committed_size and _existing_header(quiz) != json.loads(headers):
            raise OSError('Quiz CSV header changed outside the recorder')
        quiz.seek(-1 if committed_size else 0, os.SEEK_END)
        separator = bool(committed_size and quiz.read(1) not in (b'\n', b'\r'))
    return committed_size, separator


def _record_indexed(directory, name, version, headers, row, attempt_id, digest):
    database_path = directory / (name + '.sqlite3')
    marker = directory / (name + '.sqlite3.state')
    with _private_file(directory / (name + '.lock'), os.O_RDWR | os.O_CREAT, 'r+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        database = None
        try:
            database = _open_database(database_path, marker)
            _migrate_legacy(database, directory, name)
            _database_marker(database, marker)
            legacy = (database.execute('SELECT digest FROM legacy_attempts WHERE attempt_id=?',
                                      (attempt_id,)).fetchone() if attempt_id is not None else None)
            if legacy is not None:
                # Validate the imported CSV still exists before acknowledging it.
                if database.execute("SELECT 1 FROM streams WHERE stream='@legacy'").fetchone():
                    _export_stream(database, directory, '@legacy')
                if legacy[0] != digest:
                    raise ValueError('Quiz attempt identifier was reused with different results')
                return False
            stream = _ensure_stream(database, directory, name, version, headers)
            offset, separator = _export_stream(database, directory, stream)
            previous = (database.execute('SELECT digest FROM submissions WHERE attempt_id=?',
                                        (attempt_id,)).fetchone() if attempt_id is not None else None)
            if previous is not None:
                if previous[0] != digest:
                    raise ValueError('Quiz attempt identifier was reused with different results')
                return False
            contents = _csv_text(headers, row, include_header=offset == 0,
                                 separator=separator).encode('utf-8')
            database.execute('BEGIN IMMEDIATE')
            try:
                database.execute('INSERT INTO submissions(stream,attempt_id,digest,offset,csv_text) VALUES(?,?,?,?,?)',
                                 (stream, attempt_id, digest, offset, contents))
                _commit_database(database)
            except BaseException:
                database.rollback()
                raise
            _export_stream(database, directory, stream)
            return True
        except sqlite3.Error as error:
            raise OSError('Unable to save indexed quiz results') from error
        finally:
            if database is not None:
                database.close()
            fcntl.flock(lock, fcntl.LOCK_UN)


def _load_marking_config(payload, api_directory, *, mark=True):
    """Open the exact trusted configuration, without following file symlinks."""
    import webquiz_grading as grading
    version = payload.get('quiz_version')
    if version is not None and (not isinstance(version, str) or not _DIGEST.fullmatch(version)):
        raise ValueError('Invalid quiz version')
    directory = Path(api_directory).resolve(strict=True)
    if not directory.is_dir():
        raise OSError('Private API directory is unavailable')
    path = directory / (payload['quiz'] + ('-' + version if version is not None else '') + '.json')
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) |
                             getattr(os, 'O_NONBLOCK', 0))
    except OSError as error:
        raise OSError('Matching quiz marking configuration is unavailable') from error
    try:
        with os.fdopen(descriptor, 'rb') as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > 1024 * 1024:
                raise OSError('Quiz marking configuration is not a regular bounded file')
            if path.is_symlink() or path.resolve().parent != directory:
                raise OSError('Unsafe quiz marking configuration path')
            raw = source.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise OSError('Quiz marking configuration is too large')
        config = grading.validate_marking_config(json.loads(raw), quiz=payload['quiz'],
                                                 quiz_version=version, marking=mark)
    except (ValueError, UnicodeError, TypeError, KeyError, RecursionError) as error:
        raise OSError('Quiz marking configuration is invalid or unsupported') from error
    if config['marking_mode'] == 'grade' and version is None:
        raise ValueError('Graded submissions require their exact quiz version')
    return config


def _external_row(payload, config, *, mark):
    """Construct response and mark columns using the private grade model."""
    import webquiz_grading as grading

    if any(field in payload for field in ('columns', 'values', 'headers', 'results')):
        raise ValueError('Graded submissions must contain responses, not marks')
    version = payload.get('quiz_version')
    student = payload.get('ID')
    attempt = payload.get('attempt_id')
    if (not isinstance(version, str) or not _DIGEST.fullmatch(version) or
            not isinstance(student, str) or not student.strip() or len(student) > MAX_TEXT or
            not isinstance(attempt, str) or not _ATTEMPT_ID.fullmatch(attempt)):
        raise ValueError('Invalid graded quiz submission')
    answers = grading.validate_responses(payload.get('answers'), config['questions'])
    headers = ['Student', 'Attempt', 'Quiz version']
    # Prefix formula-like identifiers so opening the CSV in Excel cannot execute
    # a student's supplied name. JSON response cells already start with a quote,
    # bracket, digit or n, rather than a spreadsheet formula marker.
    visible_student = ("'" + student if student.lstrip().startswith(('=', '+', '-', '@')) or
                       student.startswith(('\t', '\r', '\n')) else student)
    row = [visible_student, attempt, version]
    total = 0
    for number, (answer, question) in enumerate(zip(answers, config['questions']), 1):
        headers.append(f'Q{number} response')
        row.append(json.dumps(answer, ensure_ascii=False, separators=(',', ':')))
        if mark:
            score = int(grading.compare_answer(answer, question))
            headers.append(f'Q{number} mark')
            row.append(score)
            total += score
    if mark:
        headers.append('Total')
        row.append(total)
    return headers, row


def _legacy_row(payload):
    # Arrays preserve names containing commas, quotes or line breaks. Accept
    # the original wire format too, using the separately transmitted ID.
    if 'columns' in payload and 'values' in payload:
        headers, row = payload['columns'], payload['values']
    else:
        if any(not isinstance(payload.get(field), str) for field in ('headers', 'results', 'ID')):
            raise ValueError('Invalid legacy quiz results')
        headers = next(csv.reader([payload['headers']], skipinitialspace=True))
        scores = payload['results'].rsplit(',', len(headers) - 1)[1:]
        row = [payload['ID'], *[int(score.strip()) for score in scores]]
    if (not isinstance(headers, list) or not isinstance(row, list) or
            len(headers) < 2 or len(headers) != len(row) or headers[0] != 'Student' or
            headers[-1] != 'Total' or headers[1:-1] != [f'Q{q}' for q in range(1, len(headers) - 1)] or
            not isinstance(row[0], str) or
            any(type(mark) is not int or mark not in (0, 1) for mark in row[1:-1]) or
            type(row[-1]) is not int or row[-1] != sum(row[1:-1])):
        raise ValueError('Invalid quiz results')
    return headers, row


def record_results(payload, directory=None, *, api_directory=None, marking_mode=None,
                   settings=None, mark=True):
    """Save a configured store/grade result with durable, indexed retries.

    The private per-quiz configuration chooses the mode, ahead of server rc
    defaults. ``marking_mode`` constrains an endpoint to that mode; it cannot
    change a grade key into a score receiver. In particular, a server rc default
    of store never downgrades a per-quiz grade configuration.
    The server chooses the results directory: an explicit ``directory`` wins,
    then its rc setting, then ``results``. Per-quiz configuration and the
    submission do not select where CSV files are written.
    ``mark=False`` is an internal hook for institutional manual marking. The
    public receiver always marks grade submissions. Calling this helper without
    api_directory preserves the original local score-writing interface.
    SQLite is authoritative; CSV files are recoverable append exports. The first
    stream uses NAME.csv and later versions use NAME.versions/VERSION.csv.
    Old CSV/JSON pairs are migrated once and retained. Stop old receiver writers
    before upgrading, and back up/move the entire private results directory.
    """
    if not isinstance(payload, dict):
        raise ValueError('Invalid quiz results')
    name = payload['quiz']
    if (not isinstance(name, str) or name in ('', '.', '..') or len(name) > 200 or
            any(c in name for c in '/\\') or any(ord(c) < 32 for c in name)):
        raise ValueError('Invalid quiz name')
    if type(mark) is not bool:
        raise ValueError('Invalid recording mode')
    settings = settings or {}
    if marking_mode is not None and marking_mode not in ('store', 'grade'):
        raise ValueError('Invalid recorder marking mode')
    config = (_load_marking_config(payload, api_directory, mark=mark)
              if api_directory is not None else None)
    mode = config['marking_mode'] if config is not None else 'store'
    if marking_mode is not None and marking_mode != mode:
        raise ValueError('Quiz marking mode does not match this endpoint')
    if payload.get('mode', 'store') != mode:
        raise ValueError('Invalid quiz submission mode')
    external = mode == 'grade'
    if not external and 'answers' in payload:
        raise ValueError('Store submissions must contain scores')
    headers, row = (_external_row(payload, config, mark=mark) if external else
                    _legacy_row(payload))
    submitted_student = payload['ID'] if external else row[0]
    if config is not None and not external and len(headers) != len(config['questions']) + 2:
        raise ValueError('Quiz scores do not match the configured questions')
    if config is not None and not external:
        if len(row[0]) > MAX_TEXT:
            raise ValueError('Invalid student identifier')
        row = list(row)
        if row[0].lstrip().startswith(('=', '+', '-', '@')) or row[0].startswith(('\t', '\r', '\n')):
            row[0] = "'" + row[0]
    attempt_id = payload.get('attempt_id')
    if 'attempt_id' in payload and (not isinstance(attempt_id, str) or
                                    not _ATTEMPT_ID.fullmatch(attempt_id)):
        raise ValueError('Invalid quiz attempt identifier')
    identity = {'columns': headers, 'values': row}
    if external or config is not None:
        # Preserve the original identity when a spreadsheet-safe display cell
        # needed an apostrophe. Different supplied names must not deduplicate.
        identity['submitted_id'] = submitted_student
    if config is not None:
        identity['quiz_version'] = config['quiz_version']
        identity['marking_mode'] = mode
    digest = hashlib.sha256(json.dumps(identity,
        ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()
    if directory is None:
        directory = settings.get('results_directory', 'results')
    directory = Path(directory).expanduser()
    if api_directory is not None and not directory.is_absolute():
        directory = Path(api_directory) / directory
    if directory.is_symlink():
        raise OSError('Results directory must not be a symlink')
    try:
        directory.mkdir(mode=0o700, parents=True)
    except FileExistsError:
        if not directory.is_dir():
            raise
    else:
        _sync_directory(directory.parent)
    if directory.stat().st_mode & 0o077:
        directory.chmod(0o700)
    return _record_indexed(directory, name, config['quiz_version'] if config is not None else None,
                           headers, row, attempt_id, digest)


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def _recorder_options(argv):
    """Read ordinary webquizrc settings without importing TeX conversion code."""
    import webquiz_config

    parser = _ArgumentParser(description='Record WebQuiz submissions using private quiz configurations.')
    parser.add_argument('--rcfile', type=Path, help='server-side webquizrc file')
    parser.add_argument('--api-directory', type=Path, help='private quiz configuration directory')
    parser.add_argument('--results-directory', type=Path, help='CSV directory (relative to the API directory)')
    parser.add_argument('--marking-mode', choices=('store', 'grade'), help='accept only this marking mode')
    options = parser.parse_args(argv)
    rcfile = options.rcfile if options.rcfile is not None else webquiz_config.user_rcfile()
    try:
        settings = webquiz_config.read_settings_file(rcfile)
    except FileNotFoundError:
        if options.rcfile is not None:
            raise
        settings = {}
    # Explicit rc files own their relative API path; otherwise use the server's
    # working directory. Results paths are always relative to the API directory.
    base = rcfile.resolve().parent if options.rcfile is not None else Path.cwd()
    api = (options.api_directory or Path(settings.get('api_directory', '.webquiz-private'))).expanduser()
    if not api.is_absolute():
        api = base / api
    return options, api, settings


def main(argv=None):
    try:
        # CGI servers can turn an indexed query string into process arguments.
        # Reject it before parsing so a request cannot select private paths.
        query = os.environ.get('QUERY_STRING', '')
        if query and '=' not in query:
            raise ValueError('Indexed CGI queries are not supported')
        if os.environ.get('REQUEST_METHOD', 'POST') != 'POST':
            raise ValueError('A POST request is required')
        try:
            options, api_directory, settings = _recorder_options(argv)
        except (ValueError, UnicodeError) as error:
            raise OSError('Invalid recorder configuration') from error
        media_type = os.environ.get('CONTENT_TYPE', '').split(';', 1)[0].strip().lower()
        if media_type != 'application/json':
            raise ValueError('An application/json request is required')
        content_length = int(os.environ.get('CONTENT_LENGTH', 0))
        if not 0 < content_length <= MAX_REQUEST_BYTES:
            raise ValueError('Invalid content length')
        raw_data = sys.stdin.buffer.read(content_length)
        if len(raw_data) != content_length:
            raise ValueError('Incomplete request')
        payload = json.loads(raw_data.decode('utf-8'))
        if not isinstance(payload, dict):
            raise ValueError('Invalid quiz results')
        record_results(payload, options.results_directory, api_directory=api_directory,
                       marking_mode=options.marking_mode, settings=settings)
    except (ValueError, KeyError, TypeError, StopIteration, csv.Error, RecursionError):
        print('Status: 400 Bad Request')
        response = {'status': 'error', 'message': 'Invalid quiz results'}
    except OSError:
        print('Status: 500 Internal Server Error')
        response = {'status': 'error', 'message': 'Unable to save quiz results'}
    else:
        response = {'status': 'success', 'message': 'Data saved'}
    print('Content-Type: application/json\n')
    print(json.dumps(response))


if __name__ == '__main__':
    main()
