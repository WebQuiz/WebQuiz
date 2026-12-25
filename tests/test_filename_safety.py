"""Reject known unsafe compiler/URL basename characters before touching outputs."""
from contextlib import chdir, redirect_stdout
import io
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
import webquiz_makequiz
import webquiz_util
from test_review import settings


class FilenameSafetyTests(unittest.TestCase):
    def test_unsafe_names_are_rejected_before_creating_a_workspace_or_running_tools(self):
        options = SimpleNamespace(run=Mock(), debugging=False)
        configuration = settings()
        metadata = webquiz_util.MetaData(ROOT / 'latex/webquiz.ini')
        with tempfile.TemporaryDirectory() as temporary, chdir(temporary):
            Path('existing.pdf').write_bytes(b'author PDF')
            before = {path: path.read_bytes() for path in Path('.').rglob('*') if path.is_file()}
            for extension in ('.tex', '.xml'):
                for character in ('"', "'", '`', '$', '\\', '{', '}', '?', '#', '%', '<', '>', '|', ':', '&',
                                  ';', '(', ')', '[', ']', '*', '!', '^', '~',
                                  '\n', '\t', '\x00', '\x1f', '\x7f', '\x85'):
                    with self.subTest(extension=extension, character=repr(character)), \
                         patch.object(webquiz_makequiz.MakeWebQuiz, 'build_workspace') as workspace, \
                         redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit):
                        name = 'quiz' + character + 'draft'
                        webquiz_makequiz.MakeWebQuiz(name, name + extension, options, configuration, metadata)
                    self.assertIn('quiz filename contains unsupported characters', output.getvalue())
                    self.assertIn(repr(character), output.getvalue())
                    workspace.assert_not_called()
                    options.run.assert_not_called()
            self.assertEqual(before, {path: path.read_bytes() for path in Path('.').rglob('*') if path.is_file()})

    def test_spaces_unicode_and_normal_punctuation_remain_accepted(self):
        for name in ('quiz', 'quiz with spaces', 'quiz_with_underscores', 'quiz-v6.1',
                     'école de chimie', '日本語', 'αλγεβρα', 'Türkçe sınav'):
            with self.subTest(name=name):
                webquiz_makequiz.validate_quiz_filename(name + '.tex')
                webquiz_makequiz.validate_quiz_filename(name + '.xml')

    def test_cli_rejection_preserves_existing_published_quiz_and_author_sidecars(self):
        for extension in ('.tex', '.xml'):
            for character in ('$', '#', '?', '%', "'", ':', '&', ';', '(', ')', '[', ']', '*', '!', '^', '~'):
                with self.subTest(extension=extension, character=character), \
                     tempfile.TemporaryDirectory(prefix='webquiz-filename-guard-') as temporary:
                    directory = Path(temporary)
                    name = 'quiz' + character + 'draft'
                    (directory / (name + extension)).write_text('not passed to a compiler or XML parser')
                    (directory / (name + '.html')).write_bytes(b'previous working HTML')
                    (directory / (name + '.pdf')).write_bytes(b'author PDF')
                    (directory / (name + '.log')).write_bytes(b'author log')
                    (directory / name).mkdir()
                    (directory / name / ('wq-' + name + '.js')).write_bytes(b'previous working answer data')
                    rc = directory / 'webquizrc'
                    rc.write_text('webquiz-url=/WebQuiz\nlanguage=english\n')
                    before = {str(path.relative_to(directory)): path.read_bytes()
                              for path in directory.rglob('*') if path.is_file()}
                    result = subprocess.run([sys.executable, str(ROOT / 'webquiz/webquiz.py'),
                        '-qq', '--rcfile', str(rc), '--webquiz-layout', 'webquiz_layout', name + extension],
                        cwd=directory, capture_output=True, text=True, timeout=20)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('quiz filename contains unsupported characters', result.stdout + result.stderr)
                    self.assertNotIn('unknown problem', result.stdout + result.stderr)
                    self.assertEqual(before, {str(path.relative_to(directory)): path.read_bytes()
                                             for path in directory.rglob('*') if path.is_file()})
                    self.assertFalse(list(directory.glob('.webquiz-build-*')))


if __name__ == '__main__':
    unittest.main()
