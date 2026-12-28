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
from selenium.webdriver.support.expected_conditions import alert_is_present, staleness_of
from selenium.webdriver.support.ui import Select, WebDriverWait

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


def reader_menu(driver, control):
    """Open the sidebar settings before using one of its real select controls."""
    settings=driver.find_element('id','quiz-settings')
    if not settings.is_displayed():
        driver.find_element('id','side-label-closed').click()
    if driver.find_element('id','quiz-settings-panel').get_property('hidden'):
        driver.find_element('id','quiz-settings-toggle').click()
    return Select(driver.find_element('id',control))


def settings_menu(driver):
    return reader_menu(driver,'theme-menu')


READER_KEYS=('webquiz-text-size','webquiz-line-spacing','webquiz-reading-layout')


def reading_style(driver):
    return driver.execute_script('''
      const body=getComputedStyle(document.body), card=getComputedStyle(document.querySelector('.quiz-questions'));
      const control=getComputedStyle(document.querySelector('#Q1Form input[name="answer"]'));
      return {rootFont:parseFloat(getComputedStyle(document.documentElement).fontSize),
        bodyFont:parseFloat(body.fontSize),lineHeight:parseFloat(body.lineHeight)/parseFloat(body.fontSize),
        padding:parseFloat(card.paddingInlineStart),controlGap:parseFloat(control.marginInlineEnd),
        pageWidth:document.querySelector('.quiz-page').getBoundingClientRect().width,
        authorLayout:document.documentElement.dataset.webquizLayout};
    ''')


def check_reader_preferences(driver, base, output):
    driver.get(base+'/reader.html');wait_status(driver,'webquiz_initialised')
    baseline=reading_style(driver)
    field=driver.find_element('css selector','#Q1Form input[type=text]')
    field.send_keys('algebra')
    driver.find_element('css selector','#Q1Form input[name=answer]').click()
    attempt=driver.execute_script('return Object.fromEntries(Object.entries(localStorage).filter(([key])=>key.endsWith(":reader")))')
    for value,factor in (('large',1.25),('larger',1.5)):
        reader_menu(driver,'text-size-menu').select_by_value(value)
        assert abs(reading_style(driver)['rootFont']-baseline['rootFont']*factor)<0.1
    for value,height in (('relaxed',1.8),('spacious',2)):
        reader_menu(driver,'line-spacing-menu').select_by_value(value)
        assert abs(reading_style(driver)['lineHeight']-height)<0.01
    reader_menu(driver,'text-size-menu').select_by_value('')
    reader_menu(driver,'line-spacing-menu').select_by_value('')
    reader_menu(driver,'reading-layout-menu').select_by_value('spacious')
    spacious=reading_style(driver)
    assert spacious['padding']>baseline['padding'],(baseline,spacious)
    assert spacious['controlGap']>baseline['controlGap'],(baseline,spacious)
    assert spacious['authorLayout']==baseline['authorLayout']=='wide'
    reader_menu(driver,'reading-layout-menu').select_by_value('')
    assert reading_style(driver)==baseline
    for control,value in (('text-size-menu','larger'),('line-spacing-menu','spacious'),('reading-layout-menu','spacious')):
        reader_menu(driver,control).select_by_value(value)
    assert driver.execute_script('return Object.fromEntries(Object.entries(localStorage).filter(([key])=>key.endsWith(":reader")))')==attempt
    driver.refresh();wait_status(driver,'webquiz_initialised')
    assert driver.find_element('css selector','#Q1Form input[type=text]').get_attribute('value')=='algebra'
    assert driver.find_element('id','button1').get_attribute('class').split().count('star')==1
    assert abs(reading_style(driver)['rootFont']-baseline['rootFont']*1.5)<0.1
    assert abs(reading_style(driver)['lineHeight']-2)<0.01
    check_reader_cross_quiz_and_saved_values(driver,base,output,baseline)


def check_reader_cross_quiz_and_saved_values(driver,base,output,baseline):
    # Preferences carry to another quiz without replacing its author layout.
    driver.get(base+'/reader-author.html');wait_status(driver,'webquiz_initialised')
    assert reading_style(driver)['authorLayout']=='reading'
    assert reader_menu(driver,'text-size-menu').first_selected_option.get_attribute('value')=='larger'
    assert reader_menu(driver,'line-spacing-menu').first_selected_option.get_attribute('value')=='spacious'
    assert reader_menu(driver,'reading-layout-menu').first_selected_option.get_attribute('value')=='spacious'
    for control in ('text-size-menu','line-spacing-menu','reading-layout-menu'):
        reader_menu(driver,control).select_by_value('')
    assert reading_style(driver)['authorLayout']=='reading'
    assert driver.execute_script('return arguments[0].map(key=>localStorage.getItem(key))',READER_KEYS)==[None,None,None]
    # Prepaint CSS must work while the runtime script is still pending.
    driver.execute_script('for(const [key,value] of arguments[0])localStorage.setItem(key,value)',
        list(zip(READER_KEYS,('larger','spacious','spacious'))))
    driver.get(base+'/reader-prepaint.html')
    assert driver.find_element('id','webquiz-loading').is_displayed()
    assert not driver.find_element('css selector','#Q1Form input[type=text]').is_enabled()
    assert abs(reading_style(driver)['rootFont']-baseline['rootFont']*1.5)<0.1
    assert abs(reading_style(driver)['lineHeight']-2)<0.01
    Handler.gates['/reader-delayed-runtime.js'].set();wait_status(driver,'webquiz_initialised')
    driver.execute_script('for(const key of arguments[0])localStorage.setItem(key,"unrecognized-value")',READER_KEYS)
    driver.get(base+'/reader.html');wait_status(driver,'webquiz_initialised')
    ignored=reading_style(driver)
    assert ignored==baseline,(baseline,ignored)
    assert driver.execute_script('return [document.documentElement.dataset.webquizTextSize,document.documentElement.dataset.webquizLineSpacing,document.documentElement.dataset.webquizReadingLayout]')==[None,None,None]
    for control in ('text-size-menu','line-spacing-menu','reading-layout-menu'):
        assert reader_menu(driver,control).first_selected_option.get_attribute('value')==''
    driver.execute_script('for(const key of arguments[0])localStorage.removeItem(key)',READER_KEYS)
    driver.save_screenshot(str(output/'reader-preferences-default.png'))


def check_settings_keyboard(driver, output):
    panel=driver.find_element('id','quiz-settings-panel')
    toggle=driver.find_element('id','quiz-settings-toggle')
    controls=['theme-menu','text-size-menu','line-spacing-menu','reading-layout-menu']
    assert toggle.tag_name=='button'
    assert toggle.accessible_name=='Settings',toggle.accessible_name
    assert toggle.get_attribute('title')=='Settings'
    assert toggle.get_attribute('aria-controls')=='quiz-settings-panel'
    assert toggle.get_attribute('aria-expanded')=='false' and panel.get_property('hidden')
    assert all(not driver.find_element('id',control).is_displayed() for control in controls)
    icon=toggle.find_element('css selector','svg')
    assert icon.get_attribute('aria-hidden')=='true' and icon.get_attribute('focusable')=='false'
    toggle.send_keys(Keys.TAB)
    assert not driver.execute_script('return !!document.activeElement.closest(".settings-panel")')
    toggle.send_keys(Keys.ENTER)
    assert toggle.get_attribute('aria-expanded')=='true' and panel.is_displayed()
    toggle.send_keys(Keys.ENTER)
    assert toggle.get_attribute('aria-expanded')=='false' and panel.get_property('hidden')
    toggle.send_keys(Keys.SPACE)
    assert toggle.get_attribute('aria-expanded')=='true'
    current=toggle
    for control in controls:
        current.send_keys(Keys.TAB)
        current=driver.switch_to.active_element
        assert current.get_attribute('id')==control,(control,current.get_attribute('id'))
    current.send_keys(Keys.TAB)
    WebDriverWait(driver,5).until(lambda browser:panel.get_property('hidden'))
    assert not driver.execute_script('return !!document.activeElement.closest("#quiz-settings")')
    settings_menu(driver)
    driver.find_element('id','reading-layout-menu').send_keys(Keys.ESCAPE)
    assert toggle.get_attribute('aria-expanded')=='false' and panel.get_property('hidden')
    assert driver.switch_to.active_element.get_attribute('id')=='quiz-settings-toggle'
    driver.save_screenshot(str(output/'settings-closed.png'))
    toggle.click()
    assert panel.is_displayed()
    driver.save_screenshot(str(output/'settings-open.png'))
    driver.find_element('css selector','.quiz-title').click()
    assert toggle.get_attribute('aria-expanded')=='false' and panel.get_property('hidden')


def check_settings_geometry(driver, output, name, width, language, size='default'):
    settings_menu(driver)
    values=driver.execute_script('''
      const toggle=document.getElementById('quiz-settings-toggle').getBoundingClientRect();
      const panel=document.querySelector('#quiz-settings .settings-panel').getBoundingClientRect();
      const logo=document.querySelector('#quiz-settings .webquizlogo').getBoundingClientRect();
      return {toggle:{x:toggle.x,y:toggle.y,width:toggle.width,height:toggle.height},
        panel:{left:panel.left,right:panel.right,top:panel.top,bottom:panel.bottom},
        sameBrandingRow:Math.min(logo.bottom,toggle.bottom)>Math.max(logo.top,toggle.top),
        viewport:innerWidth,overflow:document.documentElement.scrollWidth>innerWidth+1,
        direction:getComputedStyle(document.getElementById('quiz-settings')).direction};
    ''')
    assert 24<=values['toggle']['width']<=40 and 24<=values['toggle']['height']<=40,values
    assert values['sameBrandingRow'],values
    assert values['panel']['left']>=-1 and values['panel']['right']<=values['viewport']+1,values
    assert not values['overflow'],values
    assert values['direction']==('rtl' if language=='arabic' else 'ltr'),values
    expected=next(line.split('=',1)[1].strip() for line in
        (ROOT/'latex'/('webquiz-'+language+'.lang')).read_text(encoding='utf-8').splitlines()
        if line.split('=',1)[0].strip().lower().replace(' ','_')=='settings')
    toggle=driver.find_element('id','quiz-settings-toggle')
    assert toggle.accessible_name==expected,(toggle.accessible_name,expected)
    assert toggle.get_attribute('title')==expected
    driver.save_screenshot(str(output/f'settings-{name}-{width}-{size}.png'))
    # The open mobile drawer deliberately overlays the question title.
    # Its visible close button is another real outside-settings click target.
    if width<700:
        driver.find_element('id','side-label-open').click()
    else:
        driver.find_element('css selector','.quiz-title').click()
    assert driver.find_element('id','quiz-settings-panel').get_property('hidden')


def run(output):
    reports = []
    with tempfile.TemporaryDirectory(prefix='webquiz-interface-') as temporary:
        directory = Path(temporary);public=directory/'public';public.mkdir()
        build(directory,public,'button',INPUT+CHOICE)
        build(directory,public,'alternatives',INPUT.replace('</question>','<alternative><text>geometry</text></alternative></question>'))
        build(directory,public,'plain',INPUT,theme_menu='false')
        build(directory,public,'reader',INPUT+CHOICE)
        build(directory,public,'reader-author',INPUT,layout='reading')
        build(directory,public,'review',INPUT*2)
        build(directory,public,'review-hidden',INPUT*2,show_progress='false')
        build(directory,public,'review-french',INPUT*2,language='french')
        build(directory,public,'review-shuffled',INPUT*3,shuffle_questions='true')
        build(directory,public,'review-none','''<question><text>Select the correct choices.</text><choice type="multiple" columns="1">
            <item correct="false" symbol="a"><text>False statement.</text></item>
            <item correct="false" symbol="b"><text>Another false statement.</text></item>
            </choice></question>'''+INPUT)
        build(directory,public,'header',INPUT)
        build(directory,public,'header-arabic',INPUT,language='arabic')
        build(directory,public,'header-french',INPUT,language='french')
        build(directory,public,'change',INPUT,check_on='change')
        build(directory,public,'long',INPUT*80)
        build(directory,public,'drawer',INPUT+CHOICE,menu_style='drawer',layout='reading',show_progress='false')
        build(directory,public,'timed',INPUT+CHOICE,time_limit='5')
        build(directory,public,'submit',INPUT,submit_button='true',marking_api='/mark')
        html=(public/'button.html').read_text()
        (public/'reader-prepaint.html').write_text((public/'reader.html').read_text().replace(
            'src="/_assets/javascript/webquiz.min.js"','src="/reader-delayed-runtime.js"'))
        for name,old,new in (('slow','/_assets/javascript/webquiz.min.js','/delayed-runtime.js'),
                             ('mathslow','/noop.js','/delayed-math.js'),
                             ('broken','/_assets/javascript/webquiz.min.js','/missing-runtime.js'),
                             ('timeout','/noop.js','/timeout-math.js')):
            marker = 'src="' + old + '"'
            assert html.count(marker) == 1, f'{name}: missing or ambiguous script fixture {old}'
            (public/(name+'.html')).write_text(html.replace(marker, 'src="' + new + '"', 1))
        Handler.gates={path:threading.Event() for path in ('/delayed-runtime.js','/delayed-math.js','/timeout-math.js','/reader-delayed-runtime.js')}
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
                # A rejected storage probe must block assessed starts and warn practice users.
                probe = driver.execute_cdp_cmd('Page.addScriptToEvaluateOnNewDocument', {'source':
                    "for(const k of ['localStorage','sessionStorage'])Object.defineProperty(window,k,{get(){throw new Error('Storage blocked')}})"})
                driver.get(base+'/submit.html');wait_status(driver,'webquiz_failed')
                assert not driver.find_element('css selector','#starting-page input[type=submit]').is_enabled()
                assert 'browser storage' in driver.find_element('css selector','.warning').text
                load('button')
                assert driver.find_element('id','quiz-storage-warning').is_displayed()
                assert driver.find_element('css selector','#Q1Form input[type=text]').is_enabled()
                blocked_baseline=reading_style(driver)
                reader_menu(driver,'text-size-menu').select_by_value('larger')
                reader_menu(driver,'line-spacing-menu').select_by_value('spacious')
                reader_menu(driver,'reading-layout-menu').select_by_value('spacious')
                assert abs(reading_style(driver)['rootFont']-blocked_baseline['rootFont']*1.5)<0.1
                assert abs(reading_style(driver)['lineHeight']-2)<0.01
                for control in ('text-size-menu','line-spacing-menu','reading-layout-menu'):
                    reader_menu(driver,control).select_by_value('')
                driver.execute_cdp_cmd('Page.removeScriptToEvaluateOnNewDocument', {'identifier': probe['identifier']})
                # Readers' colours apply at once, survive a reload and reach other quizzes.
                load('button')
                check_settings_keyboard(driver,output)
                reports.append('Compact settings starts closed, has an accessible gear label and supports Enter, Space, Tab, Escape and outside click')
                background = lambda: driver.execute_script('return getComputedStyle(document.querySelector(".quiz-questions")).backgroundColor')
                menu = lambda: settings_menu(driver)
                own = background()
                menu().select_by_value('dark')
                assert background() == 'rgb(40, 45, 51)'
                driver.refresh();wait_status(driver,'webquiz_initialised')
                assert background() == 'rgb(40, 45, 51)'
                assert menu().first_selected_option.get_attribute('value') == 'dark'
                load('review-french')
                assert background() == 'rgb(40, 45, 51)'
                load('plain')
                assert background() == own and not driver.find_elements('id','theme-menu')
                assert driver.find_element('id','quiz-settings-toggle').get_attribute('aria-expanded')=='false'
                for control in ('text-size-menu','line-spacing-menu','reading-layout-menu'):
                    assert reader_menu(driver,control).first_selected_option.get_attribute('value')==''
                load('button')
                for scheme, contrast, choice, expected in (
                        ('dark','no-preference','auto','rgb(40, 45, 51)'),
                        ('light','no-preference','auto',own),
                        ('light','more','auto','rgb(255, 255, 255)'),
                        ('dark','more','auto','rgb(0, 0, 0)'),
                        ('dark','no-preference','contrast','rgb(0, 0, 0)'),
                        ('light','no-preference','contrast','rgb(255, 255, 255)'),
                        ('dark','more','',own)):
                    driver.execute_cdp_cmd('Emulation.setEmulatedMedia',{'features':[
                        {'name':'prefers-color-scheme','value':scheme},{'name':'prefers-contrast','value':contrast}]})
                    menu().select_by_value(choice)
                    assert background() == expected, (scheme,contrast,choice,background())
                menu().select_by_value('dark')
                driver.execute_cdp_cmd('Emulation.setEmulatedMedia',{'media':'print','features':[]})
                assert background() == 'rgb(255, 255, 255)'
                assert not driver.find_element('id','side-menu').is_displayed()
                assert not driver.find_element('id','quiz-settings').is_displayed()
                driver.execute_cdp_cmd('Emulation.setEmulatedMedia',{'media':'','features':[]})
                menu().select_by_value('')
                assert driver.execute_script("return localStorage.getItem('webquiz-theme')") is None
                reports.append('The colour theme menu applies, remembers and resets each choice')
                check_reader_preferences(driver,base,output)
                reports.append('Reader text size, line spacing and spacious layout update computed styles, persist before runtime/reload/across quizzes, ignore invalid values, and preserve attempts and author layout')
                for name,language in (('button','english'),('header-french','french'),('header-arabic','arabic')):
                    for size in ('default','large'):
                        for width in (1200,375,320):
                            driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride',{
                                'width':width,'height':900,'deviceScaleFactor':1,'mobile':False})
                            load(name)
                            for control,value in (('text-size-menu','larger'),('line-spacing-menu','spacious'),('reading-layout-menu','spacious')):
                                reader_menu(driver,control).select_by_value(value if size=='large' else '')
                            check_settings_geometry(driver,output,name,width,language,size)
                for control in ('text-size-menu','line-spacing-menu','reading-layout-menu'):
                    reader_menu(driver,control).select_by_value('')
                driver.execute_cdp_cmd('Emulation.clearDeviceMetricsOverride',{})
                driver.set_window_size(1200,900)
                # Mobile checks deliberately saved a closed drawer. Restore the
                # desktop fixture before the remaining navigation regressions.
                load('button')
                if not driver.find_element('id','side-menu').is_displayed():
                    driver.find_element('id','side-label-closed').click()
                reports.append('Settings panel stays within desktop and narrow mobile viewports, including translated French and Arabic labels and RTL layout')
                # Start again clears one quiz, asks first, and is out of reach during a timed attempt.
                again = lambda: [b for b in driver.find_elements('id','start-again') if b.is_displayed()]
                def restart(accept=True):
                    page = driver.find_element('css selector','html')
                    again()[0].click()
                    alert = WebDriverWait(driver,5).until(alert_is_present())
                    if not accept: alert.dismiss(); return
                    alert.accept()
                    WebDriverWait(driver,10).until(staleness_of(page));wait_status(driver,'webquiz_initialised')
                load('plain');driver.find_element('css selector','#Q1Form input[type=text]').send_keys('keep')
                load('timed')
                field = lambda: driver.find_element('css selector','#Q1Form input[type=text]')
                field().send_keys('wrong')
                assert not again()
                driver.find_element('css selector','#submit-button input').click()
                WebDriverWait(driver,5).until(alert_is_present()).accept()
                assert not field().is_enabled()
                assert 'quiz-header' in again()[0].find_element('xpath','..').get_attribute('class')
                assert driver.find_element('id','quiz-result').rect['y'] < again()[0].rect['y']
                driver.find_element('css selector','.quiz-header').screenshot(str(output/'start-again-complete.png'))
                restart(accept=False); assert not field().is_enabled()
                restart()
                assert field().is_enabled() and field().get_attribute('value') == '' and not again()
                assert not driver.find_elements('id','quiz-result') and not driver.find_element('id','feedback1').text
                load('change'); assert not again()
                field().send_keys('wrong',Keys.TAB)
                assert again()[0].find_element('xpath','..').get_attribute('id') == 'side-menu'
                driver.find_element('id','side-menu').screenshot(str(output/'start-again-menu.png'))
                restart(); assert field().get_attribute('value') == '' and not again()
                load('plain'); assert field().get_attribute('value') == 'keep'
                reports.append('Start again clears only the current quiz, after confirmation and never while a clock runs')
                load('alternatives')
                driver.find_element('css selector','#Q1Form input[type=text]').send_keys('geometry')
                check()
                assert 'star' in driver.find_element('id','button1').get_attribute('class')
                reports.append('Storage failures block assessed starts and warn practice users; alternative models grade correctly')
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
                assert driver.find_element('id','quiz-progress').text=='Answered 2/2'
                assert driver.find_element('css selector','main#quiz-main')
                driver.save_screenshot(str(output/'desktop.png'))
                reports.append('Drafts survive navigation and publication reload; choice text and links work')
                for name, normal, unanswered, total in (
                        ('review','Next question','Next unanswered question',2),
                        ('review-hidden','Next question','Next unanswered question',2),
                        ('review-french','Question suivante','Question suivante sans réponse',2),
                        ('review-shuffled','Next question','Next unanswered question',3)):
                    load(name)
                    def next_control():
                        return next(b for b in driver.find_elements('css selector','[data-webquiz-next]') if b.is_displayed())
                    def current_display():
                        return int(driver.execute_script("return document.querySelector('.buttons [aria-current=step]').id.slice(6)"))
                    assert next_control().get_attribute('value')==unanswered,name
                    for displayed in range(1,total+1):
                        driver.find_element('id','button'+str(displayed)).click()
                        field=next(f for f in driver.find_elements('css selector','.question input[type=text]') if f.is_displayed())
                        field.send_keys('algebra')
                        # Grade every response so review must include correct questions.
                        next(b for b in driver.find_elements('css selector','.question input[name=answer]') if b.is_displayed()).click()
                    assert all(b.get_attribute('value')==normal and b.get_attribute('title')==normal
                               for b in driver.find_elements('css selector','[data-webquiz-next]')),name
                    driver.refresh();wait_status(driver,'webquiz_initialised')
                    assert next_control().get_attribute('value')==normal,name
                    for _ in range(total):
                        before=current_display();next_control().click()
                        assert current_display()==before%total+1,name
                    driver.find_element('id','button1').click()
                    field=next(f for f in driver.find_elements('css selector','.question input[type=text]') if f.is_displayed())
                    field.send_keys(Keys.COMMAND if sys.platform=='darwin' else Keys.CONTROL,'a');field.send_keys(Keys.BACKSPACE)
                    assert next_control().get_attribute('value')==unanswered,name
                    driver.find_element('id','button2').click()
                    next_control().click()
                    assert current_display()==1,name
                    if name=='review-hidden':assert not driver.find_element('id','quiz-progress').is_displayed()
                load('review-none')
                check()
                assert driver.find_element('id','quiz-progress').text=='Answered 1/2'
                driver.find_element('id','button2').click()
                driver.find_element('css selector','#Q2Form input[type=text]').send_keys('algebra')
                driver.find_element('css selector','#Q2Form input[name=answer]').click()
                assert driver.find_element('id','quiz-progress').text=='Answered 2/2'
                assert next_control().get_attribute('value')=='Next question'
                next_control().click()
                assert current_display()==1
                reports.append('Next labels switch in English and French, survive reload, review correct answers in display order, and reset after clearing even with progress hidden')

                load('header')
                driver.find_element('css selector','#Q1Form input[type=text]').send_keys('algebra')
                check()
                assert driver.find_element('id','quiz-progress').text=='Answered 1/1'
                next_button=driver.find_element('css selector','[data-webquiz-next]')
                assert next_button.get_attribute('value')=='Next question'
                next_button.click()
                assert not driver.find_elements('css selector','#quiz-notice:not([hidden])')
                def header_geometry():
                    return driver.execute_script("""
                    const title=document.querySelector('.quiz-title'), p=document.getElementById('quiz-progress');
                    const box=document.querySelector('.quiz-heading').getBoundingClientRect();
                    const t=title.getBoundingClientRect(), r=p.getBoundingClientRect(), style=getComputedStyle(p);
                    return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,
                        titleLeft:t.left,titleRight:t.right,titleTop:t.top,titleBottom:t.bottom,
                        boxLeft:box.left,boxRight:box.right,fontWeight:style.fontWeight,
                        fontFamily:style.fontFamily,bodyFont:getComputedStyle(document.body).fontFamily,
                        fontSize:style.fontSize,bodySize:getComputedStyle(document.body).fontSize,
                        align:style.textAlign,overflow:document.documentElement.scrollWidth>innerWidth+1};
                    """)
                for width in (1200,700,375,320):
                    driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride',{
                        'width':width,'height':900,'deviceScaleFactor':1,'mobile':False})
                    geometry=header_geometry()
                    assert not geometry['overflow'],geometry
                    assert abs(geometry['right']-geometry['boxRight'])<1.1,geometry
                    assert geometry['fontWeight']=='400' and geometry['align']=='end',geometry
                    assert geometry['fontFamily']==geometry['bodyFont'],geometry
                    assert geometry['fontSize']==geometry['bodySize'],geometry
                    if width==1200:
                        assert geometry['top']<geometry['titleBottom'],geometry
                        assert geometry['titleRight']+8<=geometry['left'],geometry
                        driver.find_element('css selector','.quiz-header').screenshot(str(output/'header-desktop.png'))
                    else:
                        assert geometry['top']>=geometry['titleBottom']-1 or geometry['titleRight']+8<=geometry['left'],geometry
                    if width==375:
                        driver.find_element('css selector','.quiz-header').screenshot(str(output/'header-mobile.png'))
                    driver.execute_script("document.querySelector('.quiz-title').textContent='A longer quiz title with mathematics, explanations and several topics'")
                    assert not header_geometry()['overflow']
                    driver.execute_script("document.querySelector('.quiz-title').textContent='Interface regression'")
                driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride',{
                    'width':800,'height':900,'deviceScaleFactor':1,'mobile':False})
                load('header-french')
                geometry=header_geometry()
                assert not geometry['overflow'] and geometry['top']<geometry['titleBottom'],geometry
                driver.find_element('css selector','.quiz-header').screenshot(str(output/'header-french.png'))
                driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride',{
                    'width':320,'height':900,'deviceScaleFactor':1,'mobile':False})
                load('header-arabic')
                geometry=header_geometry()
                assert not geometry['overflow'] and abs(geometry['left']-geometry['boxLeft'])<1.1,geometry
                driver.execute_cdp_cmd('Emulation.clearDeviceMetricsOverride',{})
                driver.set_window_size(1200,900)
                reports.append('Progress shares the desktop title row in normal text, wraps without overlap at 320-700px, and mirrors in Arabic')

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
    from browser_audit_fixes import run as check_audit_fixes
    reports.extend(check_audit_fixes(output/'audit-fixes'))
    return reports


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=Path(tempfile.mkdtemp(prefix='webquiz-interface-output-')))
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    report=run(args.output)
    (args.output/'report.json').write_text(json.dumps(report,indent=2))
    for item in report:print('Passed:',item)

if __name__=='__main__':main()
