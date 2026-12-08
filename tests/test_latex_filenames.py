#!/usr/bin/env python3
r"""
------------------------------------------------------------------------------
    WebQuiz | Native tests for source filenames containing spaces
------------------------------------------------------------------------------
    Copyright (C) Andrew Mathas, University of Sydney

    Distributed under the terms of the GNU General Public License (GPL),
    version 3 or later. https://www.gnu.org/licenses/

    This file is part of the WebQuiz system.
    <Andrew.Mathas@sydney.edu.au>
------------------------------------------------------------------------------
"""
import base64
import re
import shutil
import unittest

from latex_support import LatexTestCase


class LatexFilenameTests(LatexTestCase):
    def test_spaced_job_compiler_failure_preserves_the_previous_quiz(self):
        name = 'quiz with spaces'
        source = self.write_document(name,
            r'\begin{question}Original question.\answer{yes}\end{question}')
        result = self.convert(name)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        page = self.directory / (name + '.html')
        data = self.directory / name / ('wq-' + name + '.js')
        old_page, old_data = page.read_bytes(), data.read_bytes()
        source.write_text(source.read_text().replace('Original question.', r'\undefinedReviewCommand'))
        result = self.convert(name)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Undefined control sequence', result.stdout + result.stderr)
        self.assertNotIn('problem staging', result.stdout + result.stderr)
        self.assertEqual(page.read_bytes(), old_page)
        self.assertEqual(data.read_bytes(), old_data)
        self.assertFalse(list(self.directory.glob('.webquiz-build-*')))

    def test_space_in_basename_and_directory_preserves_inputs_and_public_names(self):
        self.directory = self.directory / 'source directory with spaces'
        self.directory.mkdir()
        name = 'quiz with spaces'
        self.write_document(name,
            r'''\begin{question}Question \input{shared.tex}
            \includegraphics[width=1cm]{diagram.png}
            \answer{yes}\end{question}''',
            preamble=r'\usepackage{graphicx}')
        (self.directory / 'shared.tex').write_text('from a shared input.')
        # A fixed 32x16 raster input, independent of generated manual captures.
        # Keep this native test usable immediately after a clean Git checkout.
        (self.directory / 'diagram.png').write_bytes(base64.b64decode(
            'iVBORw0KGgoAAAANSUhEUgAAACAAAAAQCAIAAAD4YuoOAAAAH0lEQVR4nGNgIBH8'
            'JxGQav6oBaMWjFowasGoBQNiAQC5uf0fdqyDMwAAAABJRU5ErkJggg=='))
        original_image = (self.directory / 'diagram.png').read_bytes()
        (self.directory / (name + '.pdf')).write_bytes(b'previous author PDF')
        (self.directory / (name + '.log')).write_bytes(b'previous author log')
        # Debugging keeps the isolated products so their internal/public names
        # can be checked independently. A second normal build also tests cleanup.
        for debugging in (True, False):
            with self.subTest(debugging=debugging):
                result = self.convert(name, retain_xml=debugging)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.read_spec(name)['questions'][1]['answer'], 'yes')
                page = (self.directory / (name + '.html')).read_text()
                self.assertIn('from a shared input.', page)
                image = re.search(r'src="([^"\n]+image-[a-f0-9]+\.png)"', page)
                self.assertIsNotNone(image, page)
                self.assertEqual((self.directory / image[1]).read_bytes(), original_image)
                self.assertTrue((self.directory / name / (name + '.css')).is_file())
                self.assertEqual((self.directory / (name + '.pdf')).read_bytes(), b'previous author PDF')
                self.assertEqual((self.directory / (name + '.log')).read_bytes(), b'previous author log')
                self.assertEqual((self.directory / 'diagram.png').read_bytes(), original_image)
                if debugging:
                    self.assertEqual(len(list(self.directory.glob('.webquiz-build-*/quiz_with_spaces.html'))), 1)
                    self.assertEqual(len(list(self.directory.glob('.webquiz-build-*/' + name + '.xml'))), 1)
                    # Keep the next build's workspace assertion meaningful.
                    for directory in self.directory.glob('.webquiz-build-*'):
                        shutil.rmtree(directory)
                else:
                    self.assertFalse(list(self.directory.glob('.webquiz-build-*')))


if __name__ == '__main__':
    unittest.main()
