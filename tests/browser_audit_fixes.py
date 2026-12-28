# /// script
# requires-python = ">=3.12"
# dependencies = ["selenium"]
# ///
"""Real-browser regressions for editing conflicts, navigation and response limits."""
import argparse
import json
from pathlib import Path
import tempfile
import browser_interface as fixture
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
ROOT = Path(__file__).resolve().parents[1]


def concurrent_tabs(driver, base, *, fallback=False):
    injections = {}
    if fallback:
        injections[driver.current_window_handle] = driver.execute_cdp_cmd('Page.addScriptToEvaluateOnNewDocument', {'source':
            "Object.defineProperty(navigator,'locks',{value:undefined,configurable:true})"})
    name = 'audit-fallback' if fallback else 'audit-writer'
    try:
        driver.get(base+'/'+name+'.html'); fixture.wait_status(driver,'webquiz_initialised')
        owner = driver.current_window_handle
        driver.find_element('css selector','#Q1Form input[type=text]').send_keys('kept in owner')
        driver.switch_to.new_window('tab'); reader = driver.current_window_handle
        if fallback:
            injections[reader] = driver.execute_cdp_cmd('Page.addScriptToEvaluateOnNewDocument', {'source':
                "Object.defineProperty(navigator,'locks',{value:undefined,configurable:true})"})
        driver.get(base+'/'+name+'.html'); fixture.wait_status(driver,'webquiz_initialised')
        if fallback:
            driver.switch_to.window(owner)
            driver.find_element('css selector','#Q1Form input[type=text]').send_keys(' after second tab')
            driver.switch_to.window(reader)
        WebDriverWait(driver,8).until(lambda d: bool(d.find_elements('id','quiz-writer-warning')))
        assert not driver.find_element('css selector','#Q1Form input[type=text]').is_enabled()
        assert driver.find_element('id','quiz-writer-warning').get_attribute('role') == 'alert'
        assert [b.text for b in driver.find_elements('css selector','#quiz-writer-warning button')] == ['Reload quiz','Download my answers']
        driver.execute_script('gotoQuestion(2)')
        driver.switch_to.window(owner); driver.close(); driver.switch_to.window(reader)
        driver.find_element('css selector','#quiz-writer-warning button').click()
        fixture.wait_status(driver,'webquiz_initialised')
        assert not driver.find_elements('id','quiz-writer-warning')
        driver.execute_script('gotoQuestion(1)')
        field = driver.find_element('css selector','#Q1Form input[type=text]')
        assert field.is_enabled()
        assert field.get_attribute('value') == 'kept in owner'+(' after second tab' if fallback else '')
        driver.execute_script("dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}));dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}));")
        fixture.wait_status(driver,'webquiz_initialised')
        assert driver.find_element('css selector','#Q1Form input[type=text]').is_enabled()
    finally:
        current = driver.current_window_handle
        for handle,injection in injections.items():
            if handle in driver.window_handles:
                driver.switch_to.window(handle)
                driver.execute_cdp_cmd('Page.removeScriptToEvaluateOnNewDocument', {'identifier':injection['identifier']})
        driver.switch_to.window(current)


def readonly_revision_change(driver, base, directory, public):
    name='audit-revision'
    driver.get(base+'/'+name+'.html');fixture.wait_status(driver,'webquiz_initialised')
    owner=driver.current_window_handle
    driver.find_element('css selector','#Q1Form input[type=text]').send_keys('active old revision answer')
    stored="return localStorage.getItem(location.pathname+':audit-revision')"
    previous=driver.execute_script(stored)
    assert previous is not None
    revised=fixture.INPUT.replace('<text>algebra</text>','<text>geometry</text>')*2
    fixture.build(directory,public,name,revised)
    driver.switch_to.new_window('tab');reader=driver.current_window_handle
    driver.get(base+'/'+name+'.html');fixture.wait_status(driver,'webquiz_initialised')
    assert driver.find_element('id','quiz-writer-warning').is_displayed()
    assert not driver.find_element('css selector','#Q1Form input[type=text]').is_enabled()
    assert driver.execute_script(stored) == previous,'A read-only signature mismatch must not delete the active attempt'
    driver.execute_script('gotoQuestion(2)')
    assert driver.execute_script(stored) == previous
    driver.switch_to.window(owner);driver.close();driver.switch_to.window(reader)
    driver.find_element('css selector','#quiz-writer-warning button').click()
    fixture.wait_status(driver,'webquiz_initialised')
    assert not driver.find_elements('id','quiz-writer-warning')
    field=driver.find_element('css selector','#Q1Form input[type=text]')
    assert field.is_enabled() and field.get_attribute('value') == ''
    assert driver.execute_script(stored) not in (None,previous)
    field.send_keys('new revision answer')
    driver.refresh();fixture.wait_status(driver,'webquiz_initialised')
    assert driver.find_element('css selector','#Q1Form input[type=text]').get_attribute('value') == 'new revision answer'


def independent_sessions(driver, base):
    driver.get(base+'/audit-session.html');fixture.wait_status(driver,'webquiz_initialised')
    owner=driver.current_window_handle
    driver.find_element('css selector','#Q1Form input[type=text]').send_keys('first tab')
    driver.switch_to.new_window('tab')
    driver.get(base+'/audit-session.html');fixture.wait_status(driver,'webquiz_initialised')
    assert not driver.find_elements('id','quiz-writer-warning')
    field=driver.find_element('css selector','#Q1Form input[type=text]')
    assert field.is_enabled() and field.get_attribute('value') == ''
    field.send_keys('second tab')
    driver.close();driver.switch_to.window(owner)
    assert driver.find_element('css selector','#Q1Form input[type=text]').get_attribute('value') == 'first tab'


def dropdown_and_focus(driver, base):
    for name in ('audit-menu','audit-menu-rtl'):
        for width in (320,390,1100):
            driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride',{'width':width,'height':844,'deviceScaleFactor':1,'mobile':False})
            driver.get(base+'/'+name+'.html');fixture.wait_status(driver,'webquiz_initialised')
            driver.execute_script("WQ.quizIndex=[['A quiz with a longer descriptive title','audit-menu.html'],['Quiz two','audit-menu.html']]")
            toggle = driver.find_element('id','quizzes-menu-icon')
            assert toggle.get_attribute('aria-controls') == 'quiz-index-menu'
            toggle.send_keys(Keys.ENTER)
            bounds = driver.execute_script("const r=document.getElementById('quiz-index-menu').getBoundingClientRect();return {left:r.left,right:r.right,viewport:innerWidth,scroll:document.documentElement.scrollWidth};")
            assert bounds['left'] >= 11 and bounds['right'] <= bounds['viewport']-11,bounds
            assert bounds['scroll'] <= bounds['viewport']+1,bounds
            toggle.send_keys(Keys.ESCAPE)
            assert toggle.get_attribute('aria-expanded') == 'false'
            assert not driver.find_element('id','quiz-index-menu').is_displayed()
            assert driver.switch_to.active_element.get_attribute('id') == 'quizzes-menu-icon'
    driver.get(base+'/audit-writer.html');fixture.wait_status(driver,'webquiz_initialised')
    driver.execute_script('gotoQuestion(1)')
    driver.find_element('css selector','#Q1Form input[name=next]').click()
    assert driver.switch_to.active_element.get_attribute('id') == 'question2'
    driver.back()
    WebDriverWait(driver,8).until(lambda d:d.execute_script("return document.activeElement.id==='question1'"))


def response_limits(driver, base, handler):
    handler.posts = 0; handler.fail_post = False
    driver.get(base+'/audit-limits.html');fixture.wait_status(driver,'webquiz_initialised')
    driver.find_element('css selector','#starting-page input[type=text]').send_keys('Student')
    driver.find_element('css selector','#starting-page input[type=submit]').send_keys(Keys.ENTER)
    assert driver.switch_to.active_element.get_attribute('id') == 'question1'
    assert driver.find_element('css selector','#Q1Form input[type=text]').get_attribute('maxlength') == '131072'
    driver.execute_script("document.querySelector('#Q1Form input[type=text]').value='x'.repeat(65537);submitQuiz()")
    assert handler.posts == 0
    assert driver.find_element('css selector','#Q1Form input[type=text]').is_enabled()
    assert not driver.find_elements('id','quiz-result')
    # Four individually valid astral answers exceed the 1MiB UTF-8 body cap.
    driver.execute_script("for(let q=1;q<=4;q++)document.querySelector('#Q'+q+'Form input[type=text]').value='😀'.repeat(65536);submitQuiz()")
    assert handler.posts == 0
    assert driver.find_element('css selector','#Q1Form input[type=text]').is_enabled()
    assert 'too large' in driver.find_element('id','quiz-notice').text
    driver.execute_script("for(let q=2;q<=4;q++)document.querySelector('#Q'+q+'Form input[type=text]').value='short';submitQuiz()")
    WebDriverWait(driver,8).until(lambda _: handler.posts == 1)
    WebDriverWait(driver,8).until(lambda d:bool(d.find_elements('id','quiz-result')))
    assert not driver.find_element('css selector','#Q1Form input[type=text]').is_enabled()
    handler.posts = 0; handler.fail_post = True


def run(output, runtime_source=None):
    output.mkdir(parents=True,exist_ok=True)
    class Handler(fixture.Handler):
        def do_GET(self):
            if runtime_source and self.path == '/_assets/javascript/webquiz.min.js':
                data=Path(runtime_source).read_bytes()
                self.send_response(200);self.send_header('Content-Type','text/javascript');self.end_headers();self.wfile.write(data)
            else:super().do_GET()
    with tempfile.TemporaryDirectory(prefix='webquiz-audit-regression-') as temporary:
        directory=Path(temporary);public=directory/'public'
        for name in ('audit-writer','audit-fallback','audit-revision'):
            fixture.build(directory,public,name,fixture.INPUT*2)
        fixture.build(directory,public,'audit-session',fixture.INPUT,store='session')
        body='<unit_name url="/" quizzes_url="/">Course</unit_name>'+fixture.INPUT*2
        for name,language in (('audit-menu','english'),('audit-menu-rtl','arabic')):
            fixture.build(directory,public,name,body,language=language,breadcrumbs='Mathematics 101 semester one|quizindex')
        fixture.build(directory,public,'audit-limits',fixture.INPUT*4,marking_mode='grade',marking_api='/mark')
        with fixture.fixture_server(public,ROOT,handler=Handler) as server:
            base=f'http://127.0.0.1:{server.server_port}';driver=fixture.make_driver()
            try:
                concurrent_tabs(driver,base)
                concurrent_tabs(driver,base,fallback=True)
                readonly_revision_change(driver,base,directory,public)
                independent_sessions(driver,base)
                dropdown_and_focus(driver,base)
                response_limits(driver,base,Handler)
                driver.save_screenshot(str(output/'completed-limits.png'))
            finally:driver.quit()
    results=['One editing tab preserves answers, including revision changes, fallback conflicts and recovery',
        'Quiz dropdown stays within LTR/RTL mobile bounds and Escape restores focus; Back focuses content',
        'Start focuses content; Unicode response/body limits reject before locking and permit correction']
    (output/'results.json').write_text(json.dumps(results,indent=2))
    return results


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--runtime-source',type=Path)
    args=parser.parse_args()
    for result in run(args.output,args.runtime_source):print('Passed:',result)
