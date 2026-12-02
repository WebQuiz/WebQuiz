# /// script
# requires-python = ">=3.12"
# dependencies = ["selenium"]
# ///
# WebQuiz | Real-browser publication and automatic reload checks
# Copyright (C) Andrew Mathas, University of Sydney.
# Distributed under the GNU General Public License, version 3 or later.
# This file is part of the WebQuiz system.
"""Rebuild an open quiz, then recover stale HTML using the current page itself."""
import argparse
import hashlib
import json
import os
from urllib.parse import urlsplit
from pathlib import Path
import re
import tempfile
import browser_encryption as fixture


class ETagHandler(fixture.EncryptionHandler):
    enabled = True
    validated = 0
    requests = []

    def do_GET(self):
        self.etag = None
        path = Path(self.translate_path(self.path))
        if self.enabled and urlsplit(self.path).path.endswith('.html') and path.is_file():
            self.etag = '"' + hashlib.sha256(path.read_bytes()).hexdigest() + '"'
            type(self).requests.append((self.path,dict(self.headers),self.etag))
            if self.headers.get('If-None-Match') == self.etag:
                if self.headers.get('Sec-Fetch-Dest') == 'empty':
                    type(self).validated += 1
                self.send_response(304)
                self.end_headers()
                return
        super().do_GET()

    def end_headers(self):
        if getattr(self,'etag',None):
            self.send_header('ETag', self.etag)
        super().end_headers()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();root=args.root.resolve();args.output.mkdir(parents=True,exist_ok=True)
    from selenium.webdriver.support.ui import WebDriverWait
    with tempfile.TemporaryDirectory(prefix='webquiz-reload-') as temporary:
        work=Path(temporary);public=work/'public';public.mkdir()
        with fixture.fixture_server(public,root,handler=ETagHandler) as server:
            url=f'http://127.0.0.1:{server.server_port}/quiz.html'
            fixture.build_fixture(root,work/'source',public)
            oldfiles=set((public/'quiz').glob('wq-'+'[0-9a-f]'*64+'.js'))
            driver=fixture.make_driver()
            try:
                fixture.check_positive(driver,url,args.output,'original')
                def wait_for_validation(browser):
                    browser.execute_script("window.dispatchEvent(new Event('focus'))")
                    return ETagHandler.validated > 0
                WebDriverWait(driver,10).until(wait_for_validation)
                print('Passed conditional HTML validation with HTTP 304',flush=True)
                previous_mtime=(public/'quiz.html').stat().st_mtime
                fixture.build_fixture(root,work/'source',public)
                os.utime(public/'quiz.html',(previous_mtime,previous_mtime))
                assert not any(path.exists() for path in oldfiles)
                assert len(list((public/'quiz').glob('wq-'+'[0-9a-f]'*64+'.js')))==1
                assert not (public/'quiz/wq-version.txt').exists()
                version=re.search(r'name="webquiz-data-version" content="([0-9a-f]{64})"',(public/'quiz.html').read_text())[1]
                driver.execute_script("window.dispatchEvent(new Event('focus'))")
                WebDriverWait(driver,10).until(lambda d:'webquiz-version='+version in d.current_url)
                fixture.wait_status(driver,'webquiz_initialised')
                assert driver.execute_script("return document.getElementById('button1').classList.contains('star')")
                driver.save_screenshot(str(args.output/'reloaded.png'))
                print('Passed open-page reload and unchanged-content progress restoration',flush=True)
                stale=(public/'quiz.html').read_text()
                fixture.build_fixture(root,work/'source',public)
                fresh=(public/'quiz.html').read_text()
                assert not (public/'quiz/wq-version.txt').exists()
                version=re.search(r'name="webquiz-data-version" content="([0-9a-f]{64})"',(public/'quiz.html').read_text())[1]
                (public/'quiz.html').write_text(stale)
                driver.get(url+'?case=stale')
                fixture.wait_status(driver,'webquiz_failed')
                assert 'webquiz-version=' not in driver.current_url
                print('Passed stale HTML with missing old data: no reload loop',flush=True)
                (public/'quiz.html').write_text(fresh)
                driver.execute_script("window.dispatchEvent(new Event('focus'))")
                WebDriverWait(driver,10).until(lambda d:'webquiz-version='+version in d.current_url)
                fixture.wait_status(driver,'webquiz_initialised')
                driver.save_screenshot(str(args.output/'recovered.png'))
                print('Passed recovery when matching HTML becomes available',flush=True)
                ETagHandler.enabled=False
                driver.get(url+'?etag=off')
                fixture.wait_status(driver,'webquiz_initialised')
                previous_mtime=(public/'quiz.html').stat().st_mtime
                fixture.build_fixture(root,work/'source',public)
                os.utime(public/'quiz.html',(previous_mtime,previous_mtime))
                version=re.search(r'name="webquiz-data-version" content="([0-9a-f]{64})"',(public/'quiz.html').read_text())[1]
                driver.execute_script("window.dispatchEvent(new Event('focus'))")
                WebDriverWait(driver,10).until(lambda d:'webquiz-version='+version in d.current_url)
                fixture.wait_status(driver,'webquiz_initialised')
                print('Passed same-timestamp updates without ETags',flush=True)
            except Exception:
                (args.output/'http-diagnostics.json').write_text(json.dumps(ETagHandler.requests,indent=2))
                (args.output/'browser-console.json').write_text(json.dumps(driver.get_log('browser'),indent=2))
                raise
            finally:driver.quit()

if __name__=='__main__':main()
