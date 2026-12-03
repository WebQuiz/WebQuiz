#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["selenium"]
# ///
# WebQuiz | Real-browser interface and draft regressions
# Copyright (C) Andrew Mathas, University of Sydney.
# Distributed under the GNU General Public License, version 3 or later.
# This file is part of the WebQuiz system.
"""Run with uv run --script tests/browser_interface.py [--output DIRECTORY]."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
from urllib.parse import urlsplit

from browser_encryption import fixture_server, make_driver, wait_status, EncryptionHandler
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait

ROOT = Path(__file__).resolve().parents[1]
INPUT = '<question><text>Enter a mathematical subject.</text><answer comparison="string" prompt="true"><text>algebra</text></answer></question>'
CHOICE = '''<question><text>Choose a statement.</text><choice type="single" columns="1">
<item correct="true" symbol="(a)"><text><![CDATA[The first statement has all the necessary steps. <a href="#note">Read the note</a>]]></text></item>
<item correct="false" symbol="(b)"><text>The second statement omits a step.</text></item></choice></question>'''


class Handler(EncryptionHandler):
    gates = {}
    posts = 0

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in type(self).gates:
            type(self).gates[path].wait(15)
            self.send_response(200)
            self.send_header('Content-Type', 'text/javascript')
            self.end_headers()
            try:
                self.wfile.write((ROOT/'javascript/webquiz.min.js').read_bytes() if 'runtime' in path else b'/* MathJax fixture */')
            except (BrokenPipeError, ConnectionResetError):
                pass
            return
        super().do_GET()
    fail_post = True

    def do_POST(self):
        type(self).posts += 1
        self.rfile.read(int(self.headers.get('Content-Length', '0')))
        self.send_response(500 if type(self).fail_post else 200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(b'{"status":"success"}')


def build(directory, public, name, questions, **options):
    attrs = {'language':'english', 'submit_button':'false', 'feedback':'true', **options}
    source = directory / (name + '.xml')
    source.write_text('<webquiz ' + ' '.join(f'{k}="{v}"' for k,v in attrs.items()) +
                      '><title>Interface regression</title>' + questions + '</webquiz>')
    settings = directory / 'settings'
    settings.write_text('webquiz-url = /_assets\nmathjax = /noop.js\nlanguage = english\n')
    result = subprocess.run([sys.executable, str(ROOT/'webquiz/webquiz.py'), '-qq', '--rcfile',
        str(settings), '--web-directory', str(public), str(source)], cwd=directory,
        env={**os.environ,'TEXINPUTS':str(ROOT/'latex')+':','PYTHONDONTWRITEBYTECODE':'1'},
        text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def run(output):
    reports = []
    with tempfile.TemporaryDirectory(prefix='webquiz-interface-') as temporary:
        directory = Path(temporary);public=directory/'public';public.mkdir()
        build(directory,public,'button',INPUT+CHOICE)
        build(directory,public,'change',INPUT,check_on='change')
        build(directory,public,'long',INPUT*80)
        build(directory,public,'drawer',INPUT+CHOICE,menu_style='drawer',layout='reading',show_progress='false')
        build(directory,public,'submit',INPUT,submit_button='true',marking_api='/mark')
        html=(public/'button.html').read_text()
        for name,old,new in (('slow','/_assets/javascript/webquiz.min.js','/delayed-runtime.js'),
                             ('mathslow','/noop.js?config=MML_CHTML','/delayed-math.js'),
                             ('broken','/_assets/javascript/webquiz.min.js','/missing-runtime.js'),
                             ('timeout','/noop.js?config=MML_CHTML','/timeout-math.js')):
            (public/(name+'.html')).write_text(html.replace('src="'+old+'"','src="'+new+'"'))
        Handler.gates={path:threading.Event() for path in ('/delayed-runtime.js','/delayed-math.js','/timeout-math.js')}
        with fixture_server(public,ROOT,handler=Handler) as server:
            base=f'http://127.0.0.1:{server.server_port}'
            driver=make_driver()
            try:
                def load(name):
                    driver.get(base+'/'+name+'.html');wait_status(driver,'webquiz_initialised')
                def check():
                    driver.find_element('css selector','#Q1Form input[name=answer]').click()
                driver.set_window_size(1200,900)
                for name,path in (('slow','/delayed-runtime.js'),('mathslow','/delayed-math.js')):
                    driver.get(base+'/'+name+'.html')
                    assert driver.find_element('id','webquiz-loading').is_displayed(), name
                    assert not driver.find_element('css selector','#Q1Form input[type=text]').is_enabled()
                    assert not driver.find_element('css selector','#Q1Form input[name=answer]').is_enabled()
                    Handler.gates[path].set();wait_status(driver,'webquiz_initialised')
                    assert driver.find_element('css selector','#Q1Form input[type=text]').is_enabled()
                driver.get(base+'/broken.html');wait_status(driver,'webquiz_failed')
                assert driver.find_element('css selector','.warning').text
                assert not driver.find_element('css selector','#Q1Form input[type=text]').is_enabled()
                timer=driver.execute_cdp_cmd('Page.addScriptToEvaluateOnNewDocument',{'source':
                    'const oldTimeout=setTimeout;window.setTimeout=(fn,ms,...args)=>oldTimeout(fn,ms===30000?500:ms,...args);'})
                driver.get(base+'/timeout.html');wait_status(driver,'webquiz_failed')
                Handler.gates['/timeout-math.js'].set()
                driver.execute_cdp_cmd('Page.removeScriptToEvaluateOnNewDocument',{'identifier':timer['identifier']})
                reports.append('Slow scripts show a locked loading state; missing scripts and timeouts explain failure')
                load('button')
                assert driver.execute_script("return getComputedStyle(document.querySelector('.skip-link')).clipPath")=='inset(50%)'
                assert driver.execute_script("const link=document.querySelector('.skip-link');link.focus();return getComputedStyle(link).clipPath")=='none'
                field=driver.find_element('css selector','#Q1Form input[type=text]')
                assert field.get_attribute('size')=='20'
                field.send_keys('wrong',Keys.TAB)
                assert driver.find_element('id','button1').get_attribute('class').split() and 'answered' in driver.find_element('id','button1').get_attribute('class')
                check()
                # One explicit check must count once; a duplicate would lose the star
                # after a correct first attempt in the companion fixture below.
                assert 'cross' in driver.find_element('id','button1').get_attribute('class')
                field.clear();field.send_keys('draft');driver.refresh();wait_status(driver,'webquiz_initialised')
                assert driver.find_element('css selector','#Q1Form input[type=text]').get_attribute('value')=='draft'
                driver.find_element('id','button2').click()
                driver.find_element('id','Q2option0-label').click()
                assert driver.find_element('id','Q2option0').is_selected()
                driver.find_element('css selector','#Q2option0-label a').click()
                assert driver.find_element('id','Q2option0').is_selected()
                # A freshly re-keyed, otherwise identical publication reloads and keeps drafts.
                build(directory,public,'button',INPUT+CHOICE)
                version=re.search(r'name="webquiz-data-version" content="([a-f0-9]{64})"',(public/'button.html').read_text())[1]
                driver.execute_script("dispatchEvent(new Event('focus'))")
                WebDriverWait(driver,10).until(lambda d:'webquiz-version='+version in d.current_url)
                wait_status(driver,'webquiz_initialised')
                assert driver.find_element('id','Q2option0').is_selected()
                assert driver.find_element('css selector','#Q1Form input[type=text]').get_attribute('value')=='draft'
                assert driver.find_element('id','button2').get_attribute('aria-current')=='step'
                assert driver.find_element('id','quiz-progress').text=='Question 2 of 2; 2 answered'
                assert driver.find_element('css selector','main#quiz-main')
                driver.save_screenshot(str(output/'desktop.png'))
                reports.append('Drafts survive navigation and publication reload; choice text and links work')
                load('change')
                field=driver.find_element('css selector','#Q1Form input[type=text]')
                field.send_keys('wrong',Keys.ENTER)
                # Inspect stored attempts to detect a change + submit duplicate.
                state=driver.execute_script("const v=Object.entries(localStorage).find(([k])=>k.endsWith(':change'));return JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(v[1].split('').reverse().join('').replace(/-/g,'+').replace(/_/g,'/')),c=>c.charCodeAt(0))))")
                assert state['attempts'][1]==1,state
                assert not driver.find_elements('css selector','#Q1Form input[name=answer]')
                reports.append('Change and Enter trigger a single check')
                driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride',{'width':375,'height':812,'deviceScaleFactor':1,'mobile':False})
                load('long')
                assert not driver.find_element('id','side-menu').is_displayed()
                assert driver.find_element('id','question1').rect['y']<450
                assert driver.execute_script('return document.documentElement.scrollWidth<=innerWidth+1')
                driver.find_element('id','side-label-closed').click()
                assert driver.find_element('id','side-menu').is_displayed()
                driver.find_element('id','button80').click()
                assert not driver.find_element('id','side-menu').is_displayed()
                assert driver.execute_script('return document.activeElement.id')=='question80'
                driver.find_element('id','side-label-closed').click()
                driver.find_element('id','side-label-open').send_keys(Keys.ESCAPE)
                assert not driver.find_element('id','side-menu').is_displayed()
                driver.save_screenshot(str(output/'mobile.png'))
                reports.append('An 80-question mobile menu collapses, scrolls and supports Escape')
                load('drawer')
                assert driver.find_element('css selector','html').get_attribute('data-webquiz-layout')=='reading'
                assert not driver.find_element('id','quiz-progress').is_displayed()
                load('submit')
                driver.find_element('css selector','#starting-page input[type=text]').send_keys('Student')
                driver.find_element('css selector','#starting-page input[type=submit]').click()
                driver.find_element('css selector','#Q1Form input[type=text]').send_keys('algebra')
                driver.find_element('css selector','#submit-button input').click()
                WebDriverWait(driver,8).until(lambda d:d.find_elements('id','quiz-submission-error'))
                notice=driver.find_element('id','quiz-submission-error')
                assert 'could not be saved' in notice.text,notice.text
                buttons=notice.find_elements('css selector','button')
                assert [b.text for b in buttons]==['Retry','Download my answers']
                driver.execute_script("window.downloaded=null;URL.createObjectURL=blob=>{window.downloaded=blob;return 'blob:stub'};HTMLAnchorElement.prototype.click=function(){}")
                buttons[1].click()
                payload=driver.execute_async_script('const done=arguments[0];downloaded.text().then(done)')
                data=json.loads(payload)
                assert data['answers']==['algebra'] and 'correct' not in payload and 'questions' not in data,data
                Handler.fail_post=False;buttons[0].click()
                WebDriverWait(driver,8).until(lambda d:not d.find_element('id','quiz-submission-error').is_displayed())
                assert Handler.posts==2,Handler.posts
                reports.append('Failed submission offers a safe answer download and one retry')
            finally:
                for gate in Handler.gates.values():gate.set()
                driver.quit()
    return reports


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=Path(tempfile.mkdtemp(prefix='webquiz-interface-output-')))
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    report=run(args.output)
    (args.output/'report.json').write_text(json.dumps(report,indent=2))
    for item in report:print('Passed:',item)

if __name__=='__main__':main()
