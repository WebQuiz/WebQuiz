#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["selenium"]
# ///
# ------------------------------------------------------------------------------
#     WebQuiz | Interactive manual and rendered mathematics browser checks
# ------------------------------------------------------------------------------
#     Copyright (C) Andrew Mathas, University of Sydney
#     Distributed under the GNU General Public License, version 3 or later.
#     This file is part of the WebQuiz system.
#     <Andrew.Mathas@sydney.edu.au>
# ------------------------------------------------------------------------------
"""Check the published manual, including MathJax errors in questions and feedback."""
import argparse
import json
from pathlib import Path
from urllib.parse import urljoin

from browser_encryption import make_driver
from selenium.webdriver.support.ui import WebDriverWait


def check_math(driver):
    error = driver.execute_async_script('''const done=arguments[0];
      if (MathJax.startup?.promise) MathJax.startup.promise.then(() => MathJax.typesetPromise())
        .then(() => done(null)).catch(error => done(String(error)));
      else MathJax.Hub.Queue(() => done(null));''')
    assert error is None, error
    result = driver.execute_script('''
      if (MathJax.startup?.document) {
        const jax=[...MathJax.startup.document.math];
        return {equations:jax.length, failures:[...document.querySelectorAll('mjx-merror')]
          .map(node => ({errors:[node.textContent]}))};
      }
      const jax=MathJax.Hub.getAllJax();const failures=[];
      for(const item of jax) {
        const errors=[];
        const walk=node=>{
          if(!node||typeof node!=='object')return;
          if(node.type==='merror')errors.push(node.toString());
          for(const child of node.data||[])walk(child);
        };
        walk(item.root);
        if(errors.length)failures.push({source:item.originalText,errors});
      }
      return {equations:jax.length,failures};''')
    assert not result['failures'], json.dumps(result['failures'], ensure_ascii=False)
    assert result['equations'] > 0, 'The manual has no rendered equations'
    return result['equations']


def check_list_labels(driver):
    """List punctuation must stay beside the number, including on narrow screens."""
    try:
        for width in (1200, 375):
            driver.set_window_size(width, 900)
            labels = driver.execute_script(r'''return [...document.querySelectorAll(
              'dl.enumerate-enumitem > dt')].slice(0,3).map(element=>{
                const text=element.firstChild, start=text.textContent.search(/\S/);
                const range=document.createRange();
                range.setStart(text,start);
                range.setEnd(text,start+text.textContent.trim().length);
                return {text:text.textContent.trim(),
                  lines:[...new Set([...range.getClientRects()].filter(r=>r.width>0).map(r=>r.top))].length};
              });''')
            assert [label['text'] for label in labels] == ['1.', '2.', '3.'], labels
            assert all(label['lines'] == 1 for label in labels), (width, labels)
    finally:
        driver.set_window_size(1200, 900)


def check_stable_layout(driver):
    """Arrow navigation between tall/short questions must not move the layout."""
    overflow_states = set()
    menu_was_open = driver.find_element('id', 'side-menu').is_displayed()
    try:
        for width in (1200, 1500, 375):
            driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride',
                {'width': width, 'height': 1000, 'deviceScaleFactor': 1, 'mobile': False})
            driver.execute_script('gotoQuestion(1); window.scrollTo(0,0);')
            baseline = None
            for direction in (None, 1, -1, -1):
                if direction is not None:
                    driver.find_elements('css selector', '#arrows button')[
                        1 if direction == 1 else 0].click()
                driver.execute_async_script('const done=arguments[0];'
                    'requestAnimationFrame(()=>requestAnimationFrame(done));')
                layout = driver.execute_script('''return {
                  overflow:document.documentElement.scrollHeight>innerHeight,
                  boxes:['.quiz-page','.quiz-questions','.side-menu'].map(selector=>{
                    const r=document.querySelector(selector).getBoundingClientRect();
                    return [r.x,r.y+scrollY,r.width];
                  })};''')
                if width >= 700:
                    overflow_states.add(layout['overflow'])
                if baseline is None:
                    baseline = layout['boxes']
                else:
                    assert all(abs(a-b)<0.5
                        for box, original in zip(layout['boxes'], baseline)
                        for a,b in zip(box, original)), (width, baseline, layout)
        assert overflow_states == {True, False}, overflow_states
    finally:
        driver.execute_cdp_cmd('Emulation.clearDeviceMetricsOverride', {})
        driver.execute_async_script('const done=arguments[0];'
            'requestAnimationFrame(()=>requestAnimationFrame(done));')
        driver.execute_script('gotoQuestion(-1); window.scrollTo(0,0);')
        if driver.find_element('id', 'side-menu').is_displayed() != menu_was_open:
            driver.find_element('id', 'side-label-closed' if menu_was_open else 'side-label-open').click()


def run(url, output):
    output.mkdir(parents=True, exist_ok=True)
    driver = make_driver()
    checks = 0
    maximum = 0
    try:
        driver.set_window_size(1200, 900)
        driver.set_script_timeout(60)
        driver.get(url)
        WebDriverWait(driver, 45).until(lambda d: d.execute_script(
            'return document.documentElement?.dataset.webquizStatus') == 'webquiz_initialised')
        assert driver.current_url.split('?')[0].endswith('/webquiz-online-manual.html')
        runtime = driver.execute_script("return document.querySelector('#webquiz-runtime').src")
        assert runtime == urljoin(driver.current_url, '_assets/javascript/webquiz.min.js')
        check_list_labels(driver)
        checks += 2
        maximum = check_math(driver)
        checks += 1
        check_stable_layout(driver)
        checks += 3
        # First verify a correct answer, then exercise every choice's feedback.
        driver.find_element('id', 'button1').click()
        driver.find_element('id', 'Q1option2-label').click()
        driver.find_element('css selector', '#Q1Form input[name=answer]').click()
        WebDriverWait(driver, 10).until(lambda d: 'star' in d.find_element('id', 'button1').get_attribute('class'))
        maximum = max(maximum, check_math(driver))
        checks += 1
        for question in (1, 2, 3):
            driver.find_element('id', 'button' + str(question)).click()
            selector = f'#Q{question}Form input[type=radio],#Q{question}Form input[type=checkbox]'
            choices = driver.find_elements('css selector', selector)
            for choice in choices:
                if choice.get_attribute('type') == 'checkbox':
                    for previous in choices:
                        if previous.is_selected():
                            driver.find_element('id', previous.get_attribute('id') + '-label').click()
                driver.find_element('id', choice.get_attribute('id') + '-label').click()
                driver.find_element('css selector', f'#Q{question}Form input[name=answer]').click()
                maximum = max(maximum, check_math(driver))
                checks += 1
        driver.find_element('id', 'button4').click()
        field = driver.find_element('css selector', '#Q4Form input[type=text]')
        for answer, marker in (('9', 'cross'), ('10', 'tick')):
            field.clear()
            field.send_keys(answer)
            driver.find_element('css selector', '#Q4Form input[name=answer]').click()
            WebDriverWait(driver, 10).until(lambda d: marker in d.find_element('id', 'button4').get_attribute('class'))
            maximum = max(maximum, check_math(driver))
            checks += 1
        assert driver.execute_script('return Array.from(document.images).every(i=>i.complete&&i.naturalWidth>0)')
        errors = [item for item in driver.get_log('browser') if item['level'] == 'SEVERE']
        assert not errors, errors
        driver.save_screenshot(str(output / 'manual.png'))
        report = dict(url=driver.current_url, checks=checks, equations=maximum, math_errors=0)
        (output / 'report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print(f'PASS: {checks} question/feedback checks; up to {maximum} rendered equations; no MathJax errors')
        return 0
    except Exception:
        driver.save_screenshot(str(output / 'failure.png'))
        raise
    finally:
        driver.quit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='https://webquiz.github.io/WebQuiz/')
    parser.add_argument('--output', type=Path, default=Path('build/manual-browser'))
    options = parser.parse_args()
    return run(options.url, options.output.resolve())


if __name__ == '__main__':
    raise SystemExit(main())
