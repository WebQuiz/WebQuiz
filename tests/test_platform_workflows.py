"""Native paths and CLI workflows; no TeX installation is needed for XML inputs."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
import webquiz_util


class PlatformWorkflowsTests(unittest.TestCase):
    def test_mathjax_browser_fixture_settings_do_not_import_the_unix_receiver(self):
        # The native-path CI step runs before Selenium is installed. Stub only
        # that browser dependency and make Unix-only imports unavailable, as
        # they are on Windows; load the real fixture and construct its settings.
        probe = r'''
import builtins, runpy, sys, types
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root / 'tests'))
selenium = types.ModuleType('selenium')
webdriver = types.ModuleType('selenium.webdriver')
support = types.ModuleType('selenium.webdriver.support')
ui = types.ModuleType('selenium.webdriver.support.ui')
selenium.webdriver = webdriver
ui.WebDriverWait = object
sys.modules.update({'selenium': selenium, 'selenium.webdriver': webdriver,
                    'selenium.webdriver.support': support, 'selenium.webdriver.support.ui': ui})
ordinary_import = builtins.__import__
def portable_import(name, *args, **kwargs):
    if name in ('fcntl', 'webquiz_record'):
        raise ModuleNotFoundError('Unix recorder is unavailable on this platform: ' + name)
    return ordinary_import(name, *args, **kwargs)
builtins.__import__ = portable_import
fixture = runpy.run_path(str(root / 'tests/browser_mathjax.py'), run_name='mathjax_portability_probe')
configuration = fixture['factory_settings']()
assert configuration['theme'] == 'default'
assert configuration['marking_api'] == ''
assert configuration.debugging is False
assert 'test_review' not in sys.modules
print('Portable MathJax settings loaded')
'''
        result = subprocess.run([sys.executable, '-B', '-c', probe, str(ROOT)],
            cwd=ROOT, text=True, capture_output=True, timeout=30,
            env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONUTF8': '1'})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Portable MathJax settings loaded', result.stdout)

    def test_windows_acl_child_rebuilds_module_paths_without_changing_parent(self):
        process = subprocess.CompletedProcess([], 0, '', '')
        with patch.dict(os.environ, {'PSModulePath': 'incompatible-core-modules',
                                    'WEBQUIZ_TEST_ENV': 'keep'}), \
                patch.object(webquiz_util.subprocess, 'run', return_value=process) as run:
            webquiz_util.restrict_windows_path(ROOT / 'private-test-path')
            arguments = run.call_args.kwargs
            self.assertFalse(any(key.upper() == 'PSMODULEPATH' for key in arguments['env']))
            self.assertEqual(arguments['env'].get('WEBQUIZ_TEST_ENV'), 'keep')
            self.assertEqual(os.environ.get('PSModulePath'), 'incompatible-core-modules')

    def test_windows_acl_failure_still_rejects_private_publication(self):
        process = subprocess.CompletedProcess([], 1, '', 'ACL test failure')
        with patch.object(webquiz_util.subprocess, 'run', return_value=process), \
                self.assertRaisesRegex(OSError, 'Cannot make the API directory private'):
            webquiz_util.restrict_windows_path(ROOT / 'private-test-path')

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
