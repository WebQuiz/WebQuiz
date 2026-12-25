# /// script
# requires-python = ">=3.12"
# dependencies = ["selenium"]
# ///
"""WebQuiz | Real browser checks of SCORM packages inside a small test LMS.

Copyright (C) Andrew Mathas, University of Sydney.
Distributed under the GNU General Public License (GPL), version 3 or later.
https://www.gnu.org/licenses/ This file is part of the WebQuiz system.
<Andrew.Mathas@sydney.edu.au>
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import quote
import xml.etree.ElementTree as ElementTree
import zipfile

from browser_encryption import fixture_server, make_driver, wait_status
from selenium.webdriver.support.ui import WebDriverWait

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS = '''<question><text>What is 1+1?</text><answer comparison="string" prompt="true"><text>2</text></answer>
<solutions><text><![CDATA[Count on your fingers.]]></text></solutions></question>
<question><text>Name a colour.</text><answer comparison="string" prompt="true"><text>red</text></answer>
<solutions><text><![CDATA[Red is a colour.]]></text></solutions></question>'''

# A strict SCORM 1.2 API. It checks the call order, the element names and their
# values, and keeps each student's attempt separately from the quiz's own data.
LMS = r'''<!DOCTYPE html><title>Test LMS</title><iframe id="quiz" width="1100" height="850"></iframe><script>
const errors = [], calls = [];
let cmi = null, open = false, student = null, failCommit = false;
const store = () => JSON.parse(sessionStorage.getItem('lms') || '{}');
const readable = {'cmi.core.student_id': () => student, 'cmi.core.student_name': () => 'Noether, ' + student,
    'cmi.core.entry': () => !cmi.committed ? 'ab-initio' : cmi.data['cmi.core.exit'] === 'suspend' ? 'resume' : '',
    'cmi.core.lesson_mode': () => cmi.review ? 'review' : 'normal',
    'cmi.core.lesson_status': () => cmi.data['cmi.core.lesson_status'] ?? 'not attempted',
    'cmi.suspend_data': () => cmi.data['cmi.suspend_data'] ?? ''};
const decimal = v => /^\d+(\.\d+)?$/.test(v) && Number(v) <= 100;
const writable = {'cmi.core.lesson_status': v => ['passed','completed','failed','incomplete','browsed'].includes(v),
    'cmi.core.exit': v => ['time-out','suspend','logout',''].includes(v),
    'cmi.core.session_time': v => /^\d{2,4}:\d{2}:\d{2}(\.\d{1,2})?$/.test(v),
    'cmi.core.score.raw': decimal, 'cmi.core.score.min': decimal, 'cmi.core.score.max': decimal,
    'cmi.suspend_data': v => v.length <= 4096};
const bad = (message, result) => { errors.push(message); return result; };
window.API = {
    LMSInitialize(a) { calls.push('init'); if (open || a !== '') return bad('initialise', 'false'); open = true; return 'true'; },
    LMSGetValue(n) { return open && readable[n] ? readable[n]() : bad('get ' + n, ''); },
    LMSSetValue(n, v) {
        if (!open || typeof v !== 'string' || !writable[n]?.(v)) return bad('set ' + n + '=' + v, 'false');
        if (cmi.review) return bad('write in review ' + n, 'false');
        cmi.data[n] = v; return 'true'; },
    LMSCommit(a) { calls.push('commit'); if (!open || a !== '') return bad('commit', 'false'); if (failCommit) return 'false';
        cmi.committed = true; sessionStorage.setItem('lms', JSON.stringify({...store(), [student]: cmi})); return 'true'; },
    LMSFinish(a) { calls.push('finish'); if (!open || a !== '') return bad('finish', 'false'); open = false; return 'true'; },
    LMSGetLastError: () => '0', LMSGetErrorString: () => '', LMSGetDiagnostic: () => ''};
window.launch = (url, id, review) => { student = id; calls.length = 0; failCommit = false;
    cmi = store()[id] || {data: {}, committed: false}; cmi.review = !!review;
    document.getElementById('quiz').src = url; };
window.leave = () => { document.getElementById('quiz').src = 'about:blank'; };
</script>'''


def package(directory, public, name, **options):
    attributes = {'language': 'english', 'submit_button': 'false', 'feedback': 'true', **options}
    source = directory / (name + '.xml')
    source.write_text('<webquiz ' + ' '.join(f'{k}="{v}"' for k, v in attributes.items()) +
                      '><title>Sums &amp; colours</title>' + QUESTIONS + '</webquiz>')
    (directory/'noop.js').write_text('/* MathJax fixture */')
    settings = directory / 'settings'
    # A configured marking API must be left out of SCORM packages.
    settings.write_text('webquiz-url = /WebQuiz\nmathjax = noop.js\nmarking-api = /mark\n')
    result = subprocess.run([sys.executable, str(ROOT/'webquiz/webquiz.py'), '-qq', '--rcfile', str(settings),
        '--scorm', str(source)], cwd=directory, text=True, capture_output=True, timeout=30,
        env={**os.environ, 'TEXINPUTS': str(ROOT/'latex') + ':', 'PYTHONDONTWRITEBYTECODE': '1'})
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (directory/(name + '.html')).exists(), 'Making a package must not publish the quiz'
    with zipfile.ZipFile(directory/(name + '-scorm.zip')) as archive:
        archive.extractall(public/name)
        manifest = ElementTree.fromstring(archive.read('imsmanifest.xml'))
    resource = next(node for node in manifest.iter() if node.tag.endswith('}resource'))
    assert {node.get('href') for node in resource} | {'imsmanifest.xml'} == {
        quote(str(path.relative_to(public/name))) for path in (public/name).rglob('*') if path.is_file()}
    return '/' + quote(name) + '/' + resource.get('href')


def run(output):
    reports = []
    with tempfile.TemporaryDirectory(prefix='webquiz-scorm-') as temporary:
        directory = Path(temporary)
        public = directory/'public'
        public.mkdir()
        (public/'lms.html').write_text(LMS)
        practice = package(directory, public, 'practice quiz')
        test = package(directory, public, 'test', submit_button='true', time_limit='5')
        with fixture_server(public, ROOT) as server:
            base = f'http://127.0.0.1:{server.server_port}'
            driver = make_driver()
            wait = WebDriverWait(driver, 15)
            try:
                driver.set_window_size(1200, 1000)

                def outside(script, *arguments):
                    driver.switch_to.default_content()
                    return driver.execute_script(script, *arguments)

                def launch(url, student, review=False):
                    outside('launch(...arguments)', url, student, review)
                    driver.switch_to.frame('quiz')
                    wait.until(lambda d: d.execute_script(
                        "return document.documentElement.dataset.webquizStatus==='webquiz_initialised'"))

                def leave():
                    outside('leave()')
                    wait.until(lambda d: 'finish' in outside('return calls'))

                def attempt(student):
                    return outside("return store()[arguments[0]].data", student)

                def inside(*arguments):
                    driver.switch_to.default_content()
                    driver.switch_to.frame('quiz')
                    return driver.find_element(*arguments)

                def answer(q, text):
                    field = inside('css selector', f'#Q{q}Form input[type=text]')
                    driver.execute_script("arguments[0].value=arguments[1];arguments[0].dispatchEvent(new Event('input',{bubbles:true}))", field, text)

                def check(q, text):
                    driver.execute_script('gotoQuestion(arguments[0])', q) if inside('id', 'button1') else None
                    answer(q, text)
                    inside('css selector', f'#Q{q}Form input[name=answer]').click()

                shown = lambda name: inside('id', name).is_displayed()
                driver.get(base + '/lms.html')

                # Practice quiz: marks are reported as each question is checked.
                launch(practice, 'emmy')
                assert not driver.find_elements('css selector', '.breadcrumbs:not([hidden])')
                assert attempt('emmy')['cmi.core.lesson_status'] == 'incomplete'
                assert 'cmi.core.score.raw' not in attempt('emmy')
                check(1, '2')
                assert shown('solution1') and not shown('solution2')
                assert not driver.find_elements('id', 'start-again')
                driver.save_screenshot(str(output/'practice.png'))
                data = attempt('emmy')
                assert (data['cmi.core.score.raw'], data['cmi.core.lesson_status']) == ('50', 'incomplete'), data
                answer(2, 'draft')
                leave()
                assert attempt('emmy')['cmi.core.exit'] == 'suspend'
                # Another computer has no local copy, but the LMS does.
                outside('localStorage.clear()')
                launch(practice, 'emmy')
                assert inside('css selector', '#Q1Form input[type=text]').get_attribute('value') == '2'
                assert inside('css selector', '#Q2Form input[type=text]').get_attribute('value') == 'draft'
                for _ in range(4):
                    check(2, 'triangle')
                assert not shown('solution2'), 'A solution must not give away a mark that is still being recorded'
                data = attempt('emmy')
                assert (data['cmi.core.score.raw'], data['cmi.core.lesson_status']) == ('50', 'completed'), data
                check(2, 'red')
                assert attempt('emmy')['cmi.core.score.raw'] == '100'
                leave()
                reports.append('Practice packages report each mark and resume on another computer')

                # A second student on the same computer starts afresh.
                launch(practice, 'olga')
                assert inside('css selector', '#Q1Form input[type=text]').get_attribute('value') == ''
                outside('failCommit = true')
                check(1, '2')
                assert shown('quiz-submission-error')
                outside('failCommit = false')
                inside('css selector', '#Q1Form input[name=answer]').click()
                assert not shown('quiz-submission-error')
                leave()
                launch(practice, 'emmy', review=True)
                assert inside('css selector', '#Q2Form input[type=text]').get_attribute('value') == 'red'
                check(2, 'blue')
                leave()
                assert attempt('emmy')['cmi.core.score.raw'] == '100'
                reports.append('Students are kept apart, failed saves are reported and reviews change nothing')

                # Timed quiz with a Start page.
                launch(test, 'sofia')
                assert not inside('css selector', '#starting-page label').is_displayed()
                inside('css selector', '#starting-page input[type=submit]').click()
                answer(1, '2')
                answer(2, 'square')
                assert not shown('solution1') and not shown('feedback1')
                assert 'cmi.core.score.raw' not in attempt('sofia')
                driver.switch_to.frame('quiz')
                driver.execute_script('submitQuiz()')
                wait.until(lambda d: attempt('sofia')['cmi.core.lesson_status'] == 'completed')
                assert attempt('sofia')['cmi.core.score.raw'] == '50'
                assert shown('solution1')
                assert not driver.find_elements('id', 'start-again')
                driver.save_screenshot(str(output/'test.png'))
                leave()
                assert attempt('sofia')['cmi.core.exit'] == ''
                reports.append('Timed packages use the LMS name and report one final mark')
                assert outside('return errors') == [], outside('return errors')

                # Opened without an LMS, the quiz works but says that marks are not saved.
                driver.get(base + practice)
                wait_status(driver, 'webquiz_initialised')
                field = driver.find_element('css selector', '#Q1Form input[type=text]')
                field.send_keys('2')
                driver.find_element('css selector', '#Q1Form input[name=answer]').click()
                assert 'star' in driver.find_element('id', 'button1').get_attribute('class')
                assert driver.find_element('id', 'quiz-submission-error').is_displayed()
                reports.append('A package opened outside an LMS explains that marks are not saved')
            finally:
                driver.quit()
    return reports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    report = run(args.output)
    (args.output/'report.json').write_text(json.dumps(report, indent=2))
    for message in report:
        print('Passed:', message)


if __name__ == '__main__':
    main()
