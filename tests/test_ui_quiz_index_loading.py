"""The optional quiz index must execute after its asynchronous runtime."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
from webquiz_templates import webquiz_init


@unittest.skipUnless(shutil.which('node'), 'Node.js required')
class QuizIndexLoadingTests(unittest.TestCase):
    def test_early_index_response_waits_for_runtime_and_records_load_state(self):
        bootstrap = webquiz_init.format(number_questions=1, number_discussions=0,
            quiz_name_json='"quiz"', specifications_url_json='"quiz/wq-safe.js"',
            load_messages_json='{}').split('>', 1)[1].rsplit('</script>', 1)[0]
        result = subprocess.run(['node', '-e', r"""
const assert = require('node:assert/strict'), vm = require('node:vm'), fs = require('node:fs');
const events = [], runtimeListeners = {}, scripts = new Map();
const context = {window: {}, setTimeout, clearTimeout};
const runtime = {dataset: {},
  addEventListener(name, callback) {runtimeListeners[name] = callback;},
  removeEventListener(name) {delete runtimeListeners[name];}};
scripts.set('webquiz-runtime', runtime);
context.document = {
  getElementById: id => scripts.get(id), querySelector: () => null,
  createElement: () => ({dataset: {}}),
  head: {appendChild(index) {
    assert.equal(typeof context.WQ, 'object', 'index executed before runtime');
    events.push('index'); scripts.set(index.id, index);
    context.WQ.quizIndex = [['A quiz', 'quiz.html']];
    index.onload();
  }}
};
const ready = vm.runInNewContext(fs.readFileSync(0, 'utf8'), context);
assert.deepEqual(events, [], 'index requested before asynchronous runtime was ready');
context.WQ = {set quizIndex(value) {events.push('populated');}};
const init = () => events.push('initialised');
Object.assign(init, {encryptionVersion:1, revisionVersion:2, interfaceVersion:1});
context.window.webQuizInit = context.webQuizInit = init;
runtime.dataset.webquizLoad = 'loaded'; runtimeListeners.load();
ready.then(() => {
  assert.deepEqual(events, ['index', 'populated', 'initialised']);
  const index = scripts.get('webquiz-quizindex');
  assert.equal(index.dataset.webquizLoad, 'loaded');
  index.onerror(); assert.equal(index.dataset.webquizLoad, 'failed');
  process.stdout.write('ok');
}).catch(error => {console.error(error); process.exitCode = 1;});
"""], input=bootstrap, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'ok')
