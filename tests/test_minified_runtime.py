#!/usr/bin/env python3
# WebQuiz | Run grading and shuffling cases against the shipped minified runtime
# Copyright (C) Andrew Mathas, University of Sydney.
# Distributed under the GNU General Public License, version 3 or later.
# This file is part of the WebQuiz system.
"""Use the same generated quizzes to check the exact release JavaScript file."""
from pathlib import Path
import unittest
import test_encoding

ROOT = Path(__file__).resolve().parents[1]


class MinifiedRuntimeTests(unittest.TestCase):
    generate = test_encoding.EncodingTests.generate
    decode = test_encoding.EncodingTests.decode

    def browser(self, script, mode, **data):
        return test_encoding.EncodingTests.browser(self, script, mode,
            runtime=ROOT / 'javascript/webquiz.min.js', **data)

    test_unicode_and_json = test_encoding.EncodingTests.test_multilingual_answers_and_json_escaping
    test_numeric_precision = test_encoding.EncodingTests.test_significant_figures_comparison_keeps_number_comparison_strict
    test_choices_and_saved_progress = test_encoding.EncodingTests.test_choices_grading_and_reload_of_zero_index
    test_shuffled_feedback = test_encoding.EncodingTests.test_shuffled_choices_keep_grading_feedback_and_saved_answers_together
    test_json_submission_and_recording = test_encoding.EncodingTests.test_timed_unicode_submission_and_date_reload


if __name__ == '__main__':
    unittest.main()
