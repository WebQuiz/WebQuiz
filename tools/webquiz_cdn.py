#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["selenium"]
# ///
"""Verify published WebQuiz assets and exercise them with the local generator.

Run through setup.py release --check-cdn. Normal conversions and offline tests
never import Selenium or contact a CDN. No tags, releases or uploads are created.
"""
import argparse
from contextlib import contextmanager
from functools import partial
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import webquiz_build as docs

MAX_ASSET_SIZE = 8 * 1024 * 1024
PROBE_SOURCE = r'''\documentclass{webquiz}
\title{WebQuiz CDN check}
\begin{document}
\begin{question}Write caf\'e.\answer{caf\'e}
\whenRight Tr\`es bien.\whenWrong Try again.
\end{question}
\begin{question}Write eighteen.\answer[integer]{18}\end{question}
\begin{question}Compute $1+1$.\answer[number]{2}\end{question}
\begin{question}Select the even numbers.
\begin{choice}[multiple]
\correct 2\feedback Even.
\incorrect 3\feedback Odd.
\correct 4\feedback Even.
\end{choice}
\end{question}
\end{document}
'''


def base_url(root=ROOT, override=None):
    value = override if override is not None else (
        'https://cdn.jsdelivr.net/gh/webquiz/release@' + quote(docs.metadata(root)['version'], safe=''))
    parts = urlsplit(value)
    if (parts.scheme not in ('http', 'https') or not parts.netloc or
            parts.query or parts.fragment or parts.username or parts.password):
        raise ValueError('CDN base URL must be an HTTP(S) URL without credentials, query or fragment')
    return value.rstrip('/')


def asset_paths(root):
    root = Path(root)
    javascript = root / 'javascript/webquiz.js'
    styles = sorted((root / 'css').glob('webquiz-*.css'))
    if not javascript.is_file() or not styles:
        raise ValueError('Compiled WebQuiz JavaScript/CSS assets are missing')
    return [javascript, *styles]


def verify_assets(root, url, timeout=30):
    """Require the exact JS and every compiled theme, not just HTTP 200."""
    root = Path(root)
    paths = asset_paths(root)
    for path in paths:
        relative = path.relative_to(root).as_posix()
        request = Request(url + '/' + quote(relative, safe='/'), headers={
            'User-Agent': 'WebQuiz-release-check', 'Accept-Encoding': 'identity'})
        try:
            with urlopen(request, timeout=timeout) as response:
                remote = response.read(MAX_ASSET_SIZE + 1)
        except OSError as error:
            raise ValueError(f'{relative}: unable to fetch published asset ({error})') from error
        if len(remote) > MAX_ASSET_SIZE:
            raise ValueError(f'{relative}: published asset exceeds the size limit')
        expected = path.read_bytes()
        if remote != expected:
            local_hash = hashlib.sha256(expected).hexdigest()[:16]
            remote_hash = hashlib.sha256(remote).hexdigest()[:16]
            raise ValueError(f'{relative}: published content differs from the checkout '
                             f'(SHA256 local {local_hash}, remote {remote_hash}); '
                             'push matching assets under a fresh tag or commit')
    return f'{len(paths)} assets match the checkout byte for byte'


def build_probe(root, directory, url):
    """Use factory settings and temporary outputs; never POST any quiz results."""
    root, directory = Path(root), Path(directory)
    values = docs.default_settings(root)
    values.update({'webquiz-layout': 'webquiz_layout', 'marking-api': '',
                   'feedback': True, 'submit-button': False, 'time-limit': 0,
                   'one-page': False, 'random-order': False, 'hide-side-menu': False,
                   'language': 'english', 'theme': 'default', 'store': 'session'})
    rcfile = directory / 'probe.webquizrc'
    rcfile.write_text('\n'.join(f'{key} = {value}' for key, value in values.items()) + '\n', encoding='utf-8')
    (directory / 'probe.tex').write_text(PROBE_SOURCE, encoding='utf-8')
    command = [sys.executable, str(root / 'webquiz/webquiz.py'), '-qq', '--latex',
               '--rcfile', str(rcfile), '--webquiz-url', url,
               '--webquiz_layout', 'webquiz_layout', '--make4ht', '', 'probe.tex']
    try:
        result = subprocess.run(command, cwd=directory, env=docs.build_environment(root),
                                capture_output=True, text=True, errors='replace', timeout=90)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError('CDN probe quiz compilation timed out') from error
    if result.returncode:
        raise RuntimeError('CDN probe quiz compilation failed:\n' + (result.stdout + result.stderr)[-4000:])
    if not (directory / 'probe.html').is_file():
        raise RuntimeError('CDN probe compiler did not generate HTML')
    # The optional index should not generate an unrelated 404 during the check.
    (directory / 'quizindex.js').write_text('WQ.quizIndex = [];\n', encoding='utf-8')


@contextmanager
def serve(directory):
    class QuietHandler(SimpleHTTPRequestHandler):
        def log_message(self, format, *args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(QuietHandler, directory=str(directory)))
    thread = Thread(target=server.serve_forever, kwargs={'poll_interval': .1}, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}'
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def browser_probe(root, url, timeout=45):
    # Keep Selenium optional for all normal WebQuiz commands and unit tests.
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.support.ui import WebDriverWait

    with tempfile.TemporaryDirectory(prefix='webquiz-cdn-probe-') as temporary:
        directory = Path(temporary)
        build_probe(root, directory, url)
        options = Options()
        options.add_argument('--headless')
        options.add_argument('--disable-gpu')
        options.set_capability('goog:loggingPrefs', {'browser': 'ALL'})
        driver = None
        try:
            driver = webdriver.Chrome(options=options)
            driver.set_page_load_timeout(timeout)
            driver.set_script_timeout(timeout)
            with serve(directory) as address:
                driver.get(address + '/probe.html')
                wait = WebDriverWait(driver, timeout)
                def ready(browser):
                    status = browser.execute_script('return document.documentElement.dataset.webquizStatus')
                    if status == 'webquiz_failed':
                        raise RuntimeError('Published runtime could not initialise the generated quiz')
                    return status == 'webquiz_initialised'
                wait.until(ready)
                if not driver.execute_script('return [...document.querySelectorAll("link[rel=stylesheet]")].every(link => !!link.sheet)'):
                    raise RuntimeError('A quiz stylesheet failed to load')
                for qnum, answer, marker in [(1, 'café', 'star'), (2, '18abc', 'cross'),
                                              (2, '18', 'tick'), (3, '1+1', 'star')]:
                    driver.execute_script('gotoQuestion(arguments[0]); document.forms["Q"+arguments[0]+"Form"].elements[0].value=arguments[1]; checkAnswer(arguments[0]);', qnum, answer)
                    if not driver.execute_script('return document.getElementById("button"+arguments[0]).classList.contains(arguments[1])', qnum, marker):
                        raise RuntimeError(f'Published runtime failed question {qnum} ({marker})')
                    if qnum == 1 and not driver.execute_script('return document.getElementById("feedback1").textContent.includes("Très bien")'):
                        raise RuntimeError('Published runtime did not decode Unicode feedback')
                driver.execute_script('gotoQuestion(4); const controls=document.forms.Q4Form.elements; controls[0].checked=true; controls[2].checked=true; checkAnswer(4);')
                if not driver.execute_script('return document.getElementById("button4").classList.contains("star")'):
                    raise RuntimeError('Published runtime failed multiple-choice grading')
                driver.refresh()
                wait.until(ready)
                if not driver.execute_script('return document.forms.Q1Form.elements[0].value === "café" && document.forms.Q4Form.elements[0].checked && document.forms.Q4Form.elements[2].checked && document.getElementById("button4").classList.contains("star")'):
                    raise RuntimeError('Published runtime failed to restore saved progress')
                mathjax_ready = driver.execute_async_script('const done=arguments[arguments.length-1]; if(!window.MathJax || !MathJax.Hub) {done(false);} else {MathJax.Hub.Queue(function(){done(true);});}')
                if not mathjax_ready:
                    raise RuntimeError('MathJax did not load')
                if not driver.execute_script('return !!document.querySelector(".MathJax_CHTML")'):
                    raise RuntimeError('The probe mathematics did not render')
                errors = [entry['message'] for entry in driver.get_log('browser')
                          if entry['level'] == 'SEVERE' and entry.get('source') == 'javascript']
                if errors:
                    raise RuntimeError('Browser JavaScript errors:\n' + '\n'.join(errors))
        except Exception as error:
            raise RuntimeError(f'CDN browser check failed: {error}') from error
        finally:
            if driver is not None:
                try:
                    driver.quit()
                except Exception:
                    pass
    return 'loading, Unicode feedback, grading, saved progress, CSS and mathematics passed'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--url', help='preview asset base URL (default: exact version from webquiz.ini)')
    options = parser.parse_args(argv)
    try:
        url = base_url(options.root, options.url)
        print('Checking assets at ' + url, flush=True)
        print('✓ ' + verify_assets(options.root, url), flush=True)
        print('✓ Browser: ' + browser_probe(options.root, url), flush=True)
    except (ImportError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print('✗ ' + str(error), file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
