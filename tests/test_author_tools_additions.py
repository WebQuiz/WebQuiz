"""Author workflows preserve settings, rendered metadata and resource graphs."""
from contextlib import chdir
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'webquiz'),str(ROOT)]
import webquiz_author as author
import webquiz_config as config
import webquiz_offline as offline
import webquiz_resources as resources
import webquiz_makequiz as make
import webquiz_layout as layout
from webquiz_util import MetaData
from test_review import settings
import test_encoding
from webquiz_grading import compare_answer, validate_marking_config


class AuthorAdditionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()

    def test_existing_rc_files_win_over_empty_configuration_directories(self):
        (self.root/'.config').mkdir()
        (self.root/'.webquizrc').write_text('theme=blue')
        with patch.object(config.os.path,'expanduser',return_value=str(self.root)):
            self.assertEqual(config.find_user_rcfile(),self.root/'.webquizrc')
            (self.root/'.dotfiles/config').mkdir(parents=True)
            self.assertEqual(config.find_user_rcfile(),self.root/'.webquizrc')
            (self.root/'.config/webquizrc').write_text('theme=light')
            self.assertEqual(config.find_user_rcfile(),self.root/'.config/webquizrc')

    def build(self,text='<title>Quiz</title>',options='',name='quiz'):
        source=self.root/(name+'.xml')
        source.write_text('<webquiz '+options+'>'+text+'<question><text>Question?</text>'
            '<answer comparison="string" prompt="true"><text>yes</text></answer></question></webquiz>')
        opts=SimpleNamespace(write_web_page=layout.write_web_page,talk=lambda msg:None,debugging=False)
        with chdir(self.root),patch.object(make.webquiz_util,'kpsewhich',side_effect=lambda n:str(ROOT/'latex'/n)):
            return make.MakeWebQuiz(name,source.name,opts,settings(),MetaData(ROOT/'latex/webquiz.ini'))

    def test_math_title_and_optional_stylesheet_and_symlink_output(self):
        markup='<title>Powers <math><msup><mi>x</mi><mn>2</mn></msup></math></title>'
        build=self.build(markup)
        html=build.html_path.read_text()
        self.assertIn('<msup>',html)
        self.assertNotIn('href="quiz/quiz.css"',html)
        self.assertIn('quiz.html',author.public_files(build))
        public=self.root/'public';public.mkdir()
        link=self.root/'linked'
        try:link.symlink_to(public,target_is_directory=True)
        except OSError:self.skipTest('symlinks unavailable')
        build=self.build(markup,options='web_directory="'+str(link)+'"')
        self.assertEqual(build.html_path.parent,public)
        self.assertIn('quiz.html',author.public_files(build))

    def test_svg_and_css_relocation_follow_dependencies_and_version_their_content(self):
        source=self.root/'assets';source.mkdir()
        png=source/'pixel.png';png.write_bytes(b'first')
        svg=source/'diagram.svg';svg.write_text('<svg><image href="pixel.png"/></svg>')
        css=source/'style.css';css.write_text('body {background:url("diagram.svg")}')
        outputs={};immutable=set();graph={}
        a=resources.relocate(css,Path('quiz'),outputs,immutable,graph)
        self.assertEqual(len(outputs),3)
        b=next(iter(graph[a]));c=next(iter(graph[b]))
        self.assertIn(b.name,outputs[a].decode());self.assertIn(c.name,outputs[b].decode())
        self.assertEqual(outputs[c],b'first')
        png.write_bytes(b'second')
        d=resources.relocate(css,Path('quiz'),outputs,immutable,graph)
        self.assertNotEqual(a,d)
        self.assertIn(a,outputs) # previous content versions remain unchanged

    def test_resource_cycles_and_private_extensions_are_rejected(self):
        svg=self.root/'loop.svg';svg.write_text('<svg><use href="other.svg#part"/></svg>')
        (self.root/'other.svg').write_text('<svg><use href="loop.svg#part"/></svg>')
        with self.assertRaisesRegex(ValueError,'Cyclic'):
            resources.relocate(svg,Path('quiz'),{},set(),{})
        (self.root/'private.json').write_text('{"answer":"secret"}')
        svg.write_text('<svg><image href="private.json"/></svg>')
        with self.assertRaisesRegex(ValueError,'non-public'):
            resources.relocate(svg,Path('quiz'),{},set(),{})

    def test_alternative_answers_work_in_source_and_minified_runtime_and_private_marker(self):
        helper=test_encoding.EncodingTests()
        for comparison,answer,alternatives,responses in [
            ('string','colour',['color'],[('colour',True),('color',True),('Color',False)]),
            ('normalised',"O'Brien",['École'],[("O’Brien",True),('E\u0301cole',True),('school',False)]),
            ('significant','0.30',['0.500'],[('0.1+0.2',False),('0.3004',True),('0.5004',True),('0.52',False)])]:
            question=dict(type='input',comparison=comparison,answer=answer,alternatives=alternatives)
            data=helper.generate([question])
            for filename in ('webquiz.js','webquiz.min.js'):
                helper.browser(data,'numeric',runtime=ROOT/'javascript'/filename,responses=responses)
            for response,correct in responses:
                self.assertEqual(compare_answer(response,question),correct)

    def test_local_library_cache_checks_integrity_and_never_extracts_paths(self):
        archive=io.BytesIO()
        with tarfile.open(fileobj=archive,mode='w:gz') as tar:
            for name,data in [('package/lib/browser/math.js',b'library'),('package/LICENSE',b'Licence')]:
                info=tarfile.TarInfo(name);info.size=len(data);tar.addfile(info,io.BytesIO(data))
        raw=archive.getvalue()
        import base64
        checksum=base64.b64encode(hashlib.sha512(raw).digest()).decode()
        with patch.dict(offline.PACKAGES,{'mathjs':('fixture',checksum)}),patch.object(offline,'urlopen',return_value=io.BytesIO(raw)) as request:
            files=offline.library_files('mathjs',self.root/'cache')
            self.assertEqual(files['__webquiz_assets__/mathjs/math.min.js'],b'library')
            offline.library_files('mathjs',self.root/'cache')
            self.assertEqual(request.call_count,1)
        unsafe=io.BytesIO()
        with tarfile.open(fileobj=unsafe,mode='w:gz') as tar:
            info=tarfile.TarInfo('package/../../outside');info.size=1;tar.addfile(info,io.BytesIO(b'x'))
        with patch.object(offline,'package_bytes',return_value=unsafe.getvalue()),self.assertRaisesRegex(ValueError,'Unsafe'):
            offline.library_files('mathjs')

    def test_native_watcher_input_list_excludes_its_generated_outputs(self):
        src=self.root/'quiz.tex';src.write_text('source')
        page=self.root/'quiz.html';page.write_text('generated')
        sub=self.root/'quiz';sub.mkdir();(sub/'image.svg').write_text('<svg/>')
        included=self.root/'shared.tex';included.write_text('author input')
        build=SimpleNamespace(source_path=src,html_path=page,quiz_name='quiz')
        watched=author.watch_inputs(build,[])
        self.assertIn(str(src),watched);self.assertIn(str(included),watched)
        self.assertNotIn(str(page),watched);self.assertNotIn(str(sub/'image.svg'),watched)
