"""Native author syntax and diagnostic builds for alternative model answers."""
from latex_support import LatexTestCase, ROOT
from webquiz_grading import validate_marking_config
import json


class LatexAdditionsTests(LatexTestCase):
    def test_alternative_models_and_mathematical_title_survive_conversion(self):
        self.write_document('alternatives',r'\begin{question}Name a colour.\answer{colour}'
            r'\accept{color}\whenRight Yes.\whenWrong Try again.\end{question}',title=r'Powers $x^2$')
        result=self.convert('alternatives')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        html=(self.directory/'alternatives.html').read_text()
        self.assertIn('<msup>',html)
        question=self.read_spec('alternatives')['questions'][1]
        self.assertEqual(question['alternatives'],['color'])
        self.assertEqual(question['answer'],'colour')
        self.assertIn('Yes.',question['feedback']['q1true'])
        result=self.compile('pdflatex','alternatives')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_grade_keys_include_alternatives_while_browser_data_omits_them(self):
        self.write_document('private-alternatives',r'\begin{question}A name.\answer{primary-secret}'
            r'\accept{alternative-secret}\end{question}',options='markingmode=grade,markingapi=/mark')
        result=self.convert('private-alternatives')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        key=json.loads((self.directory/'.webquiz-private/private-alternatives.json').read_text())
        validate_marking_config(key)
        self.assertEqual(key['questions'][0]['alternatives'],['alternative-secret'])
        data=self.read_spec('private-alternatives')
        self.assertEqual(data['questions'][1],{'type':'input'})
        self.assertNotIn('alternative-secret',(self.directory/'private-alternatives.html').read_text())

    def test_diagnostic_checks_resources_and_can_validate_receiver_models(self):
        source=self.write_document('diagnostic',r'\begin{question}Number?\answer[number]{unsupported(2)}\end{question}',
            options='markingmode=grade,markingapi=/mark')
        cmd=['python3',str(ROOT/'webquiz/webquiz.py'),'--diagnostics','--check-marking','--rcfile',str(self.directory/'webquizrc'),str(source)]
        (self.directory/'webquizrc').write_text('marking-api=\n')
        result=self.run_command(cmd)
        self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('Unsupported model answer',result.stdout)
        self.assertFalse(source.with_suffix('.html').exists())
        self.assertFalse((self.directory/'.webquiz-private').exists())

    def test_accept_outside_an_answer_has_a_useful_error(self):
        self.write_document('bad',r'\accept{colour}')
        result=self.compile('pdflatex','bad')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('accept',result.stdout)
