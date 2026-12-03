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
    driver.execute_async_script('const done=arguments[0];MathJax.Hub.Queue(()=>done());')
    result = driver.execute_script('''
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
            'return document.documentElement.dataset.webquizStatus') == 'webquiz_initialised')
        assert driver.current_url.split('?')[0].endswith('/webquiz-online-manual.html')
        runtime = driver.execute_script("return document.querySelector('#webquiz-runtime').src")
        assert runtime == urljoin(driver.current_url, '_assets/javascript/webquiz.js')
        maximum = check_math(driver)
        checks += 1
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
