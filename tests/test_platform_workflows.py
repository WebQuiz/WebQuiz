"""Native paths and CLI workflows; no TeX installation is needed for XML inputs."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT=Path(__file__).resolve().parents[1]


class PlatformWorkflowsTests(unittest.TestCase):
    def test_unicode_paths_missing_optional_css_and_relative_output_bundle(self):
        with tempfile.TemporaryDirectory(prefix='webquiz platform ') as temporary:
            root=Path(temporary)
            source=root/'école quiz.xml'
            source.write_text('<webquiz><title>Powers <math><msup><mi>x</mi><mn>2</mn></msup></math></title>'
                '<question><text>A colour?</text><answer comparison="string" prompt="true">'
                '<text>private-model-sentinel</text></answer><alternative><text>private-alternative-sentinel</text></alternative></question></webquiz>',encoding='utf-8')
            rc=root/'selected.rc';rc.write_text('marking-api =\nmarking-mode = store\n',encoding='utf-8')
            result=subprocess.run([sys.executable,str(ROOT/'webquiz/webquiz.py'),'-qq','--rcfile',str(rc),
                '--web-directory','public files','--bundle',str(source)],cwd=root,
                capture_output=True,text=True,encoding='utf-8',timeout=30,
                env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','PYTHONUTF8':'1'})
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            public=root/'public files'
            with zipfile.ZipFile(public/'école quiz-upload.zip') as archive:
                self.assertIn('école quiz.html',archive.namelist())
                self.assertIn('<msup>',archive.read('école quiz.html').decode('utf-8'))
                self.assertFalse(any(name.endswith(('.json','.tex','.xml','.csv')) for name in archive.namelist()))
            self.assertEqual(list(root.glob('*.html')),[])

    def test_private_api_configuration_can_be_generated_on_this_platform(self):
        with tempfile.TemporaryDirectory(prefix='webquiz api ') as temporary:
            root=Path(temporary)
            source=root/'private.xml'
            source.write_text('<webquiz marking_mode="grade" marking_api="/mark"><title>Private</title>'
                '<question><text>A colour?</text><answer comparison="string" prompt="true">'
                '<text>private-model-sentinel</text></answer><alternative><text>private-alternative-sentinel</text></alternative></question></webquiz>',encoding='utf-8')
            rc=root/'settings';rc.write_text('marking-api=\n',encoding='utf-8')
            result=subprocess.run([sys.executable,str(ROOT/'webquiz/webquiz.py'),'-qq','--rcfile',str(rc),str(source)],
                cwd=root,capture_output=True,text=True,encoding='utf-8',timeout=60)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertTrue((root/'.webquiz-private/private.json').is_file())
            self.assertNotIn('private-model-sentinel',(root/'private.html').read_text(encoding='utf-8'))
