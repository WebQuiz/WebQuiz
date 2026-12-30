#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["selenium"]
# ///
"""Native browser smoke checks and axe accessibility scans of generated quizzes.

Copyright (C) Andrew Mathas. GPL-3.0-or-later. <andrew.mathas@gmail.com>
"""
import argparse
from contextlib import chdir, nullcontext
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
from unittest.mock import patch

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import Select, WebDriverWait

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
import webquiz_author as author
import webquiz_layout as layout
import webquiz_makequiz as make
import webquiz_offline as offline
from webquiz_config import THEMES
from webquiz_util import MetaData
import axe_asset

spec = importlib.util.spec_from_file_location('platform_browser_settings', ROOT / 'webquiz/webquiz.py')
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)

QUESTIONS = '''<question><text>Write four.</text><answer comparison="integer" prompt="true"><text>4</text></answer>
<when type="right"><text>Correct: four.</text></when><when type="wrong"><text>Try four.</text></when></question>
<question><text>Give a calculation equal to two.</text><answer comparison="expression" prompt="true"><text>2</text></answer>
<when type="right"><text>Correct: two.</text></when><when type="wrong"><text>Try another calculation.</text></when></question>
<question><text>Choose the true statement.</text><choice type="single" columns="1">
<item correct="true" symbol="A"><text>Four is even.</text></item><item correct="false" symbol="B"><text>Four is odd.</text></item>
</choice></question>'''

def build_site(directory, cache=None):
    files = {}
    cases = [(theme, 'english', theme) for theme in THEMES]
    cases += [('french', 'french', 'default'), ('arabic', 'arabic', 'default')]
    options = SimpleNamespace(write_web_page=layout.write_web_page, talk=lambda message: None, debugging=False)
    with chdir(directory), (patch.object(offline, 'cache_directory', return_value=Path(cache)) if cache else nullcontext()):
        for name, language, theme in cases:
            Path(name + '.xml').write_text('<webquiz language="' + language + '" theme="' + theme +
                '" submit_button="true" feedback="true" time_limit="0"><title>Browser and accessibility check</title>' +
                QUESTIONS + '</webquiz>', encoding='utf-8')
            build = make.MakeWebQuiz(name, name + '.xml', options, cli.WebQuizSettings(load_personal=False),
                                     MetaData(ROOT / 'latex/webquiz.ini'))
            files.update(author.public_files(build, local_assets=True))
    return files, cases

def make_driver(browser):
    if browser in ('chrome', 'edge'):
        options = webdriver.ChromeOptions() if browser == 'chrome' else webdriver.EdgeOptions()
        for flag in ('--headless', '--disable-gpu', '--no-first-run', '--no-proxy-server'):
            options.add_argument(flag)
        factory = webdriver.Chrome if browser == 'chrome' else webdriver.Edge
    elif browser == 'firefox':
        options = webdriver.FirefoxOptions()
        options.add_argument('-headless')
        factory = webdriver.Firefox
    elif browser == 'safari':
        options = webdriver.SafariOptions()
        factory = webdriver.Safari
    else:
        raise ValueError('Unknown browser: ' + browser)
    options.page_load_strategy = 'eager'
    driver = factory(options=options)
    driver.set_page_load_timeout(30)
    driver.set_script_timeout(45)
    return driver

def scan(driver, source, label, reports):
    driver.execute_script(source)
    result = driver.execute_async_script('''
        const done=arguments[arguments.length-1];
        axe.run(document, {runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}})
          .then(result=>done({violations:result.violations,incomplete:result.incomplete,
                             passes:result.passes.length,version:result.testEngine.version}))
          .catch(error=>done({error:String(error)}));
    ''')
    reports.append({'state': label, **result})
    assert 'error' not in result, result
    assert not result['violations'], [(v['id'], [n['target'] for n in v['nodes']]) for v in result['violations']]

def open_side_menu(driver):
    if not driver.find_element(By.ID, 'side-menu').is_displayed():
        driver.find_element(By.ID, 'side-label-closed').click()

def start_quiz(driver, wait):
    field = driver.find_element(By.CSS_SELECTOR, '#starting-page input[type=text]')
    field.send_keys('Browser test student')
    driver.find_element(By.CSS_SELECTOR, '#starting-page input[type=submit]').send_keys(Keys.ENTER)
    # These fixtures have questions and no discussion, so the first target is Q1.
    wait.until(lambda d: d.execute_script("return document.activeElement.id === arguments[0]", 'question1'))


def complete_quiz(driver, wait):
    result = driver.execute_async_script("""
        const done = arguments[arguments.length - 1];
        Promise.resolve(window.submitQuiz()).then(
          completed => done({completed: !!completed}),
          error => done({error: String(error)}));
    """)
    assert result.get('completed'), result
    result_node = wait.until(lambda d: d.find_element(By.ID, 'quiz-result'))
    assert result_node.is_displayed() and result_node.get_attribute('role') == 'status'
    assert result_node.text.strip(), 'Completion status must announce the result'


def answer_choice(driver, wait):
    # Keep both actions native, and observe selection before asking the runtime
    # to grade it, so an unobserved native selection is distinguished from a
    # grading failure rather than becoming an opaque marker timeout.
    driver.find_element(By.ID, 'Q3option0').click()
    wait.until(lambda d: d.find_element(By.ID, 'Q3option0').is_selected(),
               'The native radio click did not select the correct Q3 option')
    driver.find_element(By.CSS_SELECTOR, '#Q3Form input[name=answer]').click()
    wait.until(lambda d: d.execute_script("return document.getElementById('button3').classList.contains('star')"),
               'The selected Q3 answer was not marked correct')


def failure_diagnostics(driver, output, progress, error):
    """Save best-effort evidence before the browser session is disposed."""
    details = {**progress, 'errorType': type(error).__name__, 'error': str(error)}
    name = progress.get('fixture', 'browser') + '-failure'
    screenshot = output / (name + '.png')
    try:
        if driver.save_screenshot(str(screenshot)):
            details['screenshot'] = str(screenshot)
        else:
            details['screenshotError'] = 'WebDriver did not save the screenshot'
    except Exception as capture_error:
        details['screenshotError'] = str(capture_error)
    try:
        details['state'] = driver.execute_script("""
            const control = node => ({id:node.id, type:node.type, checked:node.checked,
                disabled:node.disabled, displayed:!!node.getClientRects().length,
                label:node.getAttribute('aria-labelledby')});
            const state = {url:location.href, readyState:document.readyState,
                status:document.documentElement.dataset.webquizStatus,
                activeElement:document.activeElement?.id,
                question3: {display:document.getElementById('question3')?.style.display,
                    marker:document.getElementById('button3')?.className,
                    controls:Array.from(document.querySelectorAll('#Q3Form input')).map(control)},
                notices:Array.from(document.querySelectorAll('[role=alert]'))
                    .filter(node=>node.getClientRects().length).map(node=>node.textContent)};
            try {
                if (typeof readStudentAnswer==='function') state.question3.answer=readStudentAnswer(3);
                if (typeof gradeQuestion==='function') state.question3.grade=gradeQuestion(3);
            } catch (error) { state.question3.error=String(error); }
            return state;
        """)
    except Exception as capture_error:
        details['stateError'] = str(capture_error)
    try:
        details['browserLog'] = driver.get_log('browser')
    except Exception as capture_error:
        details['browserLogError'] = str(capture_error)
    try:
        (output / (name + '.json')).write_text(json.dumps(details, indent=2), encoding='utf-8')
    except Exception as capture_error:
        details['diagnosticWriteError'] = str(capture_error)
    return details


def exercise(driver, base, name, axe, reports, output, progress=None):
    progress = {} if progress is None else progress
    progress.update(fixture=name, phase="load")
    wait = WebDriverWait(driver, 30)
    driver.get(base + '/' + name + '.html')
    wait.until(lambda d: d.execute_script("return document.documentElement.dataset.webquizStatus==='webquiz_initialised'"))
    if axe:
        progress["phase"] = "start accessibility scan"
        scan(driver, axe, name + '-start', reports)
    progress["phase"] = "keyboard start"
    start_quiz(driver, wait)
    for number, answer in ((1, '4'), (2, 'sqrt(4)')):
        progress['phase'] = 'answer Q' + str(number)
        driver.execute_script('gotoQuestion(arguments[0])', number)
        field = driver.find_element(By.CSS_SELECTOR, '#Q' + str(number) + 'Form input[type=text]')
        field.send_keys(answer)
        field.send_keys(Keys.ENTER)
        wait.until(lambda d: d.execute_script("return document.getElementById('button'+arguments[0]).classList.contains('star')", number))
    progress['phase'] = 'select and check Q3'
    driver.execute_script('gotoQuestion(3)')
    answer_choice(driver, wait)
    if axe:
        progress['phase'] = 'answered accessibility scan'
        scan(driver, axe, name + '-answered', reports)
    progress['phase'] = 'reader settings'
    open_side_menu(driver)
    driver.find_element(By.ID, 'quiz-settings-toggle').click()
    wait.until(lambda d: not d.find_element(By.ID, 'quiz-settings-panel').get_property('hidden'))
    if axe:
        scan(driver, axe, name + '-settings', reports)
    driver.find_element(By.ID, 'quiz-settings-toggle').send_keys(Keys.ESCAPE)
    wait.until(lambda d: d.find_element(By.ID, 'quiz-settings-panel').get_property('hidden'))
    progress['phase'] = 'mobile width'
    driver.set_window_size(390, 900)
    assert driver.execute_script('return document.documentElement.scrollWidth<=innerWidth+1'), name
    viewport = driver.execute_script('return {width:innerWidth,height:innerHeight}')
    progress['phase'] = 'reload and resume'
    driver.refresh()
    wait.until(lambda d: d.execute_script("return document.documentElement.dataset.webquizStatus==='webquiz_initialised'"))
    assert driver.execute_script("return getComputedStyle(document.getElementById('starting-page')).display==='none'"), name
    progress['phase'] = 'complete quiz'
    complete_quiz(driver, wait)
    if axe:
        progress['phase'] = 'completion accessibility scan'
        scan(driver, axe, name + '-complete', reports)
    driver.save_screenshot(str(output / (name + '-complete.png')))
    return {'fixture': name, 'viewport': viewport, 'keyboardStart': True, 'grading': True,
            'settings': True, 'resume': True, 'completion': True}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser', choices=('chrome','firefox','edge','safari'), default='chrome')
    parser.add_argument('--output', type=Path, default=Path('/tmp/webquiz-platform-browser'))
    parser.add_argument('--asset-cache', type=Path)
    parser.add_argument('--prepare', type=Path, help='write only public fixtures for manual screen-reader checks')
    args = parser.parse_args()
    output = args.output.resolve(); output.mkdir(parents=True, exist_ok=True)
    report = {'browser': args.browser, 'functional': [], 'accessibility': [], 'manualScreenReader': 'not performed'}
    try:
        with tempfile.TemporaryDirectory(prefix='webquiz-platform-browser-') as temporary:
            files, cases = build_site(Path(temporary), args.asset_cache)
            if args.prepare:
                destination = args.prepare.resolve(); destination.mkdir(parents=True, exist_ok=True)
                for name, contents in files.items():
                    path = destination / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(contents)
                print('Public fixtures written to ' + str(destination)); return 0
            axe = axe_asset.source(args.asset_cache)
            driver = make_driver(args.browser)
            try:
                report['capabilities'] = {k: driver.capabilities.get(k) for k in ('browserName','browserVersion','platformName')}
                with author.PreviewServer(files, 'default.html') as server:
                    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
                    try:
                        base = server.url.rsplit('/', 1)[0]
                        selected = cases if args.browser == 'chrome' else [c for c in cases if c[0] in ('default','darkblue','french','arabic')]
                        for name, _, _ in selected:
                            progress = {'fixture': name, 'phase': 'set window size'}
                            try:
                                driver.set_window_size(1200, 900)
                                report['functional'].append(exercise(driver, base, name, axe,
                                    report['accessibility'], output, progress))
                            except Exception as error:
                                report['failure'] = failure_diagnostics(driver, output, progress, error)
                                raise
                            print('Passed ' + args.browser + ': ' + name, flush=True)
                    finally:
                        server.shutdown(); thread.join(timeout=3)
            finally:
                driver.quit()
        report['passed'] = True
        return 0
    except Exception as error:
        report['passed'] = False; report['error'] = str(error); report['errorType'] = type(error).__name__
        raise
    finally:
        (output / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')

if __name__ == '__main__':
    raise SystemExit(main())
