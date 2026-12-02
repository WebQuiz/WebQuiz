"""The generated start screen must not expose question navigation or forms."""
from contextlib import chdir
from html.parser import HTMLParser
import json
import re
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
import webquiz_layout
from webquiz_makequiz import MakeWebQuiz
from webquiz_util import MetaData
from test_review import settings

XML = '''<webquiz submit_button="{submit}"><title>Start screen</title>
<discussion><text>Instructions.</text></discussion>
<question><text>Two plus two?</text><answer comparison="integer" prompt="true"><text>4</text></answer></question>
<question><text>Three plus three?</text><answer comparison="integer" prompt="true"><text>6</text></answer></question>
</webquiz>'''


class Elements(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.ids = {}
        self.feed(html)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if 'id' in attrs:
            self.ids[attrs['id']] = attrs


class StartPageGenerationTests(unittest.TestCase):
    def build(self, submit):
        with tempfile.TemporaryDirectory(prefix='webquiz-start-generation-') as temporary, chdir(temporary):
            Path('quiz.xml').write_text(XML.format(submit=str(submit).lower()))
            options = SimpleNamespace(write_web_page=webquiz_layout.write_web_page,
                                      talk=lambda text: None, debugging=False)
            MakeWebQuiz('quiz', 'quiz.xml', options, settings(), MetaData(ROOT / 'latex/webquiz.ini'))
            return Path('quiz.html').read_text()

    def test_start_screen_hides_navigation_and_makes_question_blocks_inert(self):
        html = self.build(True)
        nodes = Elements(html).ids
        self.assertEqual(nodes['question-navigation']['style'], 'display:none;')
        self.assertEqual(nodes['quiz-timer-submit']['style'], 'display:none;')
        self.assertIn('<span id="question-number" class="question-label"></span>', html)
        for name in ('button1', 'button2', 'button-1'):
            self.assertEqual(nodes[name]['aria-disabled'], 'true')
            self.assertEqual(nodes[name]['tabindex'], '-1')
            self.assertNotIn('button-selected', nodes[name]['class'])
        for name in ('question1', 'question2', 'question-1'):
            self.assertIn('inert', nodes[name])
            self.assertEqual(nodes[name]['aria-hidden'], 'true')
            self.assertEqual(nodes[name]['style'], 'display:none;')

    def test_ordinary_quiz_keeps_navigation_available(self):
        nodes = Elements(self.build(False)).ids
        self.assertEqual(nodes['question-navigation']['style'], 'display:contents;')
        for name in ('button1', 'button-1'):
            self.assertEqual(nodes[name]['tabindex'], '0')
            self.assertNotIn('aria-disabled', nodes[name])
        self.assertNotIn('inert', nodes['question1'])

    def test_footer_links_to_current_ctan_page(self):
        html = self.build(True)
        self.assertIn('href="https://www.ctan.org/pkg/webquiz"', html)
        self.assertNotIn('maths.usyd.edu.au/u/mathas/WebQuiz/credits.html', html)

    @unittest.skipUnless(shutil.which('make4ht'), 'TeX4ht required')
    def test_shipped_untimed_start_page_example_compiles(self):
        with tempfile.TemporaryDirectory(prefix='webquiz-start-example-') as temporary:
            directory = Path(temporary)
            shutil.copy2(ROOT / 'doc/examples/start-page.tex', directory)
            (directory / 'settings').write_text('webquiz-url = /assets\n')
            result = subprocess.run([sys.executable, str(ROOT / 'webquiz/webquiz.py'),
                '-qq', '-d', '--rcfile', 'settings', 'start-page.tex'], cwd=directory,
                env={**os.environ, 'TEXINPUTS': str(ROOT / 'latex') + ':',
                     'PYTHONDONTWRITEBYTECODE': '1'}, text=True, capture_output=True, timeout=90)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            nodes = Elements((directory / 'start-page.html').read_text()).ids
            self.assertIn('starting-page', nodes)
            self.assertEqual(nodes['question-navigation']['style'], 'display:none;')
            self.assertEqual(nodes['submit-button']['style'], 'display:none;')

    @unittest.skipUnless(shutil.which('node'), 'Node.js required')
    def test_new_quizzes_require_runtime_with_encryption_support(self):
        for submit in (True, False):
            html = self.build(submit)
            code = re.search(r'<script type="module">(.*?)</script>', html, re.S)[1]
            result = subprocess.run(['node', '-e', """
const vm=require('node:vm'),fs=require('node:fs');let called=false;const warnings=[];
const old=()=>{called=true;};old.externalMarkingVersion=1;
const context={window:{webQuizInit:old},webQuizInit:old,document:{
  querySelector:()=>null,createElement:()=>({setAttribute(){}}),documentElement:{dataset:{}},
  head:{appendChild(){}},body:{appendChild:n=>warnings.push(n.textContent)}}};
vm.runInNewContext(fs.readFileSync(0,'utf8'),context);
process.stdout.write(JSON.stringify({called,warnings}));
"""],input=code,text=True,capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr)
            response=json.loads(result.stdout)
            self.assertFalse(response['called'])
            self.assertEqual(len(response['warnings']),1)
