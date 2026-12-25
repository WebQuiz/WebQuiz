"""The browser and private marker must share an explicit Unicode text policy."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
import webquiz_grading as grading


class NormalisedTextTests(unittest.TestCase):
    def test_private_marker_accepts_only_canonical_spelling_and_quote_variants(self):
        for answer, response, expected in [
            ("O’Brien", "O'Brien", True), ('‘école’', "'e\u0301cole'", True),
            ('“Bonjour”', '"Bonjour"', True), ('Å', 'A\u030a', True),
            ('école', 'École', False), ('école', 'ecole', False),
            ('école', ' école ', True), ('well–known', 'well-known', False),
            ('①', '1', False), ('one two', 'one  two', False),
            ('école', '', False)]:
            question = dict(type='input', comparison='normalised', answer=answer)
            with self.subTest(answer=answer, response=response):
                key = dict(format='webquiz-answer-key', version=1, quiz='quiz',
                           quiz_version='a' * 64, questions=[question])
                grading.validate_answer_key(key, marking=True)
                self.assertEqual(grading.compare_answer(response, question), expected)
                exact = {**question, 'comparison': 'string'}
                self.assertEqual(grading.compare_answer(response, exact), answer == response.strip())


if __name__ == '__main__':
    unittest.main()
