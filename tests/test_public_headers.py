#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    WebQuiz | Public distribution source-header regression check
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL),
    version 3 or later. https://www.gnu.org/licenses/

    This file is part of the WebQuiz system.
    <Andrew.Mathas@sydney.edu.au>
------------------------------------------------------------------------------
"""
import importlib.util
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('webquiz_header_distribution', ROOT / 'setup.py')
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


class PublicHeaderTests(unittest.TestCase):
    def test_shipped_sources_keep_identification_and_licence_notices(self):
        source_suffixes = {'.py', '.js', '.css', '.tex', '.cls', '.cfg', '.ini',
                           '.lang', '.dtd', '.bat', '.md', '.1', '.usage',
                           '.settings', '.themes', '.languages'}
        for source, target in build.distribution_files(ROOT):
            if source.suffix not in source_suffixes and source.name not in {
                'README-scripts', 'README-doc', 'README-examples', 'README-www-examples'}:
                continue
            with self.subTest(file=target):
                header = source.read_text(encoding='utf-8')[:2400]
                self.assertRegex(header, r'(?i)webquiz')
                self.assertIn('Copyright', header)
                self.assertIn('GNU General Public License', header)
                self.assertIn('This file is part of the WebQuiz system.', header)

    def test_authored_example_headers_have_one_complete_documentation_range(self):
        for source in sorted((ROOT / 'doc/examples').glob('*.tex')):
            if re.fullmatch(r'pst2pdf-fig-\d+\.tex', source.name):
                continue
            with self.subTest(file=source.name):
                content = source.read_text(encoding='utf-8')
                self.assertEqual(content.count('% WebQuizBodyStart'), 1)
                self.assertEqual(content.count('% WebQuizBodyEnd'), 1)
                first = content.index('% WebQuizBodyStart')
                last = content.index('% WebQuizBodyEnd')
                self.assertLess(first, last)
                self.assertIn('Copyright', content[:first])
                self.assertIn(r'\documentclass', content[first:last])

    def test_windows_header_contains_no_command_metacharacters(self):
        content = (ROOT / 'webquiz/webquiz.bat').read_text()
        header = content.split('\n\n', 1)[0].splitlines()
        self.assertEqual(header[0].lower(), '@echo off')
        self.assertGreater(len(header), 5)
        for line in header[1:]:
            self.assertTrue(line.lower().startswith('rem'), line)
            self.assertNotRegex(line[3:], r'[|&<>^%]')
