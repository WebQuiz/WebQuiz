"""Versioned encrypted quiz data and separately published HTML keys."""
import base64
import json
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
import webquiz_codec as codec


def grade():
    return dict(markingMode='grade', externalMarking=True, feedback=False,
                questions=[None, dict(type='input'), dict(type='multiple', choices=3, columns=2)])


class QuizCodecTests(unittest.TestCase):
    def test_unicode_answers_and_feedback_are_encrypted_with_separate_random_keys(self):
        data = dict(markingMode='store', questions=[None,
            dict(type='input', comparison='normalised', answer='école — 你好 🧪',
                 feedback={'right':'Très bien: \"café\"', 'wrong':'Σκέψου ξανά.'})])
        first, first_key = codec.encode_specifications(data)
        second, second_key = codec.encode_specifications(data)
        self.assertTrue(first.startswith(codec.ENCRYPTED_PREFIX))
        self.assertNotEqual(first, second)
        self.assertNotEqual(first_key, second_key)
        self.assertNotIn(first_key, first)
        self.assertNotIn(data['questions'][1]['answer'], first)
        self.assertNotIn('feedback', first)
        self.assertEqual(codec.decode_specifications(first, first_key), data)
        self.assertEqual(codec.decode_specifications(second, second_key), data)
        self.assertEqual(len(codec._decode_base64(first_key)), 32)
        self.assertEqual(len(codec._decode_base64(first.split('.',1)[1])),
                         12 + 16 + len(json.dumps(data, ensure_ascii=False,
                             separators=(',', ':')).encode('utf-8')))

    def test_missing_wrong_and_malformed_keys_fail_without_a_plaintext_fallback(self):
        text, key = codec.encode_specifications(dict(markingMode='store', secret='model'))
        for invalid in (None, '', 'A', key + '=', codec._encode_base64(secrets.token_bytes(31)),
                        codec._encode_base64(secrets.token_bytes(32))):
            with self.subTest(key=invalid), self.assertRaises(ValueError):
                codec.decode_specifications(text, invalid)

    def test_nonce_ciphertext_tag_and_authenticated_context_tampering_are_rejected(self):
        text, key = codec.encode_specifications(dict(markingMode='store', value='answer'))
        payload = codec._decode_base64(text.split('.', 1)[1])
        for position in (0, 12, len(payload) - 1):
            changed = bytearray(payload)
            changed[position] ^= 1
            with self.subTest(position=position), self.assertRaisesRegex(ValueError, 'Unable to decrypt'):
                codec.decode_specifications(codec.ENCRYPTED_PREFIX + codec._encode_base64(changed), key)
        with patch.object(codec, 'ASSOCIATED_DATA', b'Wrong WebQuiz context'):
            with self.assertRaisesRegex(ValueError, 'Unable to decrypt'):
                codec.decode_specifications(text, key)
        with self.assertRaises(ValueError):
            codec.decode_specifications(text[:-4], key)

    def test_public_grade_data_is_model_free_and_can_be_checked_without_crypto(self):
        expected = grade()
        with patch.object(codec, '_aesgcm', side_effect=AssertionError('AES loaded for grade data')):
            text, key = codec.encode_specifications(expected)
            self.assertTrue(text.startswith(codec.GRADE_PREFIX))
            self.assertIsNone(key)
            self.assertEqual(codec.decode_specifications(text), expected)
        for path, value in [('answer', 'secret'), ('comparison', 'string'), ('feedback', {'yes':'model'})]:
            invalid = grade()
            invalid['questions'][1][path] = value
            with self.subTest(field=path), self.assertRaises(ValueError):
                codec.encode_specifications(invalid)
        for name, value in [('answer', 'secret'), ('markingMode', 'store'),
                            ('feedback', True), ('externalMarking', False)]:
            invalid = grade()
            invalid[name] = value
            text = codec.GRADE_PREFIX + codec._encode_base64(json.dumps(invalid).encode())
            with self.subTest(field=name), self.assertRaises(ValueError):
                codec.decode_specifications(text)

    def test_public_grade_schema_rejects_answer_fields_and_malformed_choice_counts(self):
        for value in (None, 0, -1, True, '3'):
            invalid = grade()
            invalid['questions'][2]['choices'] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                codec.encode_specifications(invalid)
        for field in ('answer', 'feedback', 'comparison'):
            invalid = grade()
            invalid['questions'][2][field] = 'secret'
            with self.subTest(field=field), self.assertRaises(ValueError):
                codec.encode_specifications(invalid)
        for value in ([], {}, ['not-null']):
            invalid = grade()
            invalid['questions'] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                codec.encode_specifications(invalid)

    def test_old_codecs_unknown_versions_and_noncanonical_base64_are_rejected(self):
        old = base64.urlsafe_b64encode(b'{"questions":[]}').decode()[::-1]
        for value in (old, 'WQ.manna("' + old + '");', 'WQ2.AAAA', 'WQ1.AAAA=', 'WQ1.A', 'WQ1.AA\nAA'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                codec.decode_specifications(value)
        # Nonzero unused padding bits are not a different spelling of valid data.
        self.assertEqual(codec._decode_base64('AA'), b'\x00')
        with self.assertRaises(ValueError):
            codec._decode_base64('AB')

    def test_grade_json_rejects_duplicates_invalid_numbers_and_nonobjects(self):
        for value in ('{"markingMode":"grade","markingMode":"store"}',
                      '{"markingMode":"grade","timeLimit":NaN}', '[]'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                codec.decode_specifications(codec.GRADE_PREFIX + codec._encode_base64(value.encode()))
        with self.assertRaises(ValueError):
            codec.encode_specifications(dict(timeLimit=float('nan')))

    def test_html_key_reader_and_cached_pages_keep_their_matching_keys(self):
        data = dict(markingMode='store', questions=[None, dict(type='input', answer='first')])
        first, key1 = codec.encode_specifications(data)
        second, key2 = codec.encode_specifications({**data, 'questions':[None, dict(type='input', answer='second')]})
        page = lambda key: '<html><head><meta name="webquiz-data-key" content="' + key + '"></head></html>'
        self.assertEqual(codec.extract_specifications_key(page(key1)), key1)
        self.assertIsNone(codec.extract_specifications_key('<html></html>'))
        with self.assertRaises(ValueError):
            codec.extract_specifications_key(page(key1) + page(key2))
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root/'quiz').mkdir()
            old = root/'quiz/wq-first.js'
            old.write_text(first)
            new = root/'quiz/wq-quiz.js'
            new.write_text(second)
            (root/'cached.html').write_text(page(key1))
            (root/'quiz.html').write_text(page(key2))
            self.assertEqual(codec.read_specifications(old, html_path=root/'cached.html'), data)
            self.assertEqual(codec.read_specifications(new)['questions'][1]['answer'], 'second')
            with self.assertRaises(ValueError):
                codec.read_specifications(old)
            self.assertEqual(codec.read_specifications(old, key=key1), data)

    def test_encryption_works_without_site_packages(self):
        code = """import sys
sys.path.insert(0, sys.argv[1])
import webquiz_codec
text,key = webquiz_codec.encode_specifications({'markingMode':'store','answer':'école 🧪'})
assert webquiz_codec.decode_specifications(text,key)['answer']=='école 🧪'
sys.path.insert(0, sys.argv[2])
from webquiz import webquiz_codec as packaged
assert packaged.decode_specifications(text,key)['answer']=='école 🧪'
print('stdlib only')
"""
        result = subprocess.run([sys.executable, '-S', '-c', code, str(ROOT/'webquiz'), str(ROOT)],
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('stdlib only', result.stdout)

    def test_encryption_failure_during_rebuild_preserves_working_html_data_and_api_config(self):
        from contextlib import chdir, redirect_stdout
        import io
        from types import SimpleNamespace
        import webquiz_layout
        from webquiz_makequiz import MakeWebQuiz
        from webquiz_util import MetaData
        from test_review import settings
        with tempfile.TemporaryDirectory() as temporary, chdir(temporary):
            configuration = settings()
            configuration['marking_api'] = '/record'
            options = SimpleNamespace(write_web_page=webquiz_layout.write_web_page,
                                      talk=lambda message: None, debugging=False)
            metadata = MetaData(ROOT / 'latex/webquiz.ini')
            source = Path('quiz.xml')
            template = ('<webquiz><title>Quiz</title><question><text>Question.</text>'
                        '<answer comparison="string" prompt="true"><text>{}</text></answer>'
                        '</question></webquiz>')
            source.write_text(template.format('previous answer'))
            MakeWebQuiz('quiz', 'quiz.xml', options, configuration, metadata)
            before = {str(path): path.read_bytes() for path in Path('.').rglob('*')
                      if path.is_file() and path != source}
            self.assertIn('quiz.html', before)
            self.assertIn('.webquiz-private/quiz.json', before)
            source.write_text(template.format('replacement answer'))
            with patch.object(codec, '_aesgcm', side_effect=RuntimeError('encoder failure')), \
                    redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit):
                MakeWebQuiz('quiz', 'quiz.xml', options, configuration, metadata)
            self.assertIn('encoder failure', output.getvalue())
            after = {str(path): path.read_bytes() for path in Path('.').rglob('*')
                     if path.is_file() and path != source}
            self.assertEqual(after, before)


if __name__ == '__main__':
    unittest.main()
