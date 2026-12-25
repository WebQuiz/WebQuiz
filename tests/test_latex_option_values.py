"""Option values must agree in native LaTeX, conversion and persistent settings."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import subprocess
import sys
import unittest

from latex_support import LatexTestCase, ROOT
from test_review import settings
from webquiz_xml import QuizHandler

BODY = r'\begin{question}One.\answer{1}\end{question}'


class StorageOptionTests(unittest.TestCase):
    def test_storage_aliases_are_normalised_without_fallback(self):
        for value, canonical in [('local','local'), ('LocalStorage','local'),
                                  ('SESSION','session'), (' sessionStorage ','session')]:
            with self.subTest(value=value):
                defaults=settings();defaults['store']=value
                self.assertEqual(defaults['store'],canonical)
                quiz=QuizHandler(defaults);quiz.set_default_attribute('store',value)
                self.assertEqual(quiz.store,canonical+'Storage')
        for value in ('sesion','persistent','',False,None):
            with self.subTest(value=value),redirect_stdout(io.StringIO()):
                defaults=settings()
                with self.assertRaises(SystemExit):defaults['store']=value
                self.assertEqual(defaults['store'],'local')
                with self.assertRaises(SystemExit):QuizHandler(defaults).set_default_attribute('store',str(value))


class LatexOptionValueTests(LatexTestCase):
    def check_values(self, name, options, values, flags=None):
        preamble=r'\makeatletter'+'\n'
        for key in values:
            preamble+=r'\typeout{VALUE-'+key+':'+r'\WebQuizSettings{'+key+'}}\n'
        for flag in flags or {}:
            preamble+=r'\typeout{FLAG-'+flag+':'+r'\ifWQ@'+flag+r' true\else false\fi}'+'\n'
        self.write_document(name,BODY,options=options,preamble=preamble+r'\makeatother')
        result=self.compile('pdflatex',name)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        for key,value in values.items():self.assertIn('VALUE-'+key+':'+value,result.stdout)
        for key,value in (flags or {}).items():self.assertIn('FLAG-'+key+':'+value,result.stdout)

    def test_explicit_false_does_not_enable_bare_flags(self):
        self.check_values('false-options',
            'feedback=false,onepage=false,submit=false,hidesidemenu=false,randomised=false,'
            'debugging=false,tikz=false,pst2pdf=false,showprogress=false,thememenu=false',
            {'feedback value':'false','onepage value':'false','submit value':'false',
             'hidesidemenu value':'false','shufflequestions value':'false',
             'shuffleparts value':'false','pst2pdf value':'false','showprogress value':'false',
             'thememenu value':'false'},
            {'Debugging':'false','Tikz':'false'})

    def test_bare_flags_and_negated_values_keep_their_meaning(self):
        self.check_values('bare-options',
            'feedback,onepage,submit,hidesidemenu,randomparts,debugging,tikz,pst2pdf,showprogress,thememenu',
            {'feedback value':'true','onepage value':'true','submit value':'true',
             'hidesidemenu value':'true','shufflequestions value':'false',
             'shuffleparts value':'true','pst2pdf value':'true','showprogress value':'true',
             'thememenu value':'true'},
            {'Debugging':'true','Tikz':'true'})
        self.check_values('negated-options',
            'nofeedback=false,separatepages=false,nosubmit=false,showsidemenu=false,fixedorder=false',
            {'feedback value':'true','onepage value':'true','submit value':'true',
             'hidesidemenu value':'true','shufflequestions value':'true'})
        self.check_values('false-modes','randomised,randomquestions=false,randomparts=false,randomorder=false',
            {'shufflequestions value':'false','shuffleparts value':'false'})

    def test_invalid_boolean_and_storage_values_fail_before_output(self):
        for option in ('feedback=maybe','onepage=0','nofeedback=no','debugging=maybe',
                       'tikz=no','pst2pdf=no','randomorder=no','showprogress=yes','thememenu=yes','store=sesion'):
            with self.subTest(option=option):
                self.write_document('invalid',BODY,options=option)
                result=self.compile('pdflatex','invalid')
                self.assertNotEqual(result.returncode,0,result.stdout)
                self.assertIn(option.split('=')[0]+' must',result.stdout)

    def test_native_storage_aliases_and_time_validation(self):
        for i,(option,value) in enumerate((('local','local'),('LOCALSTORAGE','local'),
                                          ('Session','session'),('sessionStorage','session'))):
            self.check_values('store-'+str(i),'store='+option+',time=+002',{'store':value,'time':'+002'})
        for time in ('-1','1.5','many'):
            self.write_document('bad-time',BODY,options='time='+time)
            result=self.compile('pdflatex','bad-time')
            self.assertNotEqual(result.returncode,0,result.stdout)
            self.assertIn('time_limit must',result.stdout)

    def test_boolean_values_reach_html_and_xml(self):
        self.write_document('converted',BODY,
            options='feedback=false,onepage=false,submit=false,debugging=false,tikz=false,'
                    'pst2pdf=false,showsidemenu=false,randomorder=false,store=SESSIONSTORAGE')
        result=self.convert('converted',retain_xml=True)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        attrs=self.read_xml('converted').attrib
        for key in ('feedback','one_page','submit_button','debugging','pst2pdf','shuffle_questions','shuffle_parts'):
            self.assertEqual(attrs[key],'false')
        self.assertEqual(attrs['store'],'session')
        spec=self.read_spec('converted')
        self.assertFalse(spec['feedback']);self.assertFalse(spec['onePage']);self.assertFalse(spec['startPage'])
        self.assertEqual(spec['store'],'sessionStorage')

    def test_invalid_store_cannot_replace_a_working_quiz_or_rc_file(self):
        self.write_document('bad-store',BODY,options='store=sesion')
        page=self.directory/'bad-store.html';page.write_text('working old quiz')
        result=self.convert('bad-store')
        self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual(page.read_text(),'working old quiz')
        config=self.directory/'settings';config.write_text('store = session\n')
        result=self.run_command([sys.executable,str(ROOT/'webquiz/webquiz.py'),'--rcfile',str(config),'--settings','store=sesion'])
        self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('store must be local or session',result.stdout+result.stderr)
        self.assertEqual(config.read_text(),'store = session\n')

    def test_error_helper_supplies_help_without_consuming_following_token(self):
        self.write_document('help-argument',BODY+r'''\makeatletter
\renewcommand\PackageError[3]{}
\WQ@Error{Demonstration}\typeout{ERROR-HELP-SENTINEL}
\makeatother''')
        result=self.compile('pdflatex','help-argument')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('ERROR-HELP-SENTINEL',result.stdout)


if __name__=='__main__':unittest.main()
