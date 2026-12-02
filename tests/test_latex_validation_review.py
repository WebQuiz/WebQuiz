"""Native document settings must obey the same validation as rc/CLI settings."""
from latex_support import LatexTestCase


class LatexValidationReviewTests(LatexTestCase):
    def test_negative_or_malformed_document_time_does_not_replace_a_working_quiz(self):
        for number, time in enumerate(('-1', 'many', '1.5')):
            name = 'invalid-time-' + str(number)
            self.write_document(name, r'\begin{question}One.\answer{1}\end{question}', options='time=' + time)
            page = self.directory / (name + '.html')
            page.write_bytes(b'working old page')
            result = self.convert(name)
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('time_limit must', result.stdout + result.stderr)
            self.assertNotIn('Traceback', result.stdout + result.stderr)
            self.assertEqual(page.read_bytes(), b'working old page')
            self.assertFalse((self.directory / name).exists())

    def test_zero_and_positive_document_time_are_preserved(self):
        for time in (0, 5):
            name = 'valid-time-' + str(time)
            self.write_document(name, r'\begin{question}One.\answer{1}\end{question}', options='time=' + str(time))
            result = self.convert(name)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(self.read_spec(name)['timeLimit'], time)

    def test_normalised_comparison_is_opt_in_and_keeps_the_authored_model(self):
        name = 'normalised-text'
        self.write_document(name, r'''\begin{question}Whose name?
\answer[normalised]{O'Brien}\end{question}
\begin{question}Exact name.\answer{O'Brien}\end{question}''')
        result = self.compile('pdflatex', name)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.convert(name)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        questions = self.read_spec(name)['questions']
        self.assertEqual(questions[1]['comparison'], 'normalised')
        self.assertEqual(questions[2]['comparison'], 'string')
        self.assertIn('\u2019', questions[1]['answer'])
        self.assertEqual(questions[1]['answer'], questions[2]['answer'])
