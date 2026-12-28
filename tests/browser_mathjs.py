#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["selenium"]
# ///
"""WebQuiz | Real-library numerical grading against the pinned offline mathjs.

Copyright (C) Andrew Mathas, University of Sydney.
Distributed under the GNU General Public License (GPL), version 3 or later.
https://www.gnu.org/licenses/ This file is part of the WebQuiz system.
<andrew.mathas@gmail.com>
"""
import argparse
from contextlib import chdir, nullcontext
import importlib.util
import json
import re
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
from unittest.mock import patch
from xml.sax.saxutils import escape

from selenium.webdriver.support.ui import WebDriverWait
from browser_encryption import make_driver

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
import webquiz_author as author
import webquiz_layout as layout
import webquiz_makequiz as make
import webquiz_offline as offline
import webquiz_util as util
from webquiz_config import MATHJS_VERSION

spec = importlib.util.spec_from_file_location('numeric_browser_settings', ROOT / 'webquiz/webquiz.py')
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)

# Each case owns a question, preserving the actual first-attempt grade behavior.
CASES = [
    ('number', '0.1+0.2', '0.3', True),
    ('number', '1/3', '1/3', True),
    ('number', '2', '1+1', False),
    ('number', '1.4142135623730951', '1.4142135623730951', True),
    ('number', '0', '1e-20', True),
    ('number', '1e-20', '0', False),
    ('significant', '0.30', '0.30', True),
    ('significant', '0.30', '0.3', True),
    ('significant', '0.30', '0.31', False),
    ('significant', '0.30', '3.0e-1', True),
    ('significant', '0.30', '0.3004', True),
    ('complex', '2+3i', '2+3i', True),
    ('complex', '2+3i', '2+4i', False),
    ('complex', '-2-3i', '-2-3i', True),
    ('expression', 'pi/2', 'acos(0)', True),
    ('expression', '8', '2^3', True),
    ('expression', '120', '5!', True),
    ('expression', '6', 'sum([1,2,3])', True),
    ('expression', '-2', 'det([1,2;3,4])', True),
    ('expression', '2', 'config({number: "BigNumber"})', False),
    ('expression', '2', '1+1', True),
    ('expression', '2', '1' * 2049, False),
    ('expression', '2', '3', False),
]


DETERMINISTIC_WORKER = b'''let queued=Promise.resolve();self.onmessage=({data:r})=>{
 if(r.type==='init'){postMessage({id:r.id,ok:true,version:'fixture'});return;}
 if(r.answer==='stall')return;
 if(r.answer==='queued'){queued=queued.then(()=>new Promise(resolve=>setTimeout(()=>{postMessage({id:r.id,ok:true,correct:true});resolve();},900)));return;}
 const reply=()=>postMessage({id:r.id,ok:true,correct:r.answer==='2'});
 if(r.answer==='delayed-wrong')setTimeout(reply,300);else reply();
};'''


def check_worker_lifecycle(driver, base):
    # An idle worker withholding a reply tests the deadline without heavy work.
    instrument = driver.execute_cdp_cmd('Page.addScriptToEvaluateOnNewDocument', {'source': '''
        const NativeWorker=window.Worker;
        window.workerTerminations=0;window.workerJobs=0;window.workerHeartbeat=0;
        setInterval(()=>workerHeartbeat++,50);
        window.Worker=class extends NativeWorker {
            postMessage(data,...args){if(data.type==='grade')workerJobs++;return super.postMessage(data,...args);}
            terminate(){workerTerminations++;return super.terminate();}
        };
    '''})
    def idle():
        assert driver.execute_async_script('''const done=arguments[arguments.length-1];
            webQuizWhenIdle().then(()=>done(true),error=>done(String(error)));''') is True
    def set_answer(value):
        driver.execute_script('''const f=document.forms.Q1Form.elements.response;
            f.value=arguments[0];f.dispatchEvent(new Event('input',{bubbles:true}));''',value)
    def state():
        return driver.execute_script('''const c=document.getElementById('button1').classList;
            return {right:c.contains('star')||c.contains('tick'),wrong:c.contains('cross'),
                    editable:!document.forms.Q1Form.elements.response.disabled};''')
    try:
        driver.get(base+'deterministic.html')
        WebDriverWait(driver,15).until(lambda d:d.execute_script("return document.documentElement.dataset.webquizStatus==='webquiz_initialised'"))
        set_answer('stall');driver.execute_script('checkAnswer(1)')
        WebDriverWait(driver,8).until(lambda d:d.execute_script("return !!document.getElementById('quiz-grading-warning')"))
        idle()
        assert state()==dict(right=False,wrong=False,editable=True),state()
        assert driver.execute_script('return workerTerminations>=1&&workerHeartbeat>=5')
        set_answer('2');driver.execute_script('checkAnswer(1)');idle()
        assert state()['right'] and state()['editable']
        driver.get(base+'deterministic-stale.html')
        WebDriverWait(driver,15).until(lambda d:d.execute_script("return document.documentElement.dataset.webquizStatus==='webquiz_initialised'"))
        set_answer('delayed-wrong');driver.execute_script('checkAnswer(1)');set_answer('2');idle()
        assert state()==dict(right=False,wrong=False,editable=True),state()
        before=driver.execute_script('return workerJobs')
        driver.execute_script('checkAnswer(1);checkAnswer(1)');idle()
        assert driver.execute_script('return workerJobs')==before+1
        assert state()['right']
        driver.get(base+'deterministic-queue.html')
        WebDriverWait(driver,15).until(lambda d:d.execute_script("return document.documentElement.dataset.webquizStatus==='webquiz_initialised'"))
        queued=driver.execute_async_script("""const done=arguments[arguments.length-1],started=performance.now();
            for(let q=1;q<=2;q++){gotoQuestion(q);const f=document.forms['Q'+q+'Form'].elements.response;
                f.value='queued';f.dispatchEvent(new Event('input',{bubbles:true}));checkAnswer(q);}
            webQuizWhenIdle().then(()=>done({elapsed:performance.now()-started,
                right:[1,2].every(q=>document.getElementById('button'+q).classList.contains('star')),
                terminated:workerTerminations,jobs:workerJobs}));""")
        assert queued['right'] and queued['terminated']==0 and queued['jobs']==2 and queued['elapsed']>=1600,queued
    finally:
        driver.execute_cdp_cmd('Page.removeScriptToEvaluateOnNewDocument',{'identifier':instrument['identifier']})
    return ['nonresponsive worker terminated; UI remains responsive and editable; retry recovers',
            'edited answer ignores stale reply; duplicate checks share one job; idle drains marking',
            'two queued slow jobs each receive their own evaluation deadline']


def check_moved_and_scorm(driver, base):
    def ready():
        WebDriverWait(driver,30).until(lambda d:d.execute_script("return document.documentElement.dataset.webquizStatus==='webquiz_initialised'"))
    def grade_first():
        result=driver.execute_async_script('''const done=arguments[arguments.length-1];
            gotoQuestion(1);const field=document.forms.Q1Form.elements.response;
            field.value='0.3';field.dispatchEvent(new Event('input',{bubbles:true}));
            Promise.resolve(checkAnswer(1)).then(()=>webQuizWhenIdle()).then(()=>done({
                right:document.getElementById('button1').classList.contains('star'),
                version:document.getElementById('webquiz-mathjs').dataset.webquizMathVersion,
                worker:new URL(document.querySelector('meta[name="webquiz-math-worker"]').content,document.baseURI).pathname
            })).catch(error=>done({error:String(error)}));''')
        assert result.get('right') and result.get('version')==MATHJS_VERSION,result
        return result
    driver.get(base+'moved/course/numerical.html');ready()
    moved=grade_first()
    assert '/moved/course/numerical/' in moved['worker'],moved
    injection=driver.execute_cdp_cmd('Page.addScriptToEvaluateOnNewDocument',{'source': '''
        window.scormValues={};window.scormCommits=0;
        window.API={LMSInitialize:()=> 'true',LMSFinish:()=> 'true',
            LMSGetValue:key=>({'cmi.core.student_id':'numeric-worker',
                'cmi.core.student_name':'Numeric learner','cmi.core.entry':'ab-initio',
                'cmi.core.lesson_mode':'normal'}[key]||scormValues[key]||''),
            LMSSetValue:(key,value)=>{scormValues[key]=String(value);return 'true';},
            LMSCommit:()=>{scormCommits++;return 'true';}};
    '''})
    try:
        driver.get(base+'scorm/numerical.html');ready()
        assert driver.execute_script("return !!document.querySelector('meta[name=webquiz-scorm]')")
        scorm=grade_first()
        assert '/scorm/numerical/' in scorm['worker'],scorm
        score=driver.execute_script("return {raw:scormValues['cmi.core.score.raw'],commits:scormCommits}")
        assert float(score['raw'])==round(10000/len(CASES))/100 and score['commits']>=2,score
    finally:
        driver.execute_cdp_cmd('Page.removeScriptToEvaluateOnNewDocument',{'identifier':injection['identifier']})
    return ['content-addressed worker and offline library grade after moving the entire quiz path',
            'numeric SCORM package loads its worker/library and commits the numerical mark to LMS']


def run(output=None, cache=None):
    with tempfile.TemporaryDirectory(prefix='webquiz-mathjs-browser-') as temporary:
        directory = Path(temporary)
        output = Path(output).resolve() if output else directory / 'report'
        output.mkdir(parents=True, exist_ok=True)
        questions = ''.join(
            '<question><text>Numerical comparison ' + str(index) + '</text>'
            '<answer comparison="' + kind + '" prompt="true"><text>' + escape(model) +
            '</text></answer></question>'
            for index, (kind, model, _, _) in enumerate(CASES, 1))
        (directory / 'numerical.xml').write_text(
            '<webquiz language="english" submit_button="false" feedback="true">'
            '<title>Numerical library regression</title>' + questions + '</webquiz>', encoding='utf-8')
        settings = cli.WebQuizSettings(load_personal=False)
        options = SimpleNamespace(write_web_page=layout.write_web_page,
                                  talk=lambda message: None, debugging=False)
        with chdir(directory):
            build = make.MakeWebQuiz('numerical', 'numerical.xml', options, settings,
                                    util.MetaData(ROOT / 'latex/webquiz.ini'))
            context = patch.object(offline, 'cache_directory', return_value=Path(cache)) if cache else nullcontext()
            with context:
                files = author.public_files(build, local_assets=True)
                scorm_files = author.scorm_files(build, local_assets=True)
        assert '__webquiz_assets__/mathjs/math.min.js' in files
        original_files=dict(files)
        files.update({'moved/course/'+name:data for name,data in original_files.items()})
        files.update({'scorm/'+name:data for name,data in scorm_files.items()})
        page=files['numerical.html'].decode('utf-8')
        assert 'name="webquiz-math-worker"' in page
        controlled=re.sub(r'(<meta name="webquiz-math-worker" content=")[^"]+',r'\1test-math-worker.js',page)
        files['deterministic.html']=controlled.encode('utf-8')
        files['deterministic-stale.html']=controlled.encode('utf-8')
        files['deterministic-queue.html']=controlled.encode('utf-8')
        files['test-math-worker.js']=DETERMINISTIC_WORKER
        rows = []
        worker_checks = []
        integration_checks = []
        driver = make_driver()
        driver.set_script_timeout(20)
        try:
            driver.execute_cdp_cmd('Network.setBlockedURLs', {'urls': ['https://*']})
            with author.PreviewServer(files, 'numerical.html') as server:
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    driver.get(server.url)
                    WebDriverWait(driver, 30).until(lambda browser: browser.execute_script(
                        "return document.documentElement.dataset.webquizStatus === 'webquiz_initialised'"))
                    version = driver.execute_script("return document.getElementById('webquiz-mathjs').dataset.webquizMathVersion")
                    assert driver.execute_script('return typeof window.math') == 'undefined'
                    assert version == MATHJS_VERSION, (version, MATHJS_VERSION)
                    for index, (kind, model, response, expected) in enumerate(CASES, 1):
                        result = driver.execute_async_script('''
                            const [number, response] = arguments;
                            gotoQuestion(number);
                            const field = document.forms['Q' + number + 'Form'].elements.response;
                            field.value = response;
                            field.dispatchEvent(new Event('input', {bubbles:true}));
                            const done = arguments[arguments.length - 1];
                            Promise.resolve(checkAnswer(number)).then(() => webQuizWhenIdle()).then(() => {
                                const classes = document.getElementById('button' + number).classList;
                                done({correct:classes.contains('star') || classes.contains('tick'),
                                      incorrect:classes.contains('cross')});
                            }).catch(error => done({error:String(error)}));
                        ''', index, response)
                        assert result['correct'] is expected and result['incorrect'] is not expected, (index, kind, model, response, result)
                        rows.append(dict(comparison=kind, model=model, response=response,
                                         expected=expected, passed=True))
                    remote = driver.execute_script("return performance.getEntriesByType('resource').filter(r=>r.name.startsWith('https:')).map(r=>r.name)")
                    assert remote == [], remote
                    driver.save_screenshot(str(output / 'numeric-grading.png'))
                    base=server.url.rsplit('/',1)[0]+'/'
                    integration_checks=check_moved_and_scorm(driver,base)
                    worker_checks=check_worker_lifecycle(driver,base)
                finally:
                    server.shutdown()
                    worker.join(timeout=3)
        finally:
            driver.quit()
            (output / 'report.json').write_text(json.dumps(
                dict(mathjs=MATHJS_VERSION, results=rows, worker_checks=worker_checks, integration_checks=integration_checks), ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'All {len(CASES)} numerical grading checks passed with mathjs {MATHJS_VERSION}; offline assets only.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--asset-cache', type=Path)
    args = parser.parse_args(argv)
    run(args.output, args.asset_cache)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
