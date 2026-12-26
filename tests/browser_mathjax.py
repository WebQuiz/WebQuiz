# /// script
# requires-python = ">=3.12"
# dependencies = ["selenium"]
# ///
"""Render real MathJax 4 MathML and dynamic fragments with external requests blocked.

Copyright (C) Andrew Mathas, University of Sydney.
Distributed under the GNU General Public License, version 3 or later.
https://www.gnu.org/licenses/ This file is part of the WebQuiz system.

Run with uv run --script tests/browser_mathjax.py --cache /path/to/asset-cache.
The optional cache contains verified upstream npm archives, not extracted code.
"""
import argparse
from contextlib import chdir
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
from unittest.mock import patch
import zipfile

from selenium import webdriver
from selenium.webdriver.support.ui import WebDriverWait

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
import webquiz_author as author
import webquiz_layout as layout
import webquiz_makequiz as make
import webquiz_offline as offline
import webquiz_util as util

MATH = '<math xmlns="http://www.w3.org/1998/Math/MathML"><mfrac><mi>x</mi><mn>2</mn></mfrac></math>'
DYNAMIC = '<math xmlns="http://www.w3.org/1998/Math/MathML"><mi>Я</mi><mo>+</mo><mi>⠿</mi></math>'


def factory_settings():
    # Keep this cross-platform browser fixture independent of recorder tests,
    # which intentionally import the Unix-only CGI receiver and fcntl.
    specification = importlib.util.spec_from_file_location('webquiz_mathjax_cli', ROOT / 'webquiz/webquiz.py')
    cli = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(cli)
    return cli.WebQuizSettings(load_personal=False)


def wait_math(driver, selector):
    WebDriverWait(driver, 20).until(lambda browser: browser.execute_script(
        'return !!document.querySelector(arguments[0]+" mjx-container[jax=CHTML]")', selector))
    error = driver.execute_async_script('''const done=arguments[0];
      MathJax.startup.promise.then(() => MathJax.typesetPromise()).then(() => document.fonts.ready)
        .then(() => done(null)).catch(error => done(String(error)));''')
    assert error is None, error
    assert not driver.find_elements('css selector', 'mjx-merror'), 'MathML processing error'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache', '--asset-cache', dest='cache', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='webquiz-mathjax-') as temporary:
        directory = Path(temporary)
        with chdir(directory):
            Path('modern.xml').write_text('<webquiz><title>Modern mathematics</title>'
                '<discussion><heading><![CDATA[' + MATH + ']]></heading><text>Discussion</text></discussion>'
                '<question><text><![CDATA[' + MATH + ']]></text>'
                '<answer comparison="integer" prompt="true"><text>2</text></answer>'
                '<when type="right"><text><![CDATA[' + DYNAMIC + ']]></text></when>'
                '<solutions><text><![CDATA[' + DYNAMIC + ']]></text></solutions>'
                '</question></webquiz>')
            options = SimpleNamespace(write_web_page=layout.write_web_page,
                talk=lambda message: None, debugging=False)
            build = make.MakeWebQuiz('modern', 'modern.xml', options, factory_settings(),
                                     util.MetaData(ROOT / 'latex/webquiz.ini'))
            cache = args.cache.resolve() if args.cache else offline.cache_directory()
            with patch.object(offline, 'cache_directory', return_value=cache):
                files = author.public_files(build, local_assets=True)
            bundle = author.write_bundle(build, files)
            with zipfile.ZipFile(bundle) as archive:
                files = {name: archive.read(name) for name in archive.namelist()}
            page = files['modern.html'].decode()
            assert 'fontPath: "__webquiz_assets__/mathjax-newcm-font"' in page
            assert '/mml-chtml.js' in page and 'config=MML_CHTML' not in page
            files['quizindex.js'] = b''
        chrome = webdriver.ChromeOptions()
        for flag in ('--headless', '--disable-gpu', '--no-first-run', '--no-proxy-server',
                     '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost'):
            chrome.add_argument(flag)
        chrome.set_capability('goog:loggingPrefs', {'browser': 'ALL', 'performance': 'ALL'})
        driver = webdriver.Chrome(options=chrome)
        driver.set_script_timeout(30)
        driver.execute_cdp_cmd('Network.enable', {})
        driver.execute_cdp_cmd('Network.setBlockedURLs', {'urls': ['https://*']})
        with author.PreviewServer(files, 'modern.html') as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                driver.get(server.url)
                WebDriverWait(driver, 25).until(lambda browser: browser.execute_script(
                    'return document.documentElement.dataset.webquizStatus') == 'webquiz_initialised')
                assert driver.execute_script('return MathJax.version') == offline.PACKAGES['mathjax'][0]
                wait_math(driver, '#question-number')
                driver.execute_script('gotoQuestion(1);document.forms.Q1Form.elements.response.value="2";checkAnswer(1);')
                wait_math(driver, '#feedback1')
                driver.execute_script('document.getElementById("solution1").open=true;')
                wait_math(driver, '#solution1')
                item_count = driver.execute_script('return [...MathJax.startup.document.math].length')
                for _ in range(3):
                    driver.execute_script('gotoQuestion(-1);')
                    wait_math(driver, '#question-number')
                    driver.execute_script('gotoQuestion(1);checkAnswer(1);')
                    wait_math(driver, '#feedback1')
                assert driver.execute_script('return [...MathJax.startup.document.math].length') == item_count
                driver.execute_script('for(let i=0;i<5;i++){gotoQuestion(-1);gotoQuestion(1);checkAnswer(1);}')
                wait_math(driver, '#feedback1')
                assert driver.execute_script('return [...MathJax.startup.document.math].length') == item_count
                resources = driver.execute_script('return performance.getEntriesByType("resource").map(r=>r.name)')
                external = [url for url in resources if url.startswith(('http:', 'https:'))
                            and not url.startswith('http://127.0.0.1:')]
                assert not external, external
                assert any('/chtml/dynamic/' in url for url in resources), 'No dynamic font data was exercised'
                assert any(url.endswith('.woff2') for url in resources), 'No local font was loaded'
                failures = [entry['message'] for entry in driver.get_log('browser')
                            if entry['level'] == 'SEVERE']
                assert not failures, failures
                result = {'mathjax': driver.execute_script('return MathJax.version'),
                    'bundle_files': len(files), 'resource_requests': len(resources),
                    'external_requests': external, 'mathml_feedback_solution': 'passed',
                    'dynamic_font_data': 'passed'}
                if args.output:
                    args.output.mkdir(parents=True, exist_ok=True)
                    driver.save_screenshot(str(args.output / 'mathjax-offline.png'))
                    (args.output / 'report.json').write_text(json.dumps(result, indent=2))
                print(json.dumps(result, indent=2))
            finally:
                driver.quit()
                server.shutdown()
                worker.join(timeout=3)


if __name__ == '__main__':
    main()
