# /// script
# requires-python = ">=3.12"
# dependencies = ["selenium"]
# ///
"""Exercise a real browser, private keys and the recorder, including a lost ACK."""
import argparse
import csv
from functools import partial
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
from urllib.parse import urlsplit

from selenium import webdriver
from selenium.webdriver.support.ui import WebDriverWait

from browser_dependencies import DependencyRequestHandler


class AssessmentHandler(DependencyRequestHandler):
    def do_GET(self):
        # Serve only fixture pages/assets; the source and keys are private.
        if urlsplit(self.path).path.endswith(('.xml', '.tex', '.json', '.csv')):
            self.send_error(404)
            return
        super().do_GET()

    def do_POST(self):
        assert self.headers.get_content_type() == 'application/json'
        data = self.rfile.read(int(self.headers['Content-Length']))
        payload = json.loads(data.decode('utf-8'))
        self.server.payloads.append(payload)
        result = subprocess.run(self.server.recorder, input=data, capture_output=True, timeout=10,
            env={**os.environ, 'REQUEST_METHOD': 'POST', 'QUERY_STRING': '',
                 'CONTENT_TYPE': self.headers['Content-Type'], 'CONTENT_LENGTH': str(len(data)),
                 'PYTHONDONTWRITEBYTECODE': '1'})
        assert result.returncode == 0, result.stderr
        headers, body = result.stdout.split(b'\n\n', 1)
        assert b'Status:' not in headers, result.stdout
        assert json.loads(body)['status'] == 'success', result.stdout
        if self.server.drop_ack:
            self.server.drop_ack = False
            self.connection.shutdown(socket.SHUT_RDWR)
            self.connection.close()
            return
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def build_fixture(root, public, keys, language):
    source = public / (language + '.xml')
    source.write_text('''<webquiz marking_mode="grade" shuffle_questions="true"
      shuffle_parts="true" language="''' + language + '''" marking_api="/mark">
      <title>External assessment</title>
      <question><text>Enter three tenths.</text>
      <answer comparison="significant" prompt="true"><text>0.30</text></answer>
      <when type="right"><text>PRIVATE FEEDBACK</text></when></question>
      <question><text>Choose the third source choice.</text><choice type="single" columns="1">
      <item correct="false" symbol="a"><text>First</text></item>
      <item correct="false" symbol="b"><text>Second</text></item>
      <item correct="true" symbol="c"><text>Third</text></item></choice></question>
      <question><text>Select the first and third source choices.</text><choice type="multiple" columns="1">
      <item correct="true" symbol="a"><text>First</text></item>
      <item correct="false" symbol="b"><text>Second</text></item>
      <item correct="true" symbol="c"><text>Third</text></item></choice></question></webquiz>''')
    settings = public / 'settings'
    settings.write_text('webquiz-url = /_assets\nmathjax = /noop.js\n'
                        'webquiz-layout = webquiz_layout\napi-directory = ' + str(keys) + '\n')
    result = subprocess.run([sys.executable, str(root / 'webquiz/webquiz.py'), '-qq',
                             '--rcfile', str(settings), str(source)], cwd=public,
        env={**os.environ, 'TEXINPUTS': str(root / 'latex') + ':', 'PYTHONDONTWRITEBYTECODE': '1'},
        capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'PRIVATE FEEDBACK' not in source.with_suffix('.html').read_text()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    report = []
    with tempfile.TemporaryDirectory(prefix='webquiz-external-browser-') as temporary:
        directory = Path(temporary)
        public = directory / 'public'
        public.mkdir()
        keys = directory / 'private-keys'
        results = directory / 'results'
        for language in ('english', 'french', 'arabic'):
            build_fixture(root, public, keys, language)
        release = threading.Event()
        server = ThreadingHTTPServer(('127.0.0.1', 0), partial(AssessmentHandler,
            directory=str(public), asset_root=root, release=release))
        server.daemon_threads = True
        server.payloads = []
        server.recorder = [sys.executable, '-B', str(root / 'webquiz/webquiz_record.py'),
                           '--api-directory', str(keys), '--results-directory', str(results)]
        server.results = results
        server.keys = keys
        server.drop_ack = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        options = webdriver.ChromeOptions()
        options.page_load_strategy = 'eager'
        for flag in ('--headless', '--disable-gpu', '--ignore-certificate-errors', '--force-color-profile=srgb'):
            options.add_argument(flag)
        driver = webdriver.Chrome(options=options)
        driver.set_page_load_timeout(10)
        driver.execute_cdp_cmd('Page.addScriptToEvaluateOnNewDocument', {'source':
            'window.testAlerts=[];window.alert=m=>testAlerts.push(m);Math.random=()=>0;'})
        try:
            base = 'http://127.0.0.1:' + str(server.server_port)
            for language, width in (('english', 1100), ('french', 375), ('arabic', 375)):
                driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride', {
                    'width': width, 'height': 1000, 'deviceScaleFactor': 1, 'mobile': False})
                driver.get(base + '/' + language + '.html')
                wait = WebDriverWait(driver, 8)
                wait.until(lambda d: d.execute_script(
                    "return document.documentElement.dataset.webquizStatus==='webquiz_initialised'"))
                notice = driver.execute_script("return document.querySelector('.assessment-notice').innerText")
                assert notice and len(notice) > 100
                assert driver.execute_script("return !!document.querySelector('#starting-page a[href=\"about:blank\"]')")
                assert driver.execute_script('return document.documentElement.scrollWidth<=innerWidth+1')
                assert driver.execute_script('return typeof math') == 'undefined'
                assert driver.execute_script("return document.querySelectorAll('[name=answer]').length") == 0
                driver.save_screenshot(str(output / (language + '-start.png')))
                driver.execute_script("""
                    document.forms[0].elements[0].value='Élève, A';startQuiz('name');
                    const text=document.forms.Q1Form.elements.response;text.value='0.1+0.2';
                    text.dispatchEvent(new Event('input',{bubbles:true}));
                    for (const id of ['Q2option2','Q3option0','Q3option2']) {
                        const control=document.getElementById(id);control.checked=true;
                        control.dispatchEvent(new Event('change',{bubbles:true}));
                    }
                """)
                driver.execute_script('submitQuiz()')
                if language == 'english':
                    wait.until(lambda d: d.execute_script("return !!document.getElementById('quiz-submission-error') && !document.getElementById('quiz-submission-error').hidden"))
                    driver.find_element('css selector','#quiz-submission-error button').click()
                    wait.until(lambda d: d.execute_script("return getComputedStyle(document.getElementById('submit-button')).display==='none'"))
                    assert server.payloads[0] == server.payloads[1]
                else:
                    wait.until(lambda d: d.execute_script("return getComputedStyle(document.getElementById('submit-button')).display==='none'"))
                with (results / (language + '.csv')).open(newline='', encoding='utf-8') as source:
                    rows = list(csv.reader(source))
                assert len(rows) == 2 and rows[1][-1] == '3', rows
                assert server.payloads[-1]['answers'] == ['0.1+0.2', 2, [2, 0]]
                assert not any(field in server.payloads[-1] for field in ('columns','values','results'))
                assert driver.execute_script("return document.querySelectorAll('.button.cross,.button.tick,.button.star').length") == 0
                driver.save_screenshot(str(output / (language + '-complete.png')))
                report.append({'language': language, 'width': width, 'notice': notice,
                               'serverScore': 3, 'csvRows': 1, 'browserGrades': False})
                print('Passed ' + language + ' external assessment', flush=True)
        finally:
            driver.quit()
            release.set()
            server.shutdown()
            server.server_close()
            (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print('All three real browser assessment checks passed, including a lost acknowledgement')


if __name__ == '__main__':
    main()
