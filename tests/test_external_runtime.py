"""External quizzes capture versioned source responses without browser grading."""
import base64
import json
import shutil
import subprocess
from types import SimpleNamespace
import unittest
import test_encoding


class ExternalRuntimeTests(unittest.TestCase):
    generate = test_encoding.EncodingTests.generate
    decode = test_encoding.EncodingTests.decode
    browser = test_encoding.EncodingTests.browser

    def quiz(self, time=0):
        return self.generate([
            dict(type='input', comparison='significant', answer='0.30',
                 feedback_right='SECRET feedback'),
            dict(type='single', items=[SimpleNamespace(correct='true' if i == 2 else 'false')
                                      for i in range(4)]),
            dict(type='multiple', items=[SimpleNamespace(correct='true' if i != 1 else 'false')
                                        for i in range(3)]),
        ], marking_mode='grade', marking_api='/mark', submit_button=True,
           shuffle_parts=True, shuffle_questions=True, time_limit=time)

    def test_external_submission_with_missing_mathjs_and_shuffled_choices(self):
        result = self.browser(self.quiz(), 'external_submission', mathFailure='missing', randomZero=True)
        self.assertEqual(result['payload']['answers'], ['0.1+0.2', 2, [2, 0]])

    def test_external_retry_preserves_raw_responses_and_attempt_identity(self):
        for failure in ['network', 'http', 'application', 'json']:
            with self.subTest(failure=failure):
                self.browser(self.quiz(), 'external_submission', randomZero=True,
                             mathFailure='missing', postFailure=failure)

    def test_external_expired_quiz_uses_predeadline_response_snapshot(self):
        self.browser(self.quiz(time=1), 'external_deadline', randomZero=True, mathFailure='missing')

    def test_old_runtime_is_rejected_before_initialising_external_quiz(self):
        if not shutil.which('node'):
            self.skipTest('Node.js required')
        from webquiz_templates import webquiz_init
        bootstrap = webquiz_init.format(number_questions=1, number_discussions=0,
            quiz_name_json='"quiz"', specifications_url_json='"quiz/wq-safe.js"',
            load_messages_json=json.dumps({'markingMode': 'grade',
                                          'runtimeLoadFailed': 'Update the runtime'}))
        code = bootstrap.split('>', 1)[1].rsplit('</script>', 1)[0]
        result = subprocess.run(['node', '-e', """
const vm=require('node:vm'),fs=require('node:fs');
let called=false;const warnings=[];
const old=()=>{called=true;};old.externalMarkingVersion=1;old.startPageVersion=1;
const context={window:{webQuizInit:old},webQuizInit:old,document:{
  querySelector:()=>null,
  createElement:()=>({setAttribute(){}}),documentElement:{dataset:{}},
  head:{appendChild(){}},body:{appendChild:n=>warnings.push(n.textContent)}}};
vm.runInNewContext(fs.readFileSync(0,'utf8'),context);
process.stdout.write(JSON.stringify({called,warnings,status:context.document.documentElement.dataset.webquizStatus}));
"""],input=code,text=True,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout), {'called': False,
            'warnings': ['Update the runtime'], 'status': 'webquiz_failed'})

    def test_unknown_public_marking_mode_fails_loading(self):
        script = self.generate([dict(type='input', comparison='string', answer='yes')])
        data = self.decode(script)
        data['markingMode'] = 'unknown'
        encoded = 'WQG1.' + base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip('=')
        self.browser(script, 'load_failure', failure='invalid-mode', payload=encoded)

    def test_old_runtime_is_rejected_for_versioned_store_submissions(self):
        if not shutil.which('node'):
            self.skipTest('Node.js required')
        from webquiz_templates import webquiz_init
        bootstrap = webquiz_init.format(number_questions=1, number_discussions=0,
            quiz_name_json='"quiz"', specifications_url_json='"quiz/wq-safe.js"',
            load_messages_json=json.dumps({'markingMode': 'store',
                                          'runtimeLoadFailed': 'Update the runtime'}))
        code = bootstrap.split('>', 1)[1].rsplit('</script>', 1)[0]
        result = subprocess.run(['node', '-e', """
const vm=require('node:vm'),fs=require('node:fs');let called=false;const warnings=[];
const old=()=>{called=true;};old.externalMarkingVersion=1;old.startPageVersion=1;
const context={window:{webQuizInit:old},webQuizInit:old,document:{
  querySelector:()=>null,
  createElement:()=>({setAttribute(){}}),documentElement:{dataset:{}},
  head:{appendChild(){}},body:{appendChild:n=>warnings.push(n.textContent)}}};
vm.runInNewContext(fs.readFileSync(0,'utf8'),context);
process.stdout.write(JSON.stringify({called,warnings}));
"""],input=code,text=True,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout), {'called': False, 'warnings': ['Update the runtime']})

    def test_base64_submission_runtime_is_rejected_for_both_marking_modes(self):
        from webquiz_templates import webquiz_init
        harness = r'''
const vm=require('node:vm'),fs=require('node:fs'),input=JSON.parse(fs.readFileSync(0,'utf8'));
let called=false;const warnings=[];
const init=()=>{called=true;};Object.assign(init,{encryptionVersion:1,revisionVersion:2,
  interfaceVersion:2,startPageVersion:1,externalMarkingVersion:1,markingModeVersion:input.version});
const context={window:{webQuizInit:init},webQuizInit:init,document:{querySelector:()=>null,
  createElement:()=>({setAttribute(){}}),documentElement:{dataset:{}},
  head:{appendChild(){}},body:{appendChild:n=>warnings.push(n.textContent)}}};
vm.runInNewContext(input.code,context);
process.stdout.write(JSON.stringify({called,warnings,status:context.document.documentElement.dataset.webquizStatus}));
'''
        for mode in ('store', 'grade'):
            bootstrap = webquiz_init.format(number_questions=1, number_discussions=0,
                quiz_name_json='"quiz"', specifications_url_json='"quiz/wq-safe.js"',
                load_messages_json=json.dumps({'markingMode': mode, 'runtimeLoadFailed': 'Update the runtime'}))
            code = bootstrap.split('>', 1)[1].rsplit('</script>', 1)[0]
            for version in (1, 2):
                with self.subTest(mode=mode, version=version):
                    result = subprocess.run(['node', '-e', harness],
                        input=json.dumps(dict(code=code, version=version)),
                        text=True, capture_output=True, timeout=10)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    response = json.loads(result.stdout)
                    self.assertEqual(response['called'], version == 2)
                    self.assertEqual(response['warnings'], [] if version == 2 else ['Update the runtime'])
