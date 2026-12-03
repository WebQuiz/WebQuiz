# /// script
# requires-python = ">=3.12"
# dependencies = ["selenium"]
# ///
# ------------------------------------------------------------------------------
#     WebQuiz | Real-browser encryption and secure-context regression checks
# ------------------------------------------------------------------------------
#     Copyright (C) Andrew Mathas, University of Sydney
#
#     Distributed under the terms of the GNU General Public License (GPL),
#     version 3 or later. https://www.gnu.org/licenses/
#
#     This file is part of the WebQuiz system.
#     <Andrew.Mathas@sydney.edu.au>
# ------------------------------------------------------------------------------
"""Check encrypted quiz loading, portability, tampering and actual HTTP failure.

All author sources, generated pages and HTTP servers live in a temporary tree.
The simulated CDN serves the checkout assets from a different localhost port.
Chrome maps quiz.test to loopback for an ordinary, genuinely insecure HTTP
origin; no flag marks that origin secure or disables browser security.
"""
import argparse
import base64
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from urllib.parse import unquote, urlsplit

ANSWER = 'école 🧪'
FEEDBACK = 'Bravo — réponse privée 🧪.'
KEY_META = re.compile(r'<meta\s+name="webquiz-data-key"\s+content="([A-Za-z0-9_-]+)"\s*/?>')


class EncryptionHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, asset_root, **kwargs):
        self.asset_root = asset_root
        super().__init__(*args, **kwargs)

    def do_GET(self):
        path = urlsplit(self.path).path
        # Keep the optional quiz-index loader and favicon entirely offline.
        if path.endswith('/quizindex.js') or path == '/favicon.ico':
            self.send_response(204)
            self.end_headers()
            return
        if path.endswith(('.xml', '.tex', '.json', '.csv')):
            self.send_error(404)
            return
        if path == '/noop.js':
            self.send_response(200)
            self.send_header('Content-Type', 'text/javascript')
            self.end_headers()
            self.wfile.write(b'/* no-op display library */')
            return
        super().do_GET()

    def translate_path(self, path):
        path = unquote(urlsplit(path).path)
        if path.startswith('/_assets/'):
            return str(self.asset_root / path.removeprefix('/_assets/'))
        return super().translate_path(path)

    def log_message(self, *arguments):
        pass


@contextmanager
def fixture_server(directory, root, *, handler=EncryptionHandler):
    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(handler,
        directory=str(directory), asset_root=root))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


def build_fixture(root, source_directory, public, name='quiz', assets='/_assets'):
    source_directory.mkdir(parents=True, exist_ok=True)
    public.mkdir(parents=True, exist_ok=True)
    source = source_directory / (name + '.xml')
    source.write_text('''<webquiz language="french" marking_mode="store" submit_button="false"
      time_limit="0" one_page="false" feedback="true"><title>Chiffrement Unicode</title>
      <question><text>Entrez le mot et le symbole demandés.</text>
      <answer comparison="string" prompt="true"><text>''' + ANSWER + '''</text></answer>
      <when type="right"><text><![CDATA[<p>''' + FEEDBACK + '''</p>]]></text></when>
      <when type="wrong"><text>Réessayez.</text></when></question></webquiz>''', encoding='utf-8')
    settings = source_directory / 'settings'
    settings.write_text('webquiz-url = ' + json.dumps(assets) + '\nmathjax = /noop.js\n'
        'webquiz-layout = webquiz_layout\nlanguage = french\n', encoding='utf-8')
    result = subprocess.run([sys.executable, str(root / 'webquiz/webquiz.py'), '-qq',
        '--rcfile', str(settings), '--web-directory', str(public), str(source)],
        cwd=source_directory, env={**os.environ, 'TEXINPUTS': str(root / 'latex') + os.pathsep,
                                  'PYTHONDONTWRITEBYTECODE': '1'},
        text=True, errors='replace', capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError('Fixture conversion failed:\n' + result.stdout + result.stderr)
    html = (public / (name + '.html')).read_text(encoding='utf-8')
    assert KEY_META.search(html), 'The generator omitted the separate HTML key'
    assert ANSWER not in html and FEEDBACK not in html, 'Private model/feedback entered HTML'
    data = (public / name / ('wq-' + name + '.js')).read_text(encoding='ascii')
    assert data.startswith('WQ1.') and KEY_META.search(html)[1] not in data
    return html


def clone_fixture(public, relative):
    target = public / relative
    target.mkdir(parents=True, exist_ok=True)
    shutil.copy2(public / 'quiz.html', target / 'quiz.html')
    shutil.copytree(public / 'quiz', target / 'quiz')
    return target


def prepare_fixtures(root, sources, public, cdn):
    html = build_fixture(root, sources, public)
    clone_fixture(public, 'moved/course/revision')
    tampered = clone_fixture(public, 'tampered')
    for path in (tampered / 'quiz').glob('wq-*.js'):
        text = path.read_text(encoding='ascii').strip()
        payload = bytearray(base64.urlsafe_b64decode(text[4:] + '=' * (-len(text[4:]) % 4)))
        payload[-1] ^= 1
        path.write_text('WQ1.' + base64.urlsafe_b64encode(payload).decode('ascii').rstrip('='), encoding='ascii')
    wrong = clone_fixture(public, 'wrong-key')
    original_key = KEY_META.search(html)[1]
    key = bytearray(base64.urlsafe_b64decode(original_key + '=' * (-len(original_key) % 4)))
    key[0] ^= 1
    wrong_key = base64.urlsafe_b64encode(key).decode('ascii').rstrip('=')
    (wrong / 'quiz.html').write_text(KEY_META.sub(
        '<meta name="webquiz-data-key" content="' + wrong_key + '">', html), encoding='utf-8')
    missing = clone_fixture(public, 'missing-key')
    (missing / 'quiz.html').write_text(KEY_META.sub('', html), encoding='utf-8')
    build_fixture(root, sources / 'cdn', public / 'cdn', assets=cdn + '/_assets')


def make_driver():
    from selenium import webdriver
    options = webdriver.ChromeOptions()
    options.page_load_strategy = 'eager'
    for flag in ('--headless', '--disable-gpu', '--no-first-run', '--no-proxy-server',
                 '--force-color-profile=srgb', '--host-resolver-rules=MAP quiz.test 127.0.0.1'):
        options.add_argument(flag)
    options.set_capability('goog:loggingPrefs', {'browser': 'ALL'})
    driver = webdriver.Chrome(options=options)
    driver.set_page_load_timeout(10)
    # Favicon links do not participate in grading or the encryption test.
    driver.execute_cdp_cmd('Network.enable', {})
    driver.execute_cdp_cmd('Network.setBlockedURLs', {'urls': ['https://avatars.githubusercontent.com/*']})
    return driver


def wait_status(driver, expected):
    from selenium.webdriver.support.ui import WebDriverWait
    WebDriverWait(driver, 8).until(lambda browser: browser.execute_script(
        'return document.documentElement.dataset.webquizStatus') == expected)


def inspect_context(driver):
    return driver.execute_script('''return {
      origin: location.origin, secure: isSecureContext,
      crypto: !!(window.crypto && window.crypto.subtle),
      runtime: new URL([...document.scripts].find(s => /javascript\\/webquiz(?:\\.min)?\\.js/.test(s.src)).src).origin,
      status: document.documentElement.dataset.webquizStatus};''')


def check_positive(driver, url, output, name, *, cdn_origin=None):
    driver.get(url)
    wait_status(driver, 'webquiz_initialised')
    context = inspect_context(driver)
    assert context['secure'] is True and context['crypto'] is True, context
    if cdn_origin is not None:
        assert context['runtime'] == cdn_origin and context['runtime'] != context['origin'], context
    driver.execute_script("document.forms.Q1Form.elements.response.value=arguments[0]", ANSWER)
    driver.find_element('css selector', '#Q1Form input[name=answer]').click()
    assert driver.execute_script("return document.getElementById('button1').classList.contains('star')")
    assert FEEDBACK in driver.find_element('id', 'feedback1').text
    assert driver.execute_script("return [...document.querySelectorAll('.warning')].length") == 0
    driver.save_screenshot(str(output / (name + '.png')))
    return {'case': name, **context, 'unicodeCorrect': True, 'feedbackDecrypted': True}


def check_failure(driver, url, output, name, *, expected_warning=None, insecure=False):
    driver.get(url)
    wait_status(driver, 'webquiz_failed')
    context = inspect_context(driver)
    assert context['secure'] is (not insecure), context
    warning = driver.find_element('css selector', '.warning').text
    assert warning, 'Failed loading must explain the problem'
    if expected_warning is not None:
        assert warning == expected_warning, warning
    assert driver.execute_script('''return [...document.querySelectorAll('.question input')]
      .every(control => control.disabled)''')
    driver.execute_script("document.forms.Q1Form.elements.response.value=arguments[0];checkAnswer(1)", ANSWER)
    assert driver.find_element('id', 'feedback1').text == ''
    assert driver.execute_script("return !['cross','tick','star'].some(c=>document.getElementById('button1').classList.contains(c))")
    driver.save_screenshot(str(output / (name + '.png')))
    return {'case': name, **context, 'warning': warning, 'incorrectGrade': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--output', type=Path, required=True, help='screenshots and JSON report directory')
    parser.add_argument('--fixtures-only', action='store_true', help='validate generation without starting Chrome')
    args = parser.parse_args()
    root, output = args.root.resolve(), args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(root / 'webquiz'))
    from webquiz_util import MetaData
    crypto_warning = MetaData(root / 'latex/webquiz-french.lang')['crypto_unavailable']
    report, driver, failed = [], None, False
    with tempfile.TemporaryDirectory(prefix='webquiz-encryption-browser-') as temporary:
        directory = Path(temporary)
        public = directory / 'public'
        public.mkdir()
        if args.fixtures_only:
            prepare_fixtures(root, directory / 'sources', public, 'http://127.0.0.1:12345')
            print('Encrypted, moved, CDN and tampered fixtures generated successfully')
            return
        with fixture_server(public, root) as pages, fixture_server(public, root) as assets:
            base = f'http://127.0.0.1:{pages.server_port}'
            cdn = f'http://127.0.0.1:{assets.server_port}'
            prepare_fixtures(root, directory / 'sources', public, cdn)
            try:
                driver = make_driver()
                positives = [('secure-localhost', '/quiz.html'),
                             ('moved-directory', '/moved/course/revision/quiz.html'),
                             ('cdn-origin', '/cdn/quiz.html')]
                for name, path in positives:
                    report.append(check_positive(driver, base + path, output, name,
                        cdn_origin=cdn if name == 'cdn-origin' else None))
                    print('Passed', name, flush=True)
                for name in ('tampered', 'wrong-key', 'missing-key'):
                    report.append(check_failure(driver, base + '/' + name + '/quiz.html', output, name))
                    print('Passed', name, flush=True)
                report.append(check_failure(driver, f'http://quiz.test:{pages.server_port}/quiz.html',
                    output, 'insecure-http', expected_warning=crypto_warning, insecure=True))
                print('Passed insecure-http', flush=True)
            except Exception:
                failed = True
                if driver is not None:
                    try:
                        (output / 'browser-console.json').write_text(json.dumps(driver.get_log('browser'), indent=2))
                    except Exception:
                        pass  # Diagnostics must not hide the failed browser assertion.
                raise
            finally:
                try:
                    if driver is not None:
                        try:
                            driver.quit()
                        except Exception:
                            if not failed:
                                raise
                finally:
                    (output / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print('All seven real-browser encryption checks passed')


if __name__ == '__main__':
    main()
