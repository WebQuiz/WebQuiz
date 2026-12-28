# /// script
# requires-python = ">=3.12"
# dependencies = ["selenium"]
# ///
"""WebQuiz | Real browser checks for local bundles and watched rebuilds.

Copyright (C) Andrew Mathas, University of Sydney.
Distributed under the GNU General Public License (GPL), version 3 or later.
https://www.gnu.org/licenses/ This file is part of the WebQuiz system.
<andrew.mathas@gmail.com>
"""
import argparse
from contextlib import chdir
import json
import os
from pathlib import Path
import queue
import re
import signal
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
from unittest.mock import patch
import zipfile

from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from browser_encryption import make_driver, wait_status

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'webquiz'),str(ROOT)]
import webquiz_author as author
import webquiz_offline as offline
import webquiz_makequiz as make
import webquiz_layout as layout
import webquiz_util as util
import importlib.util
spec=importlib.util.spec_from_file_location('author_browser_settings',ROOT/'webquiz/webquiz.py')
cli=importlib.util.module_from_spec(spec);spec.loader.exec_module(cli)


def wait_watched_title(driver, expected):
    # A watched save replaces the whole document. Read readiness and title in
    # one browser command, without carrying a WebElement across that reload.
    WebDriverWait(driver, 15).until(lambda browser: browser.execute_script("""
        const title = document.querySelector('.quiz-title');
        return document.documentElement.dataset.webquizStatus === 'webquiz_initialised'
            && title !== null && title.textContent.trim() === arguments[0];
    """, expected))


def run(output, cache=None, watch_only=False):
    output.mkdir(parents=True,exist_ok=True)
    reports=[]
    with tempfile.TemporaryDirectory(prefix='webquiz-author-browser-') as temporary:
        directory=Path(temporary)
        driver=make_driver()
        driver.execute_cdp_cmd('Network.enable',{})
        try:
            if not watch_only:
                source=directory/'local.xml'
                source.write_text('<webquiz><title>Local mathematics</title><question><text><![CDATA['
                    '<math><mfrac><mn>3</mn><mn>4</mn></mfrac></math>]]></text>'
                    '<answer comparison="number" prompt="true"><text>0.75</text></answer></question></webquiz>')
                settings=cli.WebQuizSettings(load_personal=False)
                options=SimpleNamespace(write_web_page=layout.write_web_page,talk=lambda msg:None,debugging=False)
                with chdir(directory):
                    build=make.MakeWebQuiz('local','local.xml',options,settings,util.MetaData(ROOT/'latex/webquiz.ini'))
                    if cache is None:
                        files=author.public_files(build,local_assets=True)
                    else:
                        with patch.object(offline,'cache_directory',return_value=cache):
                            files=author.public_files(build,local_assets=True)
                    bundle=author.write_bundle(build,files)
                with zipfile.ZipFile(bundle) as archive:
                    assert 'local.html' in archive.namelist()
                    assert '__webquiz_assets__/mathjax/mml-chtml.js' in archive.namelist()
                    assert any('mathjax-newcm-font/chtml/woff2/' in name for name in archive.namelist())
                with author.PreviewServer(files,'local.html') as server:
                    worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
                    try:
                        driver.execute_cdp_cmd('Network.enable',{})
                        driver.execute_cdp_cmd('Network.setBlockedURLs',{'urls':['https://*']})
                        driver.get(server.url);wait_status(driver,'webquiz_initialised')
                        driver.find_element(By.CSS_SELECTOR,'#Q1Form input[type=text]').send_keys('0.75')
                        driver.find_element(By.CSS_SELECTOR,'#Q1Form input[name=answer]').click()
                        driver.execute_async_script("const done=arguments[arguments.length-1]; Promise.resolve(window.webQuizWhenIdle?.()).then(()=>done(),e=>done(String(e)));")
                        assert 'star' in driver.find_element(By.ID,'button1').get_attribute('class')
                        WebDriverWait(driver,15).until(lambda d:d.execute_script(
                            "return !!document.querySelector('mjx-container[jax=CHTML],.MathJax_CHTML,.MathJax')"))
                        remote=driver.execute_script("return performance.getEntriesByType('resource').filter(r=>r.name.startsWith('https:')).map(r=>r.name)")
                        assert remote==[],remote
                        driver.save_screenshot(str(output/'local-assets.png'))
                        reports.append('Local bundle renders mathematics and grades numeric answers with HTTPS requests blocked')
                    finally:
                        server.shutdown();worker.join(timeout=3)
            driver.execute_cdp_cmd('Network.setBlockedURLs',{'urls':[]})
            watch=directory/'watched';watch.mkdir()
            source=watch/'quiz.xml'
            def content(title):
                return '<webquiz><title>'+title+'</title><question><text>A colour?</text><answer comparison="string" prompt="true"><text>colour</text></answer></question></webquiz>'
            source.write_text(content('First version'))
            (watch/'noop.js').write_text('/* preview-only MathJax stub */')
            rc=watch/'settings.rc';rc.write_text('marking-api=\nmathjax=noop.js\n')
            harness="import runpy,sys,webbrowser;webbrowser.open=lambda *_:False;sys.path.insert(0,sys.argv[1]);sys.argv=['webquiz',*sys.argv[2:]];runpy.run_path(sys.path[0]+'/webquiz.py',run_name='__main__')"
            process=subprocess.Popen([sys.executable,'-u','-c',harness,str(ROOT/'webquiz'),'--preview','--watch',
                '--rcfile',str(rc),str(source)],cwd=watch,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                text=True,encoding='utf-8',env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','PYTHONUTF8':'1'})
            lines=queue.Queue();transcript=[]
            def collect():
                for line in process.stdout:transcript.append(line);lines.put(line)
            worker=threading.Thread(target=collect,daemon=True);worker.start()
            def wait_line(prefix):
                import time
                until=time.monotonic()+40
                while time.monotonic()<until:
                    try:line=lines.get(timeout=.5)
                    except queue.Empty:continue
                    if line.startswith(prefix):return line
                raise AssertionError('Missing '+prefix+'\n'+''.join(transcript))
            try:
                url=wait_line('Preview: ').strip().removeprefix('Preview: ')
                wait_line('Watching quiz sources')
                driver.get(url);wait_status(driver,'webquiz_initialised')
                for title in ('Saved version','Recovered version'):
                    if title=='Recovered version':
                        source.write_text('<webquiz><broken>')
                        wait_line('Rebuild failed')
                        wait_watched_title(driver,'Saved version')
                    source.write_text(content(title));wait_line('Preview updated.')
                    wait_watched_title(driver,title)
                reports.append('Watched saves rebuild and reload on one URL; invalid edits preserve the previous preview and recover after correction')
                driver.save_screenshot(str(output/'watched-preview.png'))
            finally:
                if os.name=='nt':process.terminate()
                else:process.send_signal(signal.SIGINT)
                try:process.wait(timeout=10)
                except subprocess.TimeoutExpired:process.kill();process.wait()
                worker.join(timeout=3)
                (output/'watch.log').write_text(''.join(transcript),encoding='utf-8')
        finally:driver.quit()
    (output/'results.json').write_text(json.dumps(reports,indent=2),encoding='utf-8')
    for report in reports:print('Passed: '+report)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--asset-cache',type=Path)
    parser.add_argument('--watch-only',action='store_true')
    args=parser.parse_args()
    run(args.output,args.asset_cache,args.watch_only)
