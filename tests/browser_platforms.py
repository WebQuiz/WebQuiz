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

# No WebQuiz runtime, styles or assets: a failing probe points to native browser
# interaction before any quiz behaviour is involved.
NATIVE_CONTROLS = b'''<!doctype html><html lang="en"><meta charset="utf-8">
<title>Native pointer controls</title><body>
<h1>Native pointer controls</h1>
<p><input id="native-radio" type="radio" name="native-choice"><label for="native-radio">Select this option</label></p>
<button id="native-button" type="button">Read selection</button>
<output id="native-result" role="status">Not checked</output>
<script>
window.nativePointerEvents = [];
for (const type of ['pointerdown','pointerup','mousedown','mouseup','click','input','change']) {
  document.addEventListener(type,event=>window.nativePointerEvents.push({type:event.type,target:event.target.id,
    trusted:event.isTrusted,checked:document.getElementById('native-radio').checked}),true);
}
document.getElementById('native-button').addEventListener('click',()=>{
  const result=document.getElementById('native-result');
  result.dataset.selected=String(document.getElementById('native-radio').checked);
  result.textContent=result.dataset.selected==='true'?'Selected':'Not selected';
});
</script></body></html>'''

def build_site(directory, cache=None):
    files = {'native-controls.html': NATIVE_CONTROLS}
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

def make_driver(browser, output, startup=None):
    startup = {} if startup is None else startup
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
    startup['requestedCapabilities'] = options.to_capabilities()
    arguments = {'options': options}
    service = None
    if browser == 'safari':
        startup['phase'] = 'create Safari service'
        startup['driverLog'] = str(output / 'safaridriver-process.log')
        startup['nativeDiagnostics'] = str(Path.home() / 'Library/Logs/com.apple.WebDriver')
        service = webdriver.SafariService(executable_path='/usr/bin/safaridriver',
                                          enable_logging=True, log_output=startup['driverLog'])
        arguments['service'] = service
    startup['phase'] = 'create browser session'
    try:
        driver = factory(**arguments)
    except BaseException:
        if service is not None:
            try:
                service.stop()
            except BaseException as cleanup_error:
                # Preserve the session-creation error even if cleanup fails.
                startup['cleanupError'] = str(cleanup_error)
        raise
    startup['phase'] = 'configure browser timeouts'
    driver.set_page_load_timeout(30)
    driver.set_script_timeout(45)
    startup['phase'] = 'ready'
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

def open_side_menu(driver, wait, progress=None):
    if not driver.find_element(By.ID, 'side-menu').is_displayed():
        native_click(driver, wait, By.ID, 'side-label-closed', progress)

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


def install_pointer_trace(driver):
    # A navigation creates a new document, so the standalone probe's listeners
    # cannot diagnose later quiz interactions. Keep this trace bounded.
    driver.execute_script("""
        window.nativePointerEvents=[];
        for(const type of ['pointerdown','pointerup','mousedown','mouseup','click','input','change','focusin','focusout']) {
            document.addEventListener(type,event=>{
                const events=window.nativePointerEvents;
                if(events.length===200)events.shift();
                events.push({type:event.type,target:event.target.id,tag:event.target.tagName,
                    trusted:event.isTrusted,checked:event.target.checked??null,
                    clientX:event.clientX??null,clientY:event.clientY??null,
                    activeElement:document.activeElement?.id});
            },true);
        }
    """)


def native_click(driver, wait, by, value, progress=None):
    """Wait for the active window's painted hit target, then click natively."""
    if progress is not None:
        progress['pointerTarget'] = {'by': by, 'value': value}
        progress.pop('pointerReadiness', None)
    driver.switch_to.window(driver.current_window_handle)
    element = driver.find_element(by, value)
    painted = driver.execute_async_script("""
        const element=arguments[0],done=arguments[arguments.length-1];
        let finished=false;
        const finish=painted=>{if(!finished){finished=true;clearTimeout(timer);done(painted);}};
        const timer=setTimeout(()=>finish(false),5000);
        element.scrollIntoView({block:'center',inline:'nearest',behavior:'auto'});
        requestAnimationFrame(()=>requestAnimationFrame(()=>finish(true)));
    """, element)
    assert painted, 'The active browser window did not produce two animation frames'
    def ready(browser):
        state = browser.execute_script("""
            const element=arguments[0],rect=element.getBoundingClientRect(),style=getComputedStyle(element);
            const left=Math.max(0,rect.left),right=Math.min(innerWidth,rect.right);
            const top=Math.max(0,rect.top),bottom=Math.min(innerHeight,rect.bottom);
            const point={x:(left+right)/2,y:(top+bottom)/2};
            const hit=right>left&&bottom>top?document.elementFromPoint(point.x,point.y):null;
            return {ready:!element.disabled&&style.visibility==='visible'&&style.display!=='none'&&
                rect.width>0&&rect.height>0&&!!hit&&(hit===element||element.contains(hit)),
                rect:{x:rect.x,y:rect.y,width:rect.width,height:rect.height},point,
                hit:hit?{id:hit.id,tag:hit.tagName}:null};
        """, browser.find_element(by, value))
        if progress is not None:
            progress['pointerReadiness'] = state
        return state['ready']
    wait.until(ready, 'The native pointer target is outside the viewport or obscured: ' + value)
    # WebElement.click remains a real WebDriver pointer interaction. Never set
    # checked, dispatch a synthetic click, or fall back to keyboard selection.
    driver.find_element(by, value).click()


def native_controls(driver, base, progress):
    wait = WebDriverWait(driver, 15)
    progress.update(fixture='native-controls', phase='native radio sanity check')
    driver.get(base + '/native-controls.html')
    native_click(driver, wait, By.ID, 'native-radio', progress)
    wait.until(lambda d: d.find_element(By.ID, 'native-radio').is_selected(),
               'The independent native radio did not become selected')
    progress['phase'] = 'native button sanity check'
    native_click(driver, wait, By.ID, 'native-button', progress)
    wait.until(lambda d: d.find_element(By.ID, 'native-result').get_attribute('data-selected') == 'true',
               'The independent native button did not observe the selected radio')
    return {'radio': True, 'button': True}


def answer_choice(driver, wait, progress=None):
    # Keep both actions native, and observe selection before asking the runtime
    # to grade it, so an unobserved native selection is distinguished from a
    # grading failure rather than becoming an opaque marker timeout.
    native_click(driver, wait, By.ID, 'Q3option0', progress)
    wait.until(lambda d: d.find_element(By.ID, 'Q3option0').is_selected(),
               'The native radio click did not select the correct Q3 option')
    native_click(driver, wait, By.CSS_SELECTOR, '#Q3Form input[name=answer]', progress)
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
            const describe = node => {
                if (!node) return null;
                const rect=node.getBoundingClientRect(),style=getComputedStyle(node);
                return {id:node.id,tag:node.tagName,
                    rect:{x:rect.x,y:rect.y,width:rect.width,height:rect.height},
                    display:style.display,visibility:style.visibility,opacity:style.opacity,
                    pointerEvents:style.pointerEvents,position:style.position,zIndex:style.zIndex,
                    overflowX:style.overflowX,overflowY:style.overflowY,transform:style.transform,
                    scroll:{left:node.scrollLeft,top:node.scrollTop,width:node.scrollWidth,height:node.scrollHeight}};
            };
            const ancestors = node => {
                const result=[];
                for(let parent=node?.parentElement;parent&&result.length<12;parent=parent.parentElement)
                    result.push(describe(parent));
                return result;
            };
            const control = node => ({...describe(node),type:node.type,checked:node.checked,
                disabled:node.disabled,displayed:!!node.getClientRects().length,
                label:node.getAttribute('aria-labelledby'),ancestors:ancestors(node)});
            const locator=arguments[0],target=locator?.by==='id'?document.getElementById(locator.value):
                locator?.by==='css selector'?document.querySelector(locator.value):null;
            const state = {url:location.href,readyState:document.readyState,
                status:document.documentElement.dataset.webquizStatus,
                visibility:document.visibilityState,hasFocus:document.hasFocus(),
                activeElement:describe(document.activeElement),
                viewport:{width:innerWidth,height:innerHeight,outerWidth,outerHeight,devicePixelRatio,
                    screenX,screenY,screen:{width:screen.width,height:screen.height,
                        availableWidth:screen.availWidth,availableHeight:screen.availHeight},
                    visual:visualViewport?{width:visualViewport.width,height:visualViewport.height,
                        offsetLeft:visualViewport.offsetLeft,offsetTop:visualViewport.offsetTop,scale:visualViewport.scale}:null},
                scroll:{x:scrollX,y:scrollY},document:describe(document.documentElement),body:describe(document.body),
                pointerTarget:target?control(target):null,
                question3:{geometry:describe(document.getElementById('question3')),
                    marker:document.getElementById('button3')?.className,
                    controls:Array.from(document.querySelectorAll('#Q3Form input')).map(control)},
                nativeProbe:{events:window.nativePointerEvents||null,
                    result:document.getElementById('native-result')?.textContent,
                    controls:Array.from(document.querySelectorAll('#native-radio,#native-button')).map(control)},
                notices:Array.from(document.querySelectorAll('[role=alert]'))
                    .filter(node=>node.getClientRects().length).map(node=>node.textContent)};
            return state;
        """, progress.get('pointerTarget'))
    except Exception as capture_error:
        details['stateError'] = str(capture_error)
    try:
        details['windowRect'] = driver.get_window_rect()
        details['windowHandle'] = driver.current_window_handle
    except Exception as capture_error:
        details['windowError'] = str(capture_error)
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
    install_pointer_trace(driver)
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
    answer_choice(driver, wait, progress)
    if axe:
        progress['phase'] = 'answered accessibility scan'
        scan(driver, axe, name + '-answered', reports)
    progress['phase'] = 'reader settings'
    open_side_menu(driver, wait, progress)
    native_click(driver, wait, By.ID, 'quiz-settings-toggle', progress)
    wait.until(lambda d: not d.find_element(By.ID, 'quiz-settings-panel').get_property('hidden'))
    if axe:
        scan(driver, axe, name + '-settings', reports)
    driver.find_element(By.ID, 'quiz-settings-toggle').send_keys(Keys.ESCAPE)
    wait.until(lambda d: d.find_element(By.ID, 'quiz-settings-panel').get_property('hidden'))
    progress['phase'] = 'mobile width'
    driver.set_window_rect(x=0, y=0, width=390, height=900)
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
            report['startup'] = {}
            driver = make_driver(args.browser, output, report['startup'])
            try:
                report['capabilities'] = {k: driver.capabilities.get(k) for k in ('browserName','browserVersion','platformName')}
                with author.PreviewServer(files, 'default.html') as server:
                    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
                    try:
                        base = server.url.rsplit('/', 1)[0]
                        progress = {'fixture': 'native-controls', 'phase': 'set window size'}
                        try:
                            driver.set_window_rect(x=0, y=0, width=1200, height=900)
                            report['nativePointer'] = native_controls(driver, base, progress)
                        except Exception as error:
                            report['failure'] = failure_diagnostics(driver, output, progress, error)
                            raise
                        selected = cases if args.browser == 'chrome' else [c for c in cases if c[0] in ('default','darkblue','french','arabic')]
                        for name, _, _ in selected:
                            progress = {'fixture': name, 'phase': 'set window size'}
                            try:
                                driver.set_window_rect(x=0, y=0, width=1200, height=900)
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
