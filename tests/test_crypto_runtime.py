"""Real Web Crypto decryption across Python-generated quiz fixtures and Node."""
import base64
import json
import subprocess
import unittest

import test_encoding


def unpack(value):
    return bytearray(base64.urlsafe_b64decode(value + '=' * (-len(value) % 4)))


def packed(value):
    return base64.urlsafe_b64encode(value).decode('ascii').rstrip('=')


class CryptoRuntimeTests(unittest.TestCase):
    generate = test_encoding.EncodingTests.generate
    decode = test_encoding.EncodingTests.decode
    browser = test_encoding.EncodingTests.browser

    def quiz(self, answer='école 🧪'):
        return self.generate([dict(type='input', comparison='string', answer=answer,
                                  feedback_right='<p>Bravo — réponse privée 🧪.</p>')])

    def test_key_is_only_in_matching_html_and_feedback_decrypts_in_browser(self):
        script = self.quiz()
        self.assertTrue(script.startswith('WQ1.'))
        self.assertIn(script.key, self.generated_header)
        self.assertNotIn(script.key, script)
        self.assertIn('webquiz-data-key', self.generated_header)
        self.assertIn('quizKey', self.generated_bootstrap)
        self.assertNotIn('réponse privée', script)
        self.browser(script, 'crypto_feedback', answer='école 🧪')

    def test_html_bootstrap_passes_its_own_key_and_requires_new_cdn_runtime(self):
        script = self.quiz()
        bootstrap = self.generated_bootstrap.split('>', 1)[1].rsplit('</script>', 1)[0]
        harness = r'''
const vm=require('node:vm'),fs=require('node:fs'),input=JSON.parse(fs.readFileSync(0,'utf8'));
const calls=[],warnings=[];
const initialise=(...args)=>calls.push(args);
initialise.encryptionVersion=input.version;
initialise.interfaceVersion=2;
initialise.revisionVersion=input.revision;
const page={window:{webQuizInit:initialise},webQuizInit:initialise,document:{
 querySelector:selector=>selector==='meta[name="webquiz-data-key"]'?({content:input.key}):null,createElement:()=>({setAttribute(){}}),
 documentElement:{dataset:{}},head:{appendChild(){}},
 body:{appendChild(node){warnings.push(node.textContent);}}
}};
vm.runInNewContext(input.bootstrap,page);
process.stdout.write(JSON.stringify({calls,warnings,status:page.document.documentElement.dataset.webquizStatus}));
'''
        for version, revision in ((None, 2), (1, None), (1, 1), (1, 2)):
            with self.subTest(version=version, revision=revision):
                result = subprocess.run(['node', '-e', harness],
                    input=json.dumps(dict(bootstrap=bootstrap, key=script.key, version=version, revision=revision)),
                    text=True, capture_output=True, timeout=20)
                self.assertEqual(result.returncode, 0, result.stderr)
                state = json.loads(result.stdout)
                if version == 1 and revision == 2:
                    self.assertEqual(state['calls'][0][5], script.key)
                    self.assertEqual(state['warnings'], [])
                else:
                    self.assertEqual(state['calls'], [])
                    self.assertEqual(state['status'], 'webquiz_failed')
                    self.assertTrue(state['warnings'])

    def test_modified_ciphertext_nonce_tag_and_wrong_keys_fail_closed(self):
        script = self.quiz()
        payload = unpack(script[4:])
        for position in (0, 12, len(payload) - 1):
            changed = payload.copy()
            changed[position] ^= 1
            with self.subTest(position=position):
                self.browser(script, 'load_failure', payload='WQ1.' + packed(changed), failure='crypto')
        wrong_key = unpack(script.key)
        wrong_key[0] ^= 1
        for key in (None, '', 'too-short', packed(wrong_key)):
            with self.subTest(key=key):
                self.browser(script, 'load_failure', keyOverride=key, failure='crypto')

    def test_missing_web_crypto_and_insecure_context_show_bootstrap_translation(self):
        script = self.quiz()
        message = 'Ce quiz nécessite HTTPS et Web Crypto.'
        for failure in ('missing', 'subtle-missing', 'insecure'):
            with self.subTest(failure=failure):
                self.browser(script, 'load_failure', cryptoFailure=failure,
                             loadMessages={'cryptoUnavailable': message}, expectedWarning=message)

    def test_no_grading_or_feedback_before_authenticated_decryption(self):
        self.browser(self.quiz(), 'crypto_pending', answer='école 🧪')

    def test_moving_page_and_loading_assets_from_a_cdn_does_not_change_key(self):
        script = self.quiz()
        for path in ('/chemistry/unicode.html', '/moved/course/revision/unicode.html'):
            with self.subTest(path=path):
                self.browser(script, 'inputs', answers=['école 🧪'], pagePath=path,
                             specificationsUrl='https://assets.example.org/quiz/data.js')

    def test_fresh_key_and_nonce_do_not_discard_unchanged_progress(self):
        script = self.quiz()
        rebuilt = self.quiz()
        self.assertNotEqual(script, rebuilt)
        self.assertNotEqual(script.key, rebuilt.key)
        self.assertEqual(self.decode(script), self.decode(rebuilt))
        self.browser(script, 'crypto_rekey', answer='école 🧪', secondScript=rebuilt, secondKey=rebuilt.key)
        # The old page remains usable with its own immutable data and key.
        self.browser(script, 'inputs', answers=['école 🧪'])

    def test_changed_answer_invalidates_progress_including_astral_unicode(self):
        script = self.quiz()
        changed = self.quiz('école 🧫')
        self.browser(script, 'crypto_rekey', answer='école 🧪', secondScript=changed,
                     secondKey=changed.key, changedContent=True)

    def test_old_unreleased_data_formats_are_rejected(self):
        script = self.quiz()
        plain = base64.urlsafe_b64encode(b'{"questions":[null]}').decode()[::-1]
        for payload in (plain, 'WQ.manna("' + plain + '");', 'WQ2.' + script[4:]):
            with self.subTest(payload=payload):
                self.browser(script, 'load_failure', payload=payload, failure='format')

    def test_public_grade_data_needs_no_crypto_and_cannot_downgrade_browser_answers(self):
        script = self.generate([dict(type='input', comparison='string', answer='PRIVATE')],
                               marking_mode='grade', marking_api='/mark')
        self.assertTrue(script.startswith('WQG1.'))
        self.assertIsNone(script.key)
        self.assertNotIn('webquiz-data-key', self.generated_header)
        self.browser(script, 'crypto_grade', cryptoFailure='missing')
        browser = self.quiz()
        # Relabelling encrypted browser data cannot select a plaintext fallback.
        self.browser(browser, 'load_failure', payload='WQG1.' + browser[4:], failure='format')


if __name__ == '__main__':
    unittest.main()
