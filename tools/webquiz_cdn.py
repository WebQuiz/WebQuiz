#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["selenium"]
# ///

# ------------------------------------------------------------------------------
#     webquiz_cdn.py | Check published WebQuiz assets
# ------------------------------------------------------------------------------
#     Copyright (C) Andrew Mathas, University of Sydney
#
#     Distributed under the terms of the GNU General Public License (GPL)
#     version 3 or later: https://www.gnu.org/licenses/gpl-3.0.html
#
#     This file is part of the WebQuiz system.
#
#     <andrew.mathas@gmail.com>
# ------------------------------------------------------------------------------

"""Verify published WebQuiz assets and exercise them with the local generator.

Run through setup.py release --check-cdn. Normal conversions and offline tests
never import Selenium or contact a CDN. No tags, releases or uploads are created.
"""
import argparse
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import hashlib
import json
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
        'https://cdn.jsdelivr.net/gh/WebQuiz/WebQuiz@' + quote(docs.metadata(root)['version'], safe=''))
    parts = urlsplit(value)
    if (parts.scheme not in ('http', 'https') or not parts.netloc or
            parts.query or parts.fragment or parts.username or parts.password):
        raise ValueError('CDN base URL must be an HTTP(S) URL without credentials, query or fragment')
    return value.rstrip('/')


def asset_paths(root):
    root = Path(root)
    javascript = [root / 'javascript' / name for name in ('webquiz.js', 'webquiz.min.js', 'webquiz.min.js.map')]
    styles = sorted((root / 'css').glob('webquiz-*.css'))
    if not all(path.is_file() for path in javascript) or not styles:
        raise ValueError('Compiled WebQuiz JavaScript/CSS assets are missing')
    return [*javascript, *styles]


def verify_asset(root, path, url, timeout=30):
    relative = path.relative_to(root).as_posix()
    request = Request(url + '/' + quote(relative, safe='/'), headers={
        'User-Agent': 'WebQuiz-release-check', 'Accept-Encoding': 'identity'})
    try:
        with urlopen(request, timeout=timeout) as response:
            remote = response.read(MAX_ASSET_SIZE + 1)
    except OSError as error:
        if callable(getattr(error, 'close', None)):
            error.close()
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


def verify_assets(root, url, timeout=30):
    """Require the exact JS and every compiled theme, not just HTTP 200."""
    root = Path(root)
    paths = asset_paths(root)
    for path in paths:
        verify_asset(root, path, url, timeout)
    return f'{len(paths)} assets match the checkout byte for byte'


def asset_results(root, url, timeout=30):
    """Check all assets, retaining short summaries and complete diagnostics."""
    root = Path(root)
    def check(path):
        name = 'CDN ' + path.relative_to(root).as_posix()
        try:
            verify_asset(root, path, url, timeout)
        except (OSError, ValueError) as error:
            detail = str(error)
            summary = ('differs from checkout' if 'published content differs' in detail else
                       'could not fetch' if 'unable to fetch' in detail else 'invalid published asset')
            return dict(name=name, passed=False, summary=summary, detail=detail)
        return dict(name=name, passed=True, summary='matches checkout', detail='Published bytes match the checkout')
    paths = asset_paths(root)
    with ThreadPoolExecutor(max_workers=min(4, len(paths))) as pool:
        return list(pool.map(check, paths))


def build_probe(root, directory, url):
    """Use factory settings and temporary outputs; never POST any quiz results."""
    root, directory = Path(root), Path(directory)
    values = docs.default_settings(root)
    values.update({'webquiz-layout': 'webquiz_layout', 'marking-api': '',
                   'feedback': True, 'submit-button': False, 'time-limit': 0,
                   'one-page': False, 'shuffle-questions': False, 'shuffle-parts': False, 'hide-side-menu': False,
                   'language': 'english', 'theme': 'default', 'store': 'session'})
    rcfile = directory / 'probe.webquizrc'
    rcfile.write_text('\n'.join(f'{key} = {value}' for key, value in values.items()) + '\n', encoding='utf-8')
    (directory / 'probe.tex').write_text(PROBE_SOURCE, encoding='utf-8')
    command = [sys.executable, str(root / 'webquiz/webquiz.py'), '-qq', '--latex',
               '--rcfile', str(rcfile), '--webquiz-url', url,
               '--webquiz-layout', 'webquiz_layout', '--make4ht', '', 'probe.tex']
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
                                              (2, '18', 'tick'),
                                              # Calculations are not numeric answers.
                                              (3, '1+1', 'cross'), (3, '2', 'tick')]:
                    driver.execute_script('gotoQuestion(arguments[0]); document.forms["Q"+arguments[0]+"Form"].elements.response.value=arguments[1]; checkAnswer(arguments[0]);', qnum, answer)
                    driver.execute_async_script('const done=arguments[arguments.length-1]; Promise.resolve(window.webQuizWhenIdle?.()).then(()=>done(),e=>done(String(e)));')
                    if not driver.execute_script('return document.getElementById("button"+arguments[0]).classList.contains(arguments[1])', qnum, marker):
                        raise RuntimeError(f'Published runtime failed question {qnum} ({marker})')
                    if qnum == 1 and not driver.execute_script('return document.getElementById("feedback1").textContent.includes("Très bien")'):
                        raise RuntimeError('Published runtime did not decode Unicode feedback')
                driver.execute_script('gotoQuestion(4); const controls=document.forms.Q4Form.querySelectorAll("input[type=checkbox]"); controls[0].checked=true; controls[2].checked=true; checkAnswer(4);')
                if not driver.execute_script('return document.getElementById("button4").classList.contains("star")'):
                    raise RuntimeError('Published runtime failed multiple-choice grading')
                driver.refresh()
                wait.until(ready)
                if not driver.execute_script('return document.forms.Q1Form.elements.response.value === "café" && document.getElementById("Q4option0").checked && document.getElementById("Q4option2").checked && document.getElementById("button4").classList.contains("star")'):
                    raise RuntimeError('Published runtime failed to restore saved progress')
                mathjax_ready = driver.execute_async_script('''
                    const done=arguments[arguments.length-1], maths=window.MathJax;
                    if (typeof maths?.typesetPromise === 'function') {
                        Promise.resolve(maths.startup?.promise).then(()=>maths.typesetPromise())
                            .then(()=>done(true),()=>done(false));
                    } else if (maths?.Hub?.Queue) {
                        maths.Hub.Queue(()=>done(true));
                    } else { done(false); }
                ''')
                if not mathjax_ready:
                    raise RuntimeError('MathJax did not load')
                if not driver.execute_script('return !!document.querySelector(\'mjx-container[jax="CHTML"], .MathJax_CHTML\')'):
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



def local_browser_probe(root):
    """Use an offline localhost fixture and the exact release bundle in Chrome."""
    root = Path(root).resolve()
    sys.path.insert(0, str(root / 'tests'))
    from browser_encryption import build_fixture, fixture_server, make_driver, check_positive
    from browser_interface import build
    with tempfile.TemporaryDirectory(prefix='webquiz-local-browser-') as temporary:
        work = Path(temporary)
        public = work / 'public'
        build_fixture(root, work / 'sources', public)
        lists = '<question><text>How many letters are in old?</text><choice type="multiple" columns="1">'
        for label, correct, markup in (
                ('Two', 'false', '<ol class="enumerate1"><li>O</li><li>L</li><li>D</li></ol>'),
                ('Three', 'true', '<ul class="itemize1"><li>O</li><li>L</li><li>D</li></ul>'),
                ('Four', 'false', '<dl class="description"><dt>1st</dt><dd>O</dd><dt>2nd</dt><dd>L</dd></dl>')):
            lists += ('<item symbol="' + {'Two': '(a)', 'Three': '(b)', 'Four': '(c)'}[label] + '" correct="' + correct + '"><text>' + label + '</text>'
                      '<feedback><text><![CDATA[We have:' + markup + ']]></text></feedback></item>')
        lists += '</choice></question>'
        build(work / 'sources', public, 'lists', lists)
        with fixture_server(public, root) as server:
            driver = make_driver()
            try:
                check_positive(driver, f'http://127.0.0.1:{server.server_port}/quiz.html', work, 'minified')
                runtime = driver.execute_script("return document.querySelector('#webquiz-runtime').src")
                if not urlsplit(runtime).path.endswith('/javascript/webquiz.min.js'):
                    raise RuntimeError('The browser did not load the minified release file')
                driver.get(f'http://127.0.0.1:{server.server_port}/lists.html')
                from browser_encryption import wait_status
                wait_status(driver, 'webquiz_initialised')
                driver.find_element('id', 'Q1option1-label').click()
                driver.find_element('css selector', '#Q1Form input[name=answer]').click()
                layout = driver.execute_script('''const feedback=document.getElementById('feedback1');
                  const ol=feedback.querySelector('ol.enumerate1'),dl=feedback.querySelector('dl.description');
                  return {numbering:getComputedStyle(ol).listStyleType,
                    labels:[...dl.querySelectorAll('dt')].map(dt=>Math.abs(
                      dt.getBoundingClientRect().top-dt.nextElementSibling.getBoundingClientRect().top))};''')
                if layout['numbering'] != 'decimal' or any(delta > 1 for delta in layout['labels']):
                    raise RuntimeError('Nested feedback list layout failed: ' + str(layout))
            finally:
                driver.quit()
    return 'webquiz.min.js loading, Web Crypto, Unicode grading, feedback and nested lists passed'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--url', help='preview asset base URL (default: exact version from webquiz.ini)')
    parser.add_argument('--report', type=Path, help='write structured results and full diagnostic details')
    parser.add_argument('--local', action='store_true', help='test checkout minified assets on localhost without contacting the CDN')
    options = parser.parse_args(argv)
    rows = []
    url = None
    if options.local:
        if options.url:
            parser.error('--local cannot be combined with --url')
        try:
            from tools.webquiz_assets import validate_assets
            validate_assets(options.root)
            detail = local_browser_probe(options.root)
        except Exception as error:
            rows.append(dict(name='Local minified runtime', passed=False, summary='failed', detail=str(error)))
        else:
            rows.append(dict(name='Local minified runtime', passed=True, summary='browser checks passed', detail=detail))
    else:
        try:
            url = base_url(options.root, options.url)
            rows = asset_results(options.root, url)
        except (ImportError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            rows.append(dict(name='CDN assets', passed=False, summary='could not verify', detail=str(error)))
        if all(row['passed'] for row in rows):
            try:
                details = browser_probe(options.root, url)
            except (ImportError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                rows.append(dict(name='CDN browser', passed=False, summary='failed', detail=str(error)))
            else:
                rows.append(dict(name='CDN browser', passed=True, summary='quiz checks passed', detail=details))
        else:
            rows.append(dict(name='CDN browser', passed=False,
                             summary='not run (asset verification failed)', detail='Asset verification must pass before the browser probe runs.'))
    from setup import report
    for row in rows:
        report('success' if row['passed'] else 'failure', row['name'] + ': ' + row['summary'], single_line=True)
    if options.report:
        options.report.write_text(json.dumps({'url':url, 'results':rows}, ensure_ascii=False), encoding='utf-8')
    elif any(not row['passed'] for row in rows):
        log = options.root / 'tests/.check-test-logs/published-web-assets.log'
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text('CDN base URL: ' + str(url) + '\n\n' + '\n\n'.join(
            row['name'] + ': ' + row['detail'] for row in rows) + '\n', encoding='utf-8')
    return int(any(not row['passed'] for row in rows))


if __name__ == '__main__':
    sys.exit(main())
