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

    def test_unsuitable_model_answers_are_reported_together(self):
        name = 'bad-answers'
        self.write_document(name, r'''\begin{question}One.\answer[integer]{x+1}\end{question}
\begin{question}Two.\answer[number]{two}\accept{2}\end{question}
\begin{question}Three.\answer[complex]{2+3j}\end{question}
\begin{question}Four.\answer[number]{$x/2$}\end{question}
\begin{question}Five.\answer[number]{2pi}\end{question}
\begin{question}Six.\answer[number]{sqrt(2)}\end{question}
\begin{question}Seven.\answer[number]{1/3}\accept{2^10}\end{question}
\begin{question}Eight.\answer[expression]{sqrt(2)}\end{question}''')
        result = self.convert(name)
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        for number in (1, 2, 3, 4):
            self.assertIn(f'question {number}: the ', output)
        self.assertIn('without $ signs', output)
        self.assertIn('WebQuiz warning: question 5', output)
        self.assertIn('WebQuiz warning: question 6', output)
        self.assertIn('use expression to accept calculations', output)
        self.assertNotIn('question 7', output)
        self.assertNotIn('question 8', output)
        self.assertNotIn('Traceback', output)
        self.assertFalse((self.directory / (name + '.html')).exists())

    def test_unknown_class_options_are_reported_but_package_options_are_not(self):
        name = 'options'
        self.write_document(name, r'\begin{question}One.\answer{1}\end{question}',
                            options='12pt,a4paper,dvipsnames,theem=blue,onepage',
                            preamble=r'\usepackage{xcolor}')
        result = self.convert(name)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertEqual(output.count('WebQuiz warning'), 1, output)
        self.assertIn('"theem" is unknown and has no effect. Did you mean theme?', output)

    def test_unknown_theme_is_reported(self):
        name = 'theme'
        self.write_document(name, r'\begin{question}One.\answer{1}\end{question}', options='theme=bleu')
        result = self.convert(name)
        self.assertIn('unknown theme "bleu". Did you mean blue?', result.stdout + result.stderr)
