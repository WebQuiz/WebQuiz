#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    webquiz_codec.py | Encode and read WebQuiz specification data
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL),
    version 3 or any later version.
                  https://www.gnu.org/licenses/

    This file is part of the WebQuiz system.

    <Andrew.Mathas@sydney.edu.au>
------------------------------------------------------------------------------

Browser-marked specifications are encrypted with a fresh AES-GCM key. The key
belongs in the matching HTML page, never in the data file. This deters decoding
an isolated data file; a working browser receives both the key and plaintext.
Grade-mode specifications contain no model answers or feedback and have a
separate, inspectable format so publication can reject old answer-bearing files.
"""
import base64
import binascii
from html.parser import HTMLParser
import json
import hmac
from pathlib import Path
import re
import secrets

ENCRYPTED_PREFIX = 'WQ1.'
GRADE_PREFIX = 'WQG1.'
ASSOCIATED_DATA = b'WebQuiz specifications v1'
KEY_BYTES = 32
NONCE_BYTES = 12
TAG_BYTES = 16
KEY_META_NAME = 'webquiz-data-key'


def _encode_base64(value):
    return base64.urlsafe_b64encode(value).decode('ascii').rstrip('=')


def _decode_base64(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', value):
        raise ValueError('Invalid WebQuiz base64url data')
    try:
        decoded = base64.b64decode(value + '=' * (-len(value) % 4),
                                   altchars=b'-_', validate=True)
    except (binascii.Error, ValueError) as error:
        raise ValueError('Invalid WebQuiz base64url data') from error
    if _encode_base64(decoded) != value:
        raise ValueError('Non-canonical WebQuiz base64url data')
    return decoded


def _key_bytes(key):
    if key is None:
        raise ValueError('Encrypted quiz data requires the key from its matching HTML page')
    value = _decode_base64(key)
    if len(value) != KEY_BYTES:
        raise ValueError('A WebQuiz encryption key must contain 32 bytes')
    return value


class _AESGCM:
    """96-bit-nonce, 128-bit-tag GCM (NIST SP 800-38D) for quiz files.

    Uses the bundled pyaes block primitive. Pure Python is not constant-time;
    this is a portable quiz-data encoder, not a general secret-storage API.
    """
    def __init__(self, key):
        if len(key) != KEY_BYTES:
            raise ValueError('AES-256 requires a 32-byte key')
        if __package__:
            from .webquiz_aes import AES
        else:
            from webquiz_aes import AES
        self._aes = AES(key)
        self._h = int.from_bytes(self._block(bytes(16)), 'big')

    def _block(self, block):
        return bytes(self._aes.encrypt(block))

    def _hash(self, aad, ciphertext):
        value = 0
        def update(block):
            nonlocal value
            x = value ^ int.from_bytes(block, 'big')
            z, v = 0, self._h
            for bit in range(127, -1, -1):
                if x & (1 << bit):
                    z ^= v
                v = (v >> 1) ^ (0xe1000000000000000000000000000000 if v & 1 else 0)
            value = z
        for data in (aad, ciphertext):
            for offset in range(0, len(data), 16):
                update(data[offset:offset + 16].ljust(16, b'\0'))
        update((8 * len(aad)).to_bytes(8, 'big') + (8 * len(ciphertext)).to_bytes(8, 'big'))
        return value.to_bytes(16, 'big')

    @staticmethod
    def _validate(nonce, data, aad):
        if len(nonce) != NONCE_BYTES:
            raise ValueError('Quiz GCM requires a 12-byte nonce')
        if len(data) > (2**32 - 2) * 16 or len(aad) >= 2**61:
            raise ValueError('Quiz data exceeds GCM length limits')

    def _crypt(self, nonce, data):
        output = bytearray()
        for offset in range(0, len(data), 16):
            counter = (offset // 16 + 2).to_bytes(4, 'big')
            stream = self._block(nonce + counter)
            output.extend(a ^ b for a, b in zip(data[offset:offset + 16], stream))
        return bytes(output)

    def _tag(self, nonce, ciphertext, aad):
        mask = self._block(nonce + b'\0\0\0\1')
        return bytes(a ^ b for a, b in zip(mask, self._hash(aad, ciphertext)))

    def encrypt(self, nonce, data, aad):
        self._validate(nonce, data, aad)
        ciphertext = self._crypt(nonce, data)
        return ciphertext + self._tag(nonce, ciphertext, aad)

    def decrypt(self, nonce, data, aad):
        if len(data) < TAG_BYTES:
            raise ValueError('Truncated GCM tag')
        ciphertext, tag = data[:-TAG_BYTES], data[-TAG_BYTES:]
        self._validate(nonce, ciphertext, aad)
        if not hmac.compare_digest(tag, self._tag(nonce, ciphertext, aad)):
            raise ValueError('Invalid GCM authentication tag')
        return self._crypt(nonce, ciphertext)


def _aesgcm():
    return _AESGCM


def _object(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError('Duplicate key in WebQuiz specifications: ' + key)
        data[key] = value
    return data


def _read_json(value):
    def invalid_number(value):
        raise ValueError('Invalid JSON number in WebQuiz specifications: ' + value)
    data = json.loads(value.decode('utf-8'), object_pairs_hook=_object,
                      parse_constant=invalid_number)
    if not isinstance(data, dict):
        raise ValueError('WebQuiz specifications must be a JSON object')
    return data


def validate_public_grade(data):
    """Require answer-free question schemas before publishing readable data."""
    public_fields = {'store', 'feedback', 'sideMenuOpen', 'markingApi', 'markingMode',
                     'onePage', 'shuffleQuestions', 'shuffleParts', 'timeLimit',
                     'startPage', 'words', 'discussions', 'questions', 'quizVersion',
                     'externalMarking', 'checkOn', 'menuStyle', 'showProgress'}
    if (not isinstance(data, dict) or data.get('markingMode') != 'grade'
            or data.get('externalMarking') is not True or data.get('feedback') is not False):
        raise ValueError('Public grade data must disable browser grading and feedback')
    if set(data) - public_fields:
        raise ValueError('Unknown fields in public grade specifications')
    if 'words' in data and (not isinstance(data['words'], dict)
                            or any(not isinstance(value, str) for value in data['words'].values())):
        raise ValueError('Public grade messages must be text')
    if 'discussions' in data and (not isinstance(data['discussions'], list)
                                  or not data['discussions'] or data['discussions'][0] is not None
                                  or any(not isinstance(value, str) for value in data['discussions'][1:])):
        raise ValueError('Public grade discussion headings must be text')
    questions = data.get('questions')
    if not isinstance(questions, list) or not questions or questions[0] is not None:
        raise ValueError('Invalid public grade question list')
    for question in questions[1:]:
        if not isinstance(question, dict) or question.get('type') not in ('input', 'single', 'multiple'):
            raise ValueError('Invalid public grade question type')
        if question['type'] == 'input':
            if set(question) != {'type'}:
                raise ValueError('Public grade input questions must not contain answers or feedback')
        elif (set(question) != {'type', 'choices', 'columns'}
              or type(question.get('choices')) is not int or question['choices'] < 1
              or type(question.get('columns')) is not int or question['columns'] < 1):
            raise ValueError('Public grade choice questions must contain only their type, count and columns')
    return data


def encode_specifications(data):
    """Return (data-file text, HTML key), using only the version-one formats."""
    if not isinstance(data, dict):
        raise ValueError('WebQuiz specifications must be a JSON object')
    mode = data.get('markingMode', 'store')
    if mode not in ('store', 'grade'):
        raise ValueError('Unknown WebQuiz marking mode')
    if mode == 'grade':
        validate_public_grade(data)
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False,
                         separators=(',', ':')).encode('utf-8')
    if mode == 'grade':
        return GRADE_PREFIX + _encode_base64(payload), None
    key = secrets.token_bytes(KEY_BYTES)
    nonce = secrets.token_bytes(NONCE_BYTES)
    ciphertext = _aesgcm()(key).encrypt(nonce, payload, ASSOCIATED_DATA)
    return ENCRYPTED_PREFIX + _encode_base64(nonce + ciphertext), _encode_base64(key)


def decode_specifications(text, key=None):
    """Read data with its separately supplied HTML key; no old codec fallback."""
    if not isinstance(text, str):
        raise ValueError('WebQuiz specification data must be text')
    text = text.strip()
    if text.startswith(GRADE_PREFIX):
        return validate_public_grade(_read_json(_decode_base64(text[len(GRADE_PREFIX):])))
    if not text.startswith(ENCRYPTED_PREFIX):
        raise ValueError('Unsupported WebQuiz specification format; rebuild the quiz')
    payload = _decode_base64(text[len(ENCRYPTED_PREFIX):])
    if len(payload) < NONCE_BYTES + TAG_BYTES + 2:
        raise ValueError('Truncated encrypted WebQuiz specifications')
    secret = _key_bytes(key)
    try:
        plaintext = _aesgcm()(secret).decrypt(payload[:NONCE_BYTES], payload[NONCE_BYTES:], ASSOCIATED_DATA)
    except RuntimeError:
        raise
    except Exception as error:
        raise ValueError('Unable to decrypt quiz data with the key from this HTML page') from error
    data = _read_json(plaintext)
    if data.get('markingMode', 'store') != 'store':
        raise ValueError('Encrypted quiz specifications must use browser marking')
    return data


class _KeyParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.keys = []

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        if tag == 'meta' and attributes.get('name') == KEY_META_NAME:
            self.keys.append(attributes.get('content'))


def extract_specifications_key(html):
    """Read the explicit HTML metadata marker without executing JavaScript."""
    parser = _KeyParser()
    parser.feed(html)
    if not parser.keys:
        return None
    if len(parser.keys) != 1:
        raise ValueError('The HTML page must contain only one WebQuiz encryption key')
    key = parser.keys[0]
    _key_bytes(key)
    return key


def read_specifications(path, html_path=None, key=None):
    """Read an asset beside QUIZ.html, or use an explicitly matching page/key.

    A cached page must use its own key: the current page cannot decrypt an
    earlier build's immutable specification file.
    """
    path = Path(path)
    text = path.read_text(encoding='ascii')
    if text.strip().startswith(ENCRYPTED_PREFIX) and key is None:
        html_path = Path(html_path) if html_path is not None else path.parent.parent / (path.parent.name + '.html')
        key = extract_specifications_key(html_path.read_text(encoding='utf-8'))
    return decode_specifications(text, key=key)


def obsolete_specifications(directory, current_name):
    """Retire generated hashes and the unused prerelease version marker."""
    obsolete = [path for path in Path(directory).glob('wq-*.js')
            if re.fullmatch(r'wq-[0-9a-f]{64}\.js', path.name)
            and path.name != current_name and (path.is_file() or path.is_symlink())]
    marker = Path(directory) / 'wq-version.txt'
    if marker.is_file() or marker.is_symlink():
        obsolete.append(marker)
    return obsolete
