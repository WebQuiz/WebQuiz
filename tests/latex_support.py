#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    WebQuiz | Shared native LaTeX and TeX4ht test helpers
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL),
    version 3 or later. https://www.gnu.org/licenses/

    This file is part of the WebQuiz system.
    <andrew.mathas@gmail.com>
------------------------------------------------------------------------------
"""
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree

from specifications import read_specifications

ROOT = Path(__file__).resolve().parents[1]

def normalise(message):
    return ' '.join(message.split())


def diagnostic_text(message):
    """Compare messages across TeX hard wraps and explicit control-space output."""
    return ''.join(message.replace('\\ ', ' ').split())


def first_tex_error(log):
    """Join TeX-wrapped diagnostic lines, stopping before context/help text."""
    lines = iter(log.splitlines())
    for line in lines:
        if line.startswith('! '):
            parts = [line]
            for continuation in lines:
                if not continuation.strip():
                    break
                parts.append(continuation)
            return normalise(' '.join(parts))
    return ''


class LatexTestCase(unittest.TestCase):
    """Run real tools against the checkout, keeping all generated files temporary."""
    command_timeout = 60
    @classmethod
    def setUpClass(cls):
        missing = [name for name in ('latex', 'pdflatex', 'make4ht', 'kpsewhich')
                   if not shutil.which(name)]
        if missing:
            raise RuntimeError('LaTeX integration tests require ' + ', '.join(missing) +
                               '; install a TeX distribution including TeX4ht/make4ht')

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='webquiz-test-')
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        # Prepend the checkout and retain TeX's normal system search paths.
        # No installed WebQuiz class or personal font cache is modified.
        self.env = dict(os.environ,
                        TEXINPUTS=str(ROOT / 'latex') + os.pathsep + os.environ.get('TEXINPUTS', '') + os.pathsep,
                        TEXMFVAR=str(self.directory / 'texmf-var'),
                        TEXMFCONFIG=str(self.directory / 'texmf-config'),
                        VARTEXFONTS=str(self.directory / 'fonts'),
                        PYTHONDONTWRITEBYTECODE='1')

    def run_command(self, command):
        try:
            return subprocess.run(command, cwd=self.directory, env=self.env, text=True,
                                  errors='replace', capture_output=True, timeout=self.command_timeout)
        except subprocess.TimeoutExpired as error:
            self.fail(f'{command[0]} timed out after {error.timeout} seconds')

    def install_source(self, source):
        shutil.copyfile(source, self.directory / source.name)

    def log(self, name):
        log = self.directory / (name + '.log')
        self.assertTrue(log.is_file(), 'Compiler produced no log')
        return log.read_text(encoding='utf-8', errors='replace')

    def assert_checkout_used(self, name, record=None, html=False):
        record = record or self.directory / (name + '.fls')
        self.assertTrue(record.is_file(), 'Compiler produced no input record')
        inputs = {(self.directory / line[6:]).resolve()
                  for line in record.read_text(errors='replace').splitlines()
                  if line.startswith('INPUT ')}
        required = ('webquiz.cls', 'webquiz-ini.code.tex', 'webquiz.ini')
        if html:
            required += ('webquiz.cfg',)
        for filename in required:
            self.assertIn((ROOT / 'latex' / filename).resolve(), inputs,
                          'Must test the checkout, not the installed WebQuiz package')

    def compile(self, engine, name):
        return self.run_command([engine, '-no-shell-escape', '-interaction=nonstopmode',
                                 '-halt-on-error', '-recorder', name + '.tex'])

    def convert(self, name, draft=True, extra_settings='', retain_xml=False):
        # Override settings that could otherwise select a personal formatter or
        # a different language. Use the real CLI and TeX4ht, without a browser.
        rcfile = self.directory / 'webquizrc'
        rcfile.write_text('language = english\nwebquiz-url = /WebQuiz\n' + extra_settings, encoding='utf-8')
        make4ht_options = ''
        if retain_xml:
            # Enable TeX's input recorder without replacing make4ht's default
            # build sequence. These records prove the native tests use this
            # checkout, including its HTML configuration.
            build_file = self.directory / 'record-inputs.mk4'
            build_file.write_text(
                'settings.latex_par = (settings.latex_par or "") .. " -recorder"\n',
                encoding='utf-8')
            make4ht_options = '--build-file ' + shlex.quote(str(build_file))
        return self.run_command([sys.executable, str(ROOT / 'webquiz/webquiz.py'),
                                 '-qq', *(['-d'] if draft else []), *(['--debugging'] if retain_xml else []), '--latex', '--rcfile', str(rcfile),
                                 '--webquiz-layout', 'webquiz_layout', '--make4ht', make4ht_options, name + '.tex'])


    def write_document(self, name, body, options='', preamble='', title='Fixture'):
        """Write a self-contained quiz around a short native syntax case."""
        source = self.directory / (name + '.tex')
        source.write_text(r'\documentclass[' + options + r']{webquiz}' + '\n' +
                          preamble + '\n' + r'\title{' + title + '}\n' +
                          r'\begin{document}' + '\n' + body + '\n' +
                          r'\end{document}' + '\n', encoding='utf-8')
        return source

    def read_xml(self, name):
        """Read real TeX4ht output retained only inside this test's temporary tree."""
        paths = list(self.directory.glob('.webquiz-build-*/' + name + '.xml'))
        self.assertEqual(len(paths), 1,
                         'Use retain_xml=True and a unique job name for each conversion')
        self.assert_checkout_used(name, record=paths[0].with_suffix('.fls'), html=True)
        return ElementTree.parse(paths[0]).getroot()

    def read_spec(self, name):
        """Decode published quiz data without evaluating JavaScript."""
        source = self.directory / name / ('wq-' + name + '.js')
        self.assertTrue(source.is_file(), 'Conversion did not publish quiz specifications')
        return read_specifications(source)
