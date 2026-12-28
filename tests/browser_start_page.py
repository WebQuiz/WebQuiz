# /// script
# requires-python = ">=3.12"
# dependencies = ["selenium"]
# ///
"""Check actual mouse/keyboard navigation before Start and after session reload."""
import argparse
from functools import partial
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait

from browser_dependencies import DependencyRequestHandler


def build_fixture(root, directory, name, *, timed=False, one_page=False, language='english', external=False):
    source = directory / (name + '.xml')
    source.write_text('<webquiz submit_button="true" time_limit="' + ('2' if timed else '0') +
        '" one_page="' + str(one_page).lower() + '" language="' + language +
        '" marking_mode="' + ('grade' if external else 'store') + '" marking_api="' + ('/mark' if external else '') +
        '"><title>Start page check</title><discussion><text>Read these instructions.</text></discussion>'
        '<question><text>Write four.</text><answer comparison="integer" prompt="true"><text>4</text></answer></question>'
        '<question><text>Write six.</text><answer comparison="integer" prompt="true"><text>6</text></answer></question>'
        '</webquiz>')
    (directory / 'settings').write_text('webquiz-url = /_assets\nmathjax = /noop.js\n')
    result = subprocess.run([sys.executable, str(root / 'webquiz/webquiz.py'), '-qq',
        '--rcfile', 'settings', source.name], cwd=directory,
        env={**os.environ, 'TEXINPUTS': str(root / 'latex') + ':', 'PYTHONDONTWRITEBYTECODE': '1'},
        capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


LOCKED_STATE = '''
const nav=document.getElementById('question-navigation');
return {navigation:nav?getComputedStyle(nav).display:'absent',
  timerRow:getComputedStyle(document.getElementById('quiz-timer-submit')).display,
  number:document.getElementById('question-number')?.textContent||'',
  start:getComputedStyle(document.getElementById('starting-page')).display,
  buttons:[...document.querySelectorAll('#side-menu [id^=button]')].map(b=>({
    disabled:b.getAttribute('aria-disabled'),tab:b.getAttribute('tabindex')})),
  blocks:[...document.querySelectorAll('.question[id^=question]')].map(q=>({
    inert:q.inert,hidden:q.getAttribute('aria-hidden'),display:getComputedStyle(q).display})),
  controls:[...document.querySelectorAll('.question input')].map(c=>c.disabled)};
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root = args.root.resolve()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    cases = [dict(name='untimed'), dict(name='timed', timed=True),
             dict(name='onepage', one_page=True), dict(name='external', external=True)]
    report = []
    with tempfile.TemporaryDirectory(prefix='webquiz-start-browser-') as temporary:
        directory = Path(temporary)
        for case in cases:
            build_fixture(root, directory, **case)
        release = threading.Event()
        server = ThreadingHTTPServer(('127.0.0.1', 0), partial(DependencyRequestHandler,
            directory=str(directory), asset_root=root, release=release))
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        options = webdriver.ChromeOptions()
        options.page_load_strategy = 'eager'
        for flag in ('--headless', '--disable-gpu', '--ignore-certificate-errors', '--force-color-profile=srgb'):
            options.add_argument(flag)
        driver = webdriver.Chrome(options=options)
        driver.set_page_load_timeout(10)
        driver.execute_cdp_cmd('Page.addScriptToEvaluateOnNewDocument', {
            'source': 'window.testAlerts=[];window.alert=m=>testAlerts.push(m);'})
        try:
            for case in cases:
                for width in (1100,375):
                    driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride', {
                        'width': width, 'height': 900, 'deviceScaleFactor': 1, 'mobile': False})
                    url=f'http://127.0.0.1:{server.server_port}/{case["name"]}.html'
                    driver.get(url)
                    wait=WebDriverWait(driver,8)
                    wait.until(lambda d:d.execute_script(
                        "return document.documentElement.dataset.webquizStatus==='webquiz_initialised'"))
                    driver.execute_script('localStorage.clear();sessionStorage.clear()')
                    driver.refresh()
                    wait.until(lambda d:d.execute_script(
                        "return document.documentElement.dataset.webquizStatus==='webquiz_initialised'"))
                    initial=driver.execute_script(LOCKED_STATE)
                    assert initial['navigation'] in ('none','absent') and initial['number']=='',initial
                    assert all(b=={'disabled':'true','tab':'-1'} for b in initial['buttons']),initial
                    assert all(q['inert'] and q['display']=='none' for q in initial['blocks']),initial
                    assert all(initial['controls']),initial
                    assert initial['timerRow']==('flex' if case.get('timed') else 'none'),initial
                    # The actual click is intercepted by inert navigation; direct handlers
                    # and a keyboard event must independently leave the attempt locked.
                    driver.execute_script("document.getElementById('button1').click();gotoQuestion(2);gotoSourceQuestion(-1);nextQuestion(1);nextQuestion(-1);history.pushState(2,'','');dispatchEvent(new PopStateEvent('popstate',{state:2}));document.getElementById('button2').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));")
                    assert driver.execute_script(LOCKED_STATE)==initial
                    driver.execute_script("document.forms[0].elements[0].value='';startQuiz('Enter an identifier')")
                    assert driver.execute_script(LOCKED_STATE)==initial
                    driver.save_screenshot(str(output/f'{case["name"]}-{width}-start.png'))
                    identifier=driver.find_element(By.CSS_SELECTOR,'#starting-page input[type=text]')
                    identifier.send_keys('Student')
                    driver.find_element(By.CSS_SELECTOR,'#starting-page input[type=submit]').click()
                    wait.until(lambda d:d.execute_script("return getComputedStyle(document.getElementById('starting-page')).display==='none'"))
                    assert driver.execute_script("return document.activeElement.id") == 'question-1'
                    assert driver.execute_script("const n=document.getElementById('question-navigation');return n?getComputedStyle(n).display:'absent'") == ('absent' if case.get('one_page') else 'contents')
                    assert driver.execute_script("return [...document.querySelectorAll('.question input')].every(c=>!c.disabled)")
                    if not driver.find_element(By.ID,'side-menu').is_displayed():
                        driver.find_element(By.ID,'side-label-closed').click()
                    driver.find_element(By.ID,'button2').click()
                    assert driver.execute_script("return getComputedStyle(document.getElementById('question2')).display")!='none'
                    assert driver.execute_script("return document.activeElement.id")=='question2'
                    if not driver.find_element(By.ID,'side-menu').is_displayed():
                        driver.find_element(By.ID,'side-label-closed').click()
                    driver.find_element(By.ID,'button1').send_keys(Keys.ENTER)
                    assert driver.execute_script("return getComputedStyle(document.getElementById('question1')).display")!='none'
                    assert driver.execute_script("return document.activeElement.id")=='question1'
                    driver.refresh()
                    wait.until(lambda d:d.execute_script("return document.documentElement.dataset.webquizStatus==='webquiz_initialised'"))
                    assert driver.execute_script("return document.activeElement.id") not in ('question1','question2','question-1')
                    assert driver.execute_script("return getComputedStyle(document.getElementById('starting-page')).display")=='none'
                    assert driver.execute_script("return document.getElementById('button1').getAttribute('aria-disabled')")=='false'
                    assert driver.execute_script('return document.documentElement.scrollWidth<=innerWidth+1')
                    driver.save_screenshot(str(output/f'{case["name"]}-{width}-resumed.png'))
                    report.append({'name':case['name'],'width':width,'prestartLocked':True,'afterStartEnabled':True,'reloadResumes':True})
                    print('Passed',case['name'],width,flush=True)
        finally:
            driver.quit();release.set();server.shutdown();server.server_close()
            (output/'report.json').write_text(json.dumps(report,indent=2))
    print('All eight real browser start-page checks passed')


if __name__=='__main__':
    main()
