#!/usr/bin/env python3
# WebQuiz | Interface options and generated markup regressions
# Copyright (C) Andrew Mathas, University of Sydney.
# Distributed under the GNU General Public License, version 3 or later.
# This file is part of the WebQuiz system.
"""Check public options and author syntax with the actual conversion pipeline."""
from contextlib import redirect_stdout
from html.parser import HTMLParser
import io
from pathlib import Path
import unittest

from test_review import settings
import test_encoding
from webquiz_xml import QuizHandler
from latex_support import LatexTestCase


class InterfaceOptionsTests(unittest.TestCase):
    def test_typed_settings_and_document_overrides(self):
        values={'check_on':'change','answer_width':32,'menu_style':'drawer','layout':'reading','show_progress':False}
        config=settings()
        for key,value in values.items():config[key]=value
        quiz=QuizHandler(config);quiz.start_webquiz({})
        for key,value in values.items():self.assertEqual(getattr(quiz,key),value)
        quiz=QuizHandler(config)
        quiz.start_webquiz({'check_on':'button','answer_width':'24','menu_style':'sidebar','layout':'wide','show_progress':'true'})
        self.assertEqual((quiz.check_on,quiz.answer_width,quiz.menu_style,quiz.layout,quiz.show_progress),('button',24,'sidebar','wide',True))

    def test_invalid_values_fail(self):
        for key,values in {'check_on':['blur',''], 'answer_width':[0,121,'3.2'], 'solution_after':[-1,100,'x'],
                           'menu_style':['small'], 'layout':['narrow'], 'show_progress':['yes']}.items():
            for value in values:
                with self.subTest(key=key,value=value),redirect_stdout(io.StringIO()),self.assertRaises(SystemExit):
                    settings()[key]=value

    def test_field_width_does_not_reveal_model_length_and_checking_is_explicit(self):
        helper=test_encoding.EncodingTests()
        for model in ('x','a much longer model answer'):
            helper.generate([dict(type='input',comparison='string',answer=model)])
            self.assertIn('size="20"',helper.generated_html)
            self.assertNotIn('onChange=',helper.generated_html)
            self.assertIn('submitAnswer(1)',helper.generated_html)
            self.assertIn('<fieldset',helper.generated_html)
            self.assertIn('<legend',helper.generated_html)
        data=helper.generate([dict(type='input',comparison='string',answer='x')],check_on='change',answer_width=32,menu_style='drawer',show_progress=False)
        spec=helper.decode(data)
        self.assertEqual((spec['checkOn'],spec['menuStyle'],spec['showProgress']),('change','drawer',False))
        self.assertIn('size="32"',helper.generated_html)
        self.assertNotIn('name="answer"',helper.generated_html)


class InterfaceLatexTests(LatexTestCase):
    def test_theme_menu_can_be_removed(self):
        pages=[]
        for name,options in (('menu',''),('locked','thememenu=false')):
            self.write_document(name,r'\begin{question}Name a subject.\answer{algebra}\end{question}',options=options)
            result=self.convert(name)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            pages.append((self.directory/(name+'.html')).read_text(encoding='utf-8'))
        menu,locked=pages
        self.assertIn('<select disabled id="theme-menu">',menu)
        class Controls(HTMLParser):
            def __init__(self, html):
                super().__init__()
                self.nodes=[]
                self.parents=[]
                self.feed(html)
            def handle_starttag(self, tag, attributes):
                attrs=dict(attributes)
                self.nodes.append((tag,attrs,tuple(self.parents)))
                if tag not in {'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}:
                    self.parents.append((tag,attrs.get('id')))
            def handle_endtag(self, tag):
                for index in range(len(self.parents)-1,-1,-1):
                    if self.parents[index][0]==tag:
                        del self.parents[index:]
                        break
        controls=Controls(menu).nodes
        by_id={attrs['id']:(tag,attrs,parents) for tag,attrs,parents in controls if 'id' in attrs}
        tag,attrs,_=by_id['quiz-settings']
        self.assertEqual(tag,'div')
        tag,attrs,parents=by_id['quiz-settings-toggle']
        self.assertEqual(tag,'button')
        self.assertIn(('div','quiz-settings'),parents)
        self.assertEqual(attrs['type'],'button')
        self.assertEqual(attrs['aria-expanded'],'false')
        self.assertEqual(attrs['aria-controls'],'quiz-settings-panel')
        self.assertEqual((attrs['aria-label'],attrs['title']),('Settings','Settings'))
        tag,attrs,_=by_id['quiz-settings-panel']
        self.assertIn('hidden',attrs,'Settings must be collapsed before JavaScript runs')
        self.assertIn(('div','quiz-settings-panel'),by_id['theme-menu'][2])
        icons=[attrs for tag,attrs,parents in controls if tag=='svg' and
               ('button','quiz-settings-toggle') in parents]
        self.assertEqual(len(icons),1)
        self.assertEqual(icons[0].get('aria-hidden'),'true')
        self.assertEqual(icons[0].get('focusable'),'false')
        # A saved choice has to be applied before the page is first painted.
        self.assertLess(menu.index("getItem('webquiz-theme')"),menu.index('rel="stylesheet"'))
        self.assertNotIn('theme-menu',locked)
        self.assertIn('id="quiz-settings-toggle"',locked)
        for control in ('text-size-menu','line-spacing-menu','reading-layout-menu'):
            self.assertIn('id="'+control+'"',menu)
            self.assertIn('id="'+control+'"',locked)
        self.assertNotIn('webquiz-theme',locked)

    def test_all_interface_options_reach_published_quiz(self):
        self.write_document('interface',r'\begin{question}Name a subject.\answer{algebra}\end{question}',
            options='checkon=change,answerwidth=32,menustyle=drawer,layout=reading,showprogress=false,thememenu=false')
        result=self.convert('interface',retain_xml=True)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        attrs=self.read_xml('interface').attrib
        for key,value in {'check_on':'change','answer_width':'32','menu_style':'drawer','layout':'reading','show_progress':'false','theme_menu':'false'}.items():
            self.assertEqual(attrs[key],value)
        spec=self.read_spec('interface')
        self.assertEqual((spec['checkOn'],spec['menuStyle'],spec['showProgress']),('change','drawer',False))
        html=(self.directory/'interface.html').read_text()
        self.assertIn('data-webquiz-layout="reading"',html)
        self.assertIn('size="32"',html)

    def test_bad_interface_options_have_clear_latex_errors(self):
        for option in ('checkon=blur','menustyle=tiny','layout=small','showprogress=yes','answerwidth=0','answerwidth=121','solutionafter=100','solutionafter=-1'):
            with self.subTest(option=option):
                self.write_document('invalid',r'\begin{question}Test.\answer{x}\end{question}',options=option)
                result=self.compile('pdflatex','invalid')
                self.assertNotEqual(result.returncode,0,result.stdout)
                self.assertIn(option.split('=')[0],result.stdout)


if __name__=='__main__':unittest.main()
