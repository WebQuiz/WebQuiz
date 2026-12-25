"""Modern MathJax startup and complete, verified offline dependencies."""
import io
from pathlib import Path
import subprocess
import sys
import tarfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
import webquiz_offline as offline
import webquiz_templates as templates


def archive(files):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode='w:gz') as bundle:
        for name, contents in files.items():
            member = tarfile.TarInfo('package/' + name)
            member.size = len(contents)
            bundle.addfile(member, io.BytesIO(contents))
    return output.getvalue()


class MathJaxTests(unittest.TestCase):
    def test_offline_mathjax_includes_dynamic_fonts_components_and_speech_maps(self):
        packages = {
            'mathjax': archive({'mml-chtml.js': b'component', 'input/mml/entities.js': b'entities',
                'sre/mathmaps/en.json': b'{}', 'LICENSE': b'license'}),
            '@mathjax/mathjax-newcm-font': archive({'chtml.js': b'font',
                'chtml/dynamic/cyrillic.js': b'dynamic', 'chtml/woff2/mjx-ncm-cy.woff2': b'woff2',
                'cjs/chtml.js': b'not a browser component', 'LICENSE': b'font license'}),
        }
        with patch.object(offline, 'package_bytes', side_effect=lambda name, cache: packages[name]):
            files = offline.library_files('mathjax', Path('unused-cache'))
        self.assertIn('__webquiz_assets__/mathjax/input/mml/entities.js', files)
        self.assertIn('__webquiz_assets__/mathjax/sre/mathmaps/en.json', files)
        self.assertIn('__webquiz_assets__/mathjax-newcm-font/chtml/dynamic/cyrillic.js', files)
        self.assertIn('__webquiz_assets__/mathjax-newcm-font/chtml/woff2/mjx-ncm-cy.woff2', files)
        self.assertFalse(any('/cjs/' in name for name in files))

    def test_quiz_bootstrap_waits_for_mathjax_startup_not_only_script_load(self):
        import shutil
        if not shutil.which('node'):
            self.skipTest('Node.js is required')
        bootstrap = templates.webquiz_init.format(number_questions=0, number_discussions=0,
            quiz_name_json='"quiz"', specifications_url_json='"quiz/data.js"', load_messages_json='{}')
        code = bootstrap.split('>', 1)[1].rsplit('</script>', 1)[0]
        harness = r'''
const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
let release, calls=0;
const init=()=>{calls++;};
Object.assign(init,{encryptionVersion:1,revisionVersion:2,interfaceVersion:2});
const window={webQuizInit:init, MathJax:{startup:{promise:new Promise(resolve=>{release=resolve;})}}};
const context={window,webQuizInit:init,setTimeout,clearTimeout,document:{
  getElementById:()=>({dataset:{webquizLoad:'loaded'}}),querySelector:()=>null,
  createElement:()=>({}),head:{appendChild(){}}}};
vm.runInNewContext(fs.readFileSync(0,'utf8'),context);
assert.equal(calls,0);
release();
setImmediate(()=>{assert.equal(calls,1);process.stdout.write('startup awaited');});
'''
        result = subprocess.run(['node', '-e', harness], input=code, text=True,
                                capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, 'startup awaited')


if __name__ == '__main__':
    unittest.main()
