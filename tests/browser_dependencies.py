# /// script
# requires-python = ">=3.12"
# dependencies = ["selenium"]
# ///
"""Real browser regression for unavailable and stalled numerical grading scripts."""
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from urllib.parse import unquote, urlsplit

from selenium import webdriver
from selenium.webdriver.support.ui import WebDriverWait


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'webquiz'))
from webquiz_config import DEFAULT_MATHJS_URL as MATHJS_URL
ACCELERATE_REQUEST_TIMEOUT = """
const originalSetTimeout = window.setTimeout;
window.setTimeout = (f, ms, ...args) =>
    originalSetTimeout(f, ms === 30000 ? 500 : ms, ...args);
"""


class DependencyRequestHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, asset_root, release, **kwargs):
        self.asset_root = asset_root
        self.release = release
        super().__init__(*args, **kwargs)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == '/math-stall.js':
            self.release.wait(55)
            return
        if path == '/noop.js':
            self.send_response(200)
            self.send_header('Content-Type', 'text/javascript')
            self.end_headers()
            self.wfile.write(b'/* no-op display library */')
            return
        if path.startswith('/math-missing'):
            self.send_error(404)
            return
        return super().do_GET()

    def translate_path(self, path):
        path = unquote(urlsplit(path).path)
        if path.startswith('/_assets/'):
            asset = path.removeprefix('/_assets/')
            return str(self.asset_root / asset)
        return super().translate_path(path)

    def log_message(self, *args):
        pass


def make_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--output', type=Path, help='retain screenshots and a JSON report here')
    return parser


def build_fixtures(directory, root):
    settings = directory / 'settings'
    settings.write_text(
        'webquiz-url = /_assets\nmathjax = /noop.js\nlanguage = french\n'
        'webquiz-layout = webquiz_layout\n')
    env = {
        **os.environ,
        'TEXINPUTS': str(root / 'latex') + ':',
        'PYTHONDONTWRITEBYTECODE': '1',
    }
    for comparison, answer in [('number', '2'), ('complex', '2+3i'),
                               ('significant', '0.30'), ('integer', '2')]:
        source = directory / (comparison + '.xml')
        source.write_text(
            f'<webquiz language="french"><title>Dependency check</title>'
            f'<question><text>Write {answer}.</text>'
            f'<answer comparison="{comparison}" prompt="true"><text>{answer}</text></answer>'
            '</question></webquiz>')
        result = subprocess.run(
            [sys.executable, str(root / 'webquiz/webquiz.py'), '-qq',
             '--rcfile', str(settings), str(source)],
            cwd=directory, env=env, text=True, capture_output=True)
        assert result.returncode == 0, result.stdout + result.stderr
        page = source.with_suffix('.html')
        html = page.read_text().replace(MATHJS_URL, '/math-missing.js')
        page.write_text(html)
        if comparison == 'number':
            (directory / 'stalled.html').write_text(
                html.replace('/math-missing.js', '/math-stall.js'))


def make_driver():
    options = webdriver.ChromeOptions()
    options.page_load_strategy = 'eager'
    for argument in ['--headless', '--disable-gpu', '--force-color-profile=srgb',
                     '--ignore-certificate-errors', '--no-first-run']:
        options.add_argument(argument)
    driver = webdriver.Chrome(options=options)
    driver.set_page_load_timeout(6)
    # Preserve the production 30s bound, but accelerate only that timer for this
    # regression. The stalled script itself never responds.
    driver.execute_cdp_cmd('Page.addScriptToEvaluateOnNewDocument', {
        'source': ACCELERATE_REQUEST_TIMEOUT,
    })
    return driver


def wait_for_status(driver, status):
    WebDriverWait(driver, 5).until(lambda browser: browser.execute_script(
        'return document.documentElement.dataset.webquizStatus === arguments[0]', status))


def check_unavailable_grading(driver, base, page, output):
    driver.get(base + '/' + page + '.html')
    wait_for_status(driver, 'webquiz_failed')
    warning = driver.execute_script("return document.querySelector('.warning').textContent")
    assert 'numériques' in warning, warning
    assert driver.execute_script("""
        const r = document.querySelector('.warning').getBoundingClientRect();
        return r.top >= 0 && r.bottom <= innerHeight;
    """), 'Failure warning is outside the viewport'
    driver.execute_script("document.forms.Q1Form.elements.response.value='2';checkAnswer(1)")
    assert not driver.execute_script(
        "return document.getElementById('button1').classList.contains('cross')")
    assert driver.execute_script("return document.getElementById('feedback1').textContent") == ''
    assert driver.execute_script('return typeof math') == 'undefined'
    driver.save_screenshot(str(output / (page + '.png')))
    return {
        'case': page,
        'status': 'webquiz_failed',
        'warning': warning,
        'incorrectGrade': False,
    }


def check_integer_without_mathjs(driver, base):
    driver.get(base + '/integer.html')
    wait_for_status(driver, 'webquiz_initialised')
    driver.execute_script("document.forms.Q1Form.elements.response.value='2';checkAnswer(1)")
    assert driver.execute_script(
        "return document.getElementById('button1').classList.contains('star')")
    assert driver.execute_script('return typeof math') == 'undefined'
    return {
        'case': 'integer_without_mathjs',
        'status': 'webquiz_initialised',
        'correctGrade': True,
    }


def main(argv=None):
    args = make_parser().parse_args(argv)
    root = args.root.resolve()
    release = threading.Event()
    with tempfile.TemporaryDirectory(prefix='webquiz-dependency-browser-') as temporary:
        directory = Path(temporary)
        output = args.output.resolve() if args.output else directory / 'report'
        output.mkdir(parents=True, exist_ok=True)
        build_fixtures(directory, root)
        server = ThreadingHTTPServer(('127.0.0.1', 0), partial(
            DependencyRequestHandler, directory=str(directory), asset_root=root, release=release))
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        driver = make_driver()
        report = []
        try:
            base = 'http://127.0.0.1:' + str(server.server_port)
            for page in ['number', 'complex', 'significant', 'stalled']:
                report.append(check_unavailable_grading(driver, base, page, output))
                print('Passed ' + page, flush=True)
            report.append(check_integer_without_mathjs(driver, base))
            print('Passed integer without mathjs', flush=True)
        finally:
            driver.quit()
            release.set()
            server.shutdown()
            server.server_close()
            (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print('All five real browser dependency checks passed')


if __name__ == '__main__':
    main()
