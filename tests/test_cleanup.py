"""TeX conversion must not replace or delete an author's existing sidecars."""
from contextlib import chdir, redirect_stderr, redirect_stdout
import importlib.util
import io
import os
from pathlib import Path
import runpy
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

SPEC = importlib.util.spec_from_file_location('webquiz_cleanup_cli', ROOT / 'webquiz/webquiz.py')
cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cli)


class CleanupTests(unittest.TestCase):
    def run_cli(self, source='quiz.tex', flags=(), convert=None, layout=None, pst2pdf=False):
        modules = {'cleanup_layout': layout} if layout else {}
        load_formatter = webquiz_util.load_formatter
        probe = Mock(return_value=pst2pdf)
        def unit_formatter(name):
            # run_path creates a fresh __main__ namespace. Install the stub
            # after its definitions, before conversion, at the formatter hook.
            # These cleanup fixtures intentionally contain no complete quiz.
            sys.modules['__main__'].preamble_uses_pst2pdf = probe
            return load_formatter(name)
        def converted(*arguments):
            # The CLI now uses the completed build for summaries/export. These
            # fixtures exercise cleanup only and intentionally omit quiz content.
            convert(*arguments)
            return SimpleNamespace()
        with patch.object(webquiz_makequiz, 'MakeWebQuiz', side_effect=converted), \
             patch.object(webquiz_util, 'load_formatter', side_effect=unit_formatter), \
             patch.dict(sys.modules, modules), \
             patch.object(sys, 'argv', ['webquiz', '-qq', '--rcfile', 'settings', *flags, source]), \
             redirect_stdout(io.StringIO()):
            runpy.run_path(str(ROOT / 'webquiz/webquiz.py'), run_name='__main__')

    def test_tex_cleanup_preserves_existing_pdf_and_sidecars_even_if_converter_overwrites_them(self):
        with tempfile.TemporaryDirectory() as directory, chdir(directory):
            Path('quiz.tex').write_text(r'\documentclass{webquiz}')
            Path('settings').write_text('webquiz-url = /assets\nwebquiz-layout = webquiz_layout\n')
            originals = {suffix: ('original ' + suffix).encode() for suffix in
                         (*cli.TEX_CLEANUP_SUFFIXES, 'aux', 'out', 'toc')}
            for suffix, data in originals.items():
                path = Path('quiz.' + suffix)
                path.write_bytes(data)
                path.chmod(0o640)
                os.utime(path, ns=(1_600_000_000_000_000_000, 1_600_000_000_000_000_000))
            def convert(name, source, *args):
                for suffix in originals:
                    Path(name + '.' + suffix).write_bytes(b'generated intermediate')
                Path(name + '.html').write_text('new page')
            self.run_cli(convert=convert)
            for suffix, data in originals.items():
                path = Path('quiz.' + suffix)
                self.assertEqual(path.read_bytes(), data, suffix)
                self.assertEqual(path.stat().st_mtime_ns, 1_600_000_000_000_000_000)
                self.assertEqual(path.stat().st_mode & 0o777, 0o640)
            self.assertEqual(Path('quiz.html').read_text(), 'new page')

    def test_extensionless_tex_input_cleans_only_new_intermediates(self):
        with tempfile.TemporaryDirectory() as directory, chdir(directory):
            Path('quiz.tex').write_text(r'\documentclass{webquiz}')
            Path('settings').write_text('webquiz-url = /assets\nwebquiz-layout = webquiz_layout\n')
            def convert(name, source, *args):
                for suffix in cli.TEX_CLEANUP_SUFFIXES:
                    Path(name + '.' + suffix).write_text('generated')
                Path(name + '.aux').write_text('cross references')
            self.run_cli(source='quiz', convert=convert)
            for suffix in cli.TEX_CLEANUP_SUFFIXES:
                self.assertFalse(Path('quiz.' + suffix).exists(), suffix)
            self.assertEqual(Path('quiz.aux').read_text(), 'cross references')
            self.assertTrue(Path('quiz.tex').exists())

    def test_failed_formatter_restores_previous_pdf_and_log(self):
        with tempfile.TemporaryDirectory() as directory, chdir(directory):
            Path('quiz.tex').write_text(r'\documentclass{webquiz}')
            Path('settings').write_text('webquiz-url = /assets\nwebquiz-layout = webquiz_layout\n')
            Path('quiz.pdf').write_bytes(b'previous PDF')
            Path('quiz.log').write_text('previous log')
            Path('quiz.html').write_text('previous page')
            def broken(quiz):
                raise ValueError('broken formatter')
            def convert(name, source, options, *args):
                Path(name + '.pdf').write_bytes(b'new TeX PDF')
                Path(name + '.log').write_text('new TeX log')
                Path(name + '.html').write_text(options.write_web_page(SimpleNamespace()))
            with self.assertRaises(SystemExit):
                self.run_cli(flags=['--webquiz-layout', 'cleanup_layout'], convert=convert,
                             layout=SimpleNamespace(write_web_page=broken))
            self.assertEqual(Path('quiz.pdf').read_bytes(), b'previous PDF')
            self.assertEqual(Path('quiz.log').read_text(), 'previous log')
            self.assertEqual(Path('quiz.html').read_text(), 'previous page')

    def test_debugging_preserves_previous_pdf_and_retains_new_scratch_files(self):
        with tempfile.TemporaryDirectory() as directory, chdir(directory):
            Path('quiz.tex').write_text(r'\documentclass{webquiz}')
            Path('settings').write_text('webquiz-url = /assets\nwebquiz-layout = webquiz_layout\n')
            Path('quiz.pdf').write_bytes(b'previous PDF')
            def convert(name, source, *args):
                Path(name + '.pdf').write_bytes(b'new PDF')
                Path(name + '.log').write_text('new log')
            self.run_cli(flags=['--debugging'], convert=convert)
            self.assertEqual(Path('quiz.pdf').read_bytes(), b'previous PDF')
            self.assertEqual(Path('quiz.log').read_text(), 'new log')

    @unittest.skipUnless(hasattr(os, 'symlink'), 'symlinks are not supported')
    def test_tex_cannot_overwrite_the_target_of_an_existing_pdf_symlink(self):
        with tempfile.TemporaryDirectory() as directory, chdir(directory):
            Path('original.pdf').write_bytes(b'author PDF')
            Path('quiz.pdf').symlink_to('original.pdf')
            with cli.preserve_tex_intermediates('quiz'):
                Path('quiz.pdf').write_bytes(b'generated PDF')
                self.assertEqual(Path('original.pdf').read_bytes(), b'author PDF')
                self.assertFalse(Path('quiz.pdf').is_symlink())
            self.assertTrue(Path('quiz.pdf').is_symlink())
            self.assertEqual(os.readlink('quiz.pdf'), 'original.pdf')
            self.assertEqual(Path('quiz.pdf').read_bytes(), b'author PDF')

    def test_pst_products_and_existing_nested_directory_survive_normal_cleanup(self):
        with tempfile.TemporaryDirectory() as directory, chdir(directory):
            Path('quiz.tex').write_text(r'\documentclass[pst2pdf]{webquiz}')
            Path('settings').write_text('webquiz-url = /assets\nwebquiz-layout = webquiz_layout\n')
            Path('quiz-pdf.tex').write_text('author source')
            Path('quiz/quiz').mkdir(parents=True)
            Path('quiz/quiz/notes.txt').write_text('author notes')
            original_run = subprocess.run
            def pst_run(command, **kwargs):
                if command[0] != 'pst2pdf':
                    return original_run(command, **kwargs)
                Path('quiz-pdf.tex').write_text('generated source')
                Path('quiz-tmp.tex').write_text('temporary')
                return subprocess.CompletedProcess(command, 0, '', '')
            with patch.object(subprocess, 'run', side_effect=pst_run):
                self.run_cli(convert=lambda *args: None, pst2pdf=True)
            self.assertEqual(Path('quiz-pdf.tex').read_text(), 'author source')
            self.assertFalse(Path('quiz-pdf-fixed.tex').exists())
            self.assertFalse(Path('quiz-tmp.tex').exists())
            self.assertEqual(Path('quiz/quiz/notes.txt').read_text(), 'author notes')

    def test_existing_source_css_is_not_moved_over_the_published_css(self):
        with tempfile.TemporaryDirectory() as directory, chdir(directory):
            Path('quiz.tex').write_text(r'\documentclass{webquiz}')
            Path('settings').write_text('webquiz-url = /assets\nwebquiz-layout = webquiz_layout\n')
            Path('quiz.css').write_text('author source CSS')
            Path('quiz').mkdir()
            def convert(*args):
                Path('quiz/quiz.css').write_text('new published CSS')
            self.run_cli(convert=convert)
            self.assertEqual(Path('quiz.css').read_text(), 'author source CSS')
            self.assertEqual(Path('quiz/quiz.css').read_text(), 'new published CSS')

    def test_failed_build_restores_pst_images_and_removes_only_new_generated_pst_images(self):
        with tempfile.TemporaryDirectory() as directory, chdir(directory):
            Path('quiz').mkdir()
            Path('quiz/quiz-fig-1.svg').write_text('original diagram')
            Path('quiz/author.svg').write_text('unrelated original image')
            with self.assertRaisesRegex(ValueError, 'formatter failed'):
                with cli.preserve_tex_intermediates('quiz'):
                    Path('quiz/quiz-fig-1.svg').write_text('changed diagram')
                    Path('quiz/quiz-fig-2.svg').write_text('new generated diagram')
                    Path('quiz/new-author.svg').write_text('unrelated new image')
                    raise ValueError('formatter failed')
            self.assertEqual(Path('quiz/quiz-fig-1.svg').read_text(), 'original diagram')
            self.assertFalse(Path('quiz/quiz-fig-2.svg').exists())
            self.assertEqual(Path('quiz/author.svg').read_text(), 'unrelated original image')
            self.assertEqual(Path('quiz/new-author.svg').read_text(), 'unrelated new image')
            self.assertFalse(list(Path('.').glob('.webquiz-originals-*')))

    def test_successful_build_keeps_updated_pst_images(self):
        with tempfile.TemporaryDirectory() as directory, chdir(directory):
            Path('quiz').mkdir()
            Path('quiz/quiz-fig-1.svg').write_text('original diagram')
            with cli.preserve_tex_intermediates('quiz'):
                Path('quiz/quiz-fig-1.svg').write_text('changed diagram')
                Path('quiz/quiz-fig-2.svg').write_text('new generated diagram')
            self.assertEqual(Path('quiz/quiz-fig-1.svg').read_text(), 'changed diagram')
            self.assertEqual(Path('quiz/quiz-fig-2.svg').read_text(), 'new generated diagram')
            self.assertFalse(list(Path('.').glob('.webquiz-originals-*')))

    def test_restore_failure_keeps_recovery_copy_and_attempts_other_restores(self):
        for conversion_failed in (False, True):
            with self.subTest(conversion_failed=conversion_failed), \
                 tempfile.TemporaryDirectory() as directory, chdir(directory):
                Path('quiz.log').write_text('original log')
                Path('quiz.pdf').write_bytes(b'original PDF')
                replace = os.replace
                attempts = []
                def restore(source, destination):
                    attempts.append((Path(source), Path(destination)))
                    if Path(destination) == Path('quiz.log'):
                        raise PermissionError('cannot restore log')
                    return replace(source, destination)
                expected = 'conversion failed' if conversion_failed else 'WebQuiz recovery'
                with patch.object(cli.os, 'replace', side_effect=restore), \
                     redirect_stderr(io.StringIO()) as output, \
                     self.assertRaisesRegex(RuntimeError, expected):
                    with cli.preserve_tex_intermediates('quiz'):
                        Path('quiz.log').write_text('new log')
                        Path('quiz.pdf').write_bytes(b'new PDF')
                        if conversion_failed:
                            raise RuntimeError('conversion failed')
                self.assertEqual(Path('quiz.pdf').read_bytes(), b'original PDF')
                self.assertEqual(Path('quiz.log').read_text(), 'new log')
                recovery, = Path('.').glob('.webquiz-originals-*')
                remaining, = recovery.iterdir()
                self.assertEqual(remaining.read_text(), 'original log')
                self.assertIn(str(remaining.absolute()), output.getvalue())
                self.assertEqual({destination for source, destination in attempts},
                                 {Path('quiz.log'), Path('quiz.pdf')})
                # Recovery copies and output share a filesystem, including for
                # a quiz on an external volume rather than the system temp disk.
                self.assertTrue(all(source.parent.parent == Path.cwd()
                                    for source, destination in attempts))


if __name__ == '__main__':
    unittest.main()
