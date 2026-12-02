"""URLs must survive the real TeX4ht XML and HTML emission stages unchanged."""
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree

from specifications import read_specifications

ROOT = Path(__file__).resolve().parents[1]


class Links(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.urls = []
        self.feed(text)

    def handle_starttag(self, tag, attributes):
        if tag == 'a':
            self.urls.append(dict(attributes).get('href'))


class UrlEmissionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        missing = [tool for tool in ('make4ht', 'kpsewhich') if not shutil.which(tool)]
        if missing:
            raise RuntimeError('URL regression tests require ' + ', '.join(missing))

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='webquiz-url-test-')
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.env = dict(os.environ,
            TEXINPUTS=str(ROOT / 'latex') + os.pathsep + os.environ.get('TEXINPUTS', '') + os.pathsep,
            TEXMFVAR=str(self.directory / 'texmf-var'),
            TEXMFCONFIG=str(self.directory / 'texmf-config'),
            VARTEXFONTS=str(self.directory / 'fonts'), PYTHONDONTWRITEBYTECODE='1')

    def run_command(self, command):
        result = subprocess.run(command, cwd=self.directory, env=self.env,
                                capture_output=True, text=True, errors='replace', timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def xml(self, tex):
        (self.directory / 'quiz.tex').write_text(tex, encoding='utf-8')
        self.run_command(['make4ht', '--config', 'webquiz.cfg', '--mode', 'draft', 'quiz.tex'])
        log = (self.directory / 'quiz.log').read_text(encoding='utf-8', errors='replace')
        self.assertNotRegex(log, r'(?m)^! ', log[-4000:])
        return ElementTree.parse(self.directory / 'quiz.html').getroot()

    def html(self):
        rcfile = self.directory / 'settings'
        rcfile.write_text('webquiz-url = /WebQuiz\nlanguage = english\n', encoding='utf-8')
        self.run_command([sys.executable, str(ROOT / 'webquiz/webquiz.py'), '-qq', '--latex',
            '--rcfile', str(rcfile), '--webquiz-layout', 'webquiz_layout', '--make4ht', '', 'quiz.tex'])
        return (self.directory / 'quiz.html').read_text(encoding='utf-8')

    def test_all_metadata_urls_keep_percent_query_fragment_and_quotes(self):
        tex = r'''\documentclass[markingapi={https://example.org/mark?a=1\&b="café"}]{webquiz}
\title{Metadata URLs}
\UnitCode{U100}\UnitName{A unit}
\UnitURL{https://example.org/caf\%C3\%A9/a_b?q="value"\&other='value'\#part}
\QuizzesURL{https://example.org/quizzes?a=1\&b="two"}
\Department{A department}\DepartmentURL{https://example.org/dept?q="one"\&b=2}
\Institution{An institution}\InstitutionURL{https://example.org/uni/'one'?b=2\&c=3}
\BreadCrumbs{unitcode | unitname | department | institution | quizindex | Home https://example.org/caf\%C3\%A9/?q="x"\&a=2}
\begin{document}
\begin{question}Write oui.\answer{oui}\end{question}
\end{document}'''
        root = self.xml(tex)
        expected = {
            'unit': 'https://example.org/caf%C3%A9/a_b?q="value"&other=\'value\'#part',
            'quizzes': 'https://example.org/quizzes?a=1&b="two"',
            'department': 'https://example.org/dept?q="one"&b=2',
            'institution': "https://example.org/uni/'one'?b=2&c=3",
            'marking': 'https://example.org/mark?a=1&b="café"',
            'home': 'https://example.org/caf%C3%A9/?q="x"&a=2',
        }
        self.assertEqual(root.find('unit_name').get('url'), expected['unit'])
        self.assertEqual(root.find('unit_name').get('quizzes_url'), expected['quizzes'])
        self.assertEqual(root.find('department').get('url'), expected['department'])
        self.assertEqual(root.find('institution').get('url'), expected['institution'])
        self.assertEqual(root.get('marking_api'), expected['marking'])
        self.assertIn(expected['home'], root.find('breadcrumb').get('breadcrumbs'))
        page = self.html()
        for key in ('unit', 'quizzes', 'department', 'institution', 'home'):
            self.assertIn(expected[key], Links(page).urls, key)
        data = read_specifications(self.directory / 'quiz/wq-quiz.js')
        self.assertEqual(data['markingApi'], expected['marking'])

    def test_compact_and_spaced_marking_options_preserve_values_with_spaces(self):
        for markingmode, markingapi, webdirectory, apidirectory in (
                ('markingmode', 'markingapi', 'webdirectory', 'apidirectory'),
                ('marking mode', 'marking api', 'web directory', 'api directory')):
            with self.subTest(markingmode=markingmode):
                root = self.xml(r'\documentclass[' + markingmode + r'''=grade,
''' + markingapi + r'''={/record?quiz=1\&lang=fr},
''' + webdirectory + r'''={public/café \& "web"},
''' + apidirectory + r'''={private/café \& "keys"}]{webquiz}
\title{Private marking paths}
\begin{document}\begin{question}Write oui.\answer{oui}
\end{question}\end{document}''')
                self.assertEqual(root.get('marking_mode'), 'grade')
                self.assertEqual(root.get('marking_api'), '/record?quiz=1&lang=fr')
                self.assertEqual(root.get('web_directory'), 'public/café & "web"')
                self.assertEqual(root.get('api_directory'), 'private/café & "keys"')
                self.assertNotIn('results_directory', root.attrib)

    def test_index_urls_are_not_truncated_at_either_quote_style(self):
        tex = r'''\documentclass[language=french]{webquiz}\usepackage[french]{babel}\title{URL index}
\begin{document}\begin{quizindex}
\quiz[https://example.org/caf\%C3\%A9/?q="one"\&other='two']{First}
\quiz*[https://example.org/second?a=1\&b=2\#part]{Second}
\end{quizindex}\end{document}'''
        root = self.xml(tex)
        expected = ['https://example.org/caf%C3%A9/?q="one"&other=\'two\'',
                    'https://example.org/second?a=1&b=2#part']
        self.assertEqual([item.get('url') for item in root.findall('.//index_item')], expected)
        page = self.html()
        for url in expected:
            self.assertIn(url, Links(page).urls)
        index = (self.directory / 'quizindex.js').read_text(encoding='utf-8')
        items = json.loads(index.removeprefix('WQ.quizIndex = ').strip().removesuffix(';'))
        self.assertEqual([item[1] for item in items], expected)

    def test_macro_prefix_unicode_and_literal_tilde_remain_url_characters(self):
        tex = r'''\documentclass{webquiz}\title{Unicode URL}
\def\URLBase{https://example.org}
\UnitURL{\URLBase/~café/a\_b\#part}
\UnitCode{U100}\UnitName{A unit}\BreadCrumbs{unitcode}
\begin{document}\begin{question}Write oui.\answer{oui}\end{question}\end{document}'''
        expected = 'https://example.org/~café/a_b#part'
        root = self.xml(tex)
        self.assertEqual(root.find('unit_name').get('url'), expected)
        self.assertIn(expected, Links(self.html()).urls)


if __name__ == '__main__':
    unittest.main()
