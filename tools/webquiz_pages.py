#!/usr/bin/env python3
# ------------------------------------------------------------------------------
#     WebQuiz | Build the interactive manual for GitHub Pages
# ------------------------------------------------------------------------------
#     Copyright (C) Andrew Mathas, University of Sydney
#
#     Distributed under the GNU General Public License (GPL), version 3 or later.
#                   https://www.gnu.org/licenses/
#     This file is part of the WebQuiz system.
#     <Andrew.Mathas@sydney.edu.au>
# ------------------------------------------------------------------------------
"""Build a fresh static manual with matching assets, without installing WebQuiz."""

import argparse
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import webquiz_build as docs

MANUAL = 'webquiz-online-manual'
MARKER = '.webquiz-pages'


class Resources(HTMLParser):
    """Collect resources needed to display the manual, rather than outgoing links."""

    def __init__(self):
        super().__init__()
        self.urls = []
        self.math_stack = []

    def handle_starttag(self, tag, attributes):
        if tag == 'math' or self.math_stack:
            self.math_stack.append(tag)
        values = dict(attributes)
        if tag in ('script', 'img', 'source') and values.get('src'):
            self.urls.append(values['src'])
        if tag == 'link' and values.get('rel') in ('stylesheet', 'icon'):
            self.urls.append(values['href'])

    def handle_endtag(self, tag):
        if tag in self.math_stack:
            while self.math_stack.pop() != tag:
                pass

    def handle_startendtag(self, tag, attributes):
        self.handle_starttag(tag, attributes)
        self.handle_endtag(tag)

    def handle_data(self, text):
        tokens = {'mi', 'mn', 'mo', 'mtext', 'ms', 'annotation', 'annotation-xml', 'csymbol'}
        if self.math_stack and self.math_stack[-1] not in tokens and text.strip():
            raise ValueError('Invalid MathML text outside a token element: ' + text.strip()[:80])


def validate_site(site):
    """Catch missing resources, development URLs and accidentally copied sources."""
    site = Path(site).resolve()
    page = site / (MANUAL + '.html')
    text = page.read_text(encoding='utf-8')
    parser = Resources()
    parser.feed(text)
    for url in parser.urls:
        parts = urlsplit(url)
        if parts.scheme == 'data':
            continue
        if parts.netloc:
            if parts.scheme != 'https' or parts.hostname in ('localhost', '127.0.0.1', '::1'):
                raise ValueError('Non-public resource URL: ' + url)
            continue
        resource = (site / unquote(parts.path)).resolve()
        if parts.path.startswith('/') or not resource.is_relative_to(site) or not resource.is_file():
            raise ValueError('Missing or non-portable resource: ' + url)
    version = re.search(r'name="webquiz-data-version" content="([a-f0-9]{64})"', text)
    if not version or not (site / MANUAL / ('wq-' + version[1] + '.js')).is_file():
        raise ValueError('The manual is missing its matching encrypted quiz data')
    allowed = {'.html', '.js', '.css', '.svg', '.png', '.jpg', '.jpeg', '.gif',
               '.webp', '.ico', '.woff', '.woff2', '.ttf', '.eot', '.map'}
    for path in site.rglob('*'):
        if path.is_symlink() or (path.is_file() and path.suffix not in allowed
                                 and path.name not in (MARKER, '.nojekyll')):
            raise ValueError('Unexpected file in Pages output: ' + str(path.relative_to(site)))


def build_site(root=ROOT, output=None, *, verbose=False):
    root = Path(root).resolve()
    output = Path(output or root / 'build/pages').resolve()
    # Rebuild only directories belonging to this tool, never arbitrary source trees.
    if output == root or root.is_relative_to(output):
        raise ValueError('The Pages output must not replace the source checkout')
    if output.exists() and (not output.is_dir() or not (output / MARKER).is_file()):
        raise ValueError('Output already exists and is not a WebQuiz Pages build: ' + str(output))
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.webquiz-pages-', dir=output.parent) as temporary:
        work = Path(temporary)
        site = work / 'site'
        site.mkdir()
        shutil.copyfile(root / 'doc' / (MANUAL + '.tex'), work / (MANUAL + '.tex'))
        settings = docs.default_settings(root)
        settings.update({'webquiz-url': './_assets', 'webquiz-layout': 'webquiz_layout',
                         'webquiz-www': '', 'web-directory': '', 'api-directory': str(work / 'private'),
                         'marking-api': '', 'marking-mode': 'store', 'submit-button': False,
                         'time-limit': 0, 'store': 'session', 'make4ht': '', 'language': 'english'})
        rcfile = work / 'manual.webquizrc'
        rcfile.write_text('\n'.join(f'{key} = {value}' for key, value in settings.items()) + '\n',
                          encoding='utf-8')
        # Capture compiler output instead of suppressing it: on failure the
        # Actions log must explain the TeX error, not just its exit status.
        command = [sys.executable, str(root / 'webquiz/webquiz.py'), '--latex',
                   '--rcfile', str(rcfile), '--webquiz-url', './_assets',
                   '--webquiz-layout', 'webquiz_layout', '--make4ht', '',
                   '--web-directory', str(site), MANUAL + '.tex']
        try:
            result = subprocess.run(command, cwd=work, env=docs.build_environment(root), check=True,
                                    capture_output=True, text=True, errors='replace', timeout=600)
            if verbose:
                print(result.stdout + result.stderr, flush=True)
        except subprocess.CalledProcessError as error:
            raise RuntimeError('Manual conversion failed:\n' +
                               (error.stdout + error.stderr)[-9000:]) from error
        except subprocess.TimeoutExpired as error:
            raise RuntimeError('Manual conversion exceeded ten minutes') from error
        assets = site / '_assets'
        (assets / 'javascript').mkdir(parents=True)
        (assets / 'css').mkdir()
        for filename in ('webquiz.js', 'webquiz.min.js', 'webquiz.min.js.map'):
            shutil.copyfile(root / 'javascript' / filename, assets / 'javascript' / filename)
        for style in (root / 'css').glob('webquiz-*.css'):
            shutil.copyfile(style, assets / 'css' / style.name)
        index = site / 'quizindex.js'
        if not index.exists():
            index.write_text('WQ.quizIndex = [];\n', encoding='utf-8')
        (site / 'index.html').write_text(
            '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">\n'
            '<title>WebQuiz manual</title>\n'
            '<link rel="icon" href="data:,">\n'
            '<meta http-equiv="refresh" content="0;url=' + MANUAL + '.html">\n'
            '</head><body><a href="' + MANUAL + '.html">WebQuiz online manual</a>'
            '</body></html>\n', encoding='utf-8')
        (site / '.nojekyll').touch()
        (site / MARKER).write_text(json.dumps({'version': docs.metadata(root)['version']}) + '\n',
                                  encoding='utf-8')
        validate_site(site)
        # Publish only a complete build; preserve the last good output on failure.
        previous = work / 'previous'
        if output.exists():
            os.replace(output, previous)
        try:
            os.replace(site, output)
        except OSError:
            if previous.exists():
                os.replace(previous, output)
            raise
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='static site directory (default: build/pages)')
    parser.add_argument('--verbose', action='store_true', help='show TeX4ht conversion diagnostics')
    options = parser.parse_args(argv)
    print('Building the interactive manual; TeX4ht may take a few minutes…', flush=True)
    try:
        output = build_site(output=options.output, verbose=options.verbose)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, str(error) + '\n')
    print('Pages site ready: ' + str(output))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
