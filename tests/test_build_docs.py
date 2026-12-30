"""Markdown generation, build ordering and preservation of reviewed assets."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import webquiz_build as docs


class DocumentationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='webquiz-docs-test-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.write('latex/webquiz.ini', 'version = 1.2.3-r1\nrepository = github.com/WebQuiz/WebQuiz\n'
                   'copyright = 2004-2025 Example Author\n')
        self.write('pyproject.toml', '[project]\nrequires-python = ">=3.12"\n')
        self.write('README.md', docs.BADGES_BEGIN + '\n' + docs.BADGES_END + '\n\nCustom maintainer prose.\n')
        self.write('doc/README-top.md', '# WebQuiz\n\n## Usage\n')
        self.write('doc/README-bottom.md', 'Python @PYTHON@. Copyright @COPYRIGHT@.\n')
        for name in ('english', 'french'):
            self.write('latex/webquiz-' + name + '.lang', 'language fixture\n')
        for name in ('blue', 'default'):
            self.write('css/webquiz-' + name + '.scss', 'theme fixture\n')
        self.write('webquiz/webquiz.py', '''import sys
from types import SimpleNamespace
metadata = SimpleNamespace(version='1.2.3-r1')
class WebQuizSettings:
    settings = {'language': {'default': 'english'}, 'marking_api': {'default': ''}, 'version': {}}
    def __init__(self):
        raise AssertionError('Documentation must not load personal settings')
if __name__ == '__main__':
    print('usage: webquiz.py [SETTINGS]')
''')

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def test_generated_markdown_and_man_page_use_defaults_and_real_metadata(self):
        self.assertTrue(shutil.which('pandoc'), 'Documentation generation tests require Pandoc')
        docs.generate_sources(self.root)
        readme = (self.root / 'doc/README.md').read_text()
        # The version badge follows the latest GitHub tag, so git bump cannot leave it stale.
        self.assertIn('img.shields.io/github/v/tag/WebQuiz/WebQuiz', readme)
        self.assertNotIn('1.2.3', readme.partition('<!-- END WEBQUIZ BADGES -->')[0])
        # Inside the heading, so the floated badge stays clickable in MacDown.
        self.assertIn('\n# WebQuiz [<img align="right" alt="Online manual"', readme)
        self.assertIn('>](https://webquiz.github.io/WebQuiz/webquiz-online-manual.html)\n', readme)
        self.assertIn('Python-3.12%2B-important', readme)
        self.assertIn('```text\nusage: webquiz [SETTINGS]\n```', readme)
        self.assertIn('Python 3.12+.', readme)
        settings = (self.root / 'doc/webquiz.settings').read_text()
        self.assertIn('marking-api = \n', settings)
        self.assertIn('1.2.3-r1', settings)
        self.assertIn('Custom maintainer prose.', (self.root / 'README.md').read_text())
        man = (self.root / 'doc/webquiz.1').read_text()
        self.assertIn('.TH "WEBQUIZ" "1"', man)
        self.assertNotIn('img.shields.io', man)
        self.assertNotIn('webquiz-online-manual', man)
        self.assertFalse(list(self.root.rglob('*.rst')))
        before = {str(path.relative_to(self.root)): path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        times = {str(path.relative_to(self.root)): path.stat().st_mtime_ns for path in self.root.rglob('*') if path.is_file()}
        docs.generate_sources(self.root)
        self.assertEqual(times, {str(path.relative_to(self.root)): path.stat().st_mtime_ns for path in self.root.rglob('*') if path.is_file()})
        self.assertEqual(before, {str(path.relative_to(self.root)): path.read_bytes()
                                  for path in self.root.rglob('*') if path.is_file()})

    def test_generated_notices_are_preserved_without_entering_help_listings(self):
        docs.generate_sources(self.root)
        for suffix in ('usage', 'settings'):
            source = (self.root / ('doc/webquiz.' + suffix)).read_text()
            self.assertTrue(source.startswith('# ' + '-' * 78))
            self.assertIn('This file is part of the WebQuiz system.', source)
            self.assertIn('GNU General Public License', source)
            self.assertIn('# WebQuizBodyStart\n', source)
            self.assertIn('\n# WebQuizBodyEnd\n', source)
            self.assertNotIn('GNU General Public License', docs.snippet_body(source))
        for suffix in ('languages', 'themes'):
            self.assertIn('%     This file is part of the WebQuiz system.',
                          (self.root / ('doc/webquiz.' + suffix)).read_text())
        man = (self.root / 'doc/webquiz.1').read_text()
        self.assertIn('.\\"     Copyright (C) Andrew Mathas', man)
        self.assertNotIn('# WebQuizBodyStart', (self.root / 'doc/README.md').read_text())
        self.assertNotIn('GNU General Public License', (self.root / 'doc/README.md').read_text())

    def test_readme_license_notice_precedes_badges_without_entering_usage_or_man_body(self):
        notice = ('<!--\nWebQuiz unique overview notice.\n'
                  'Copyright (C) Example Author. GNU General Public License.\n'
                  'This file is part of the WebQuiz system.\n-->')
        self.write('doc/README-top.md', notice + '\n\n# WebQuiz\n\n## Usage\n')
        self.write('doc/README-bottom.md', '<!-- WebQuiz unique bottom notice. GNU General Public License -->\n\nInstallation body.\n')
        docs.generate_sources(self.root)
        readme = (self.root / 'doc/README.md').read_text()
        self.assertTrue(readme.startswith(notice + '\n\n' + docs.BADGES_BEGIN))
        self.assertEqual(readme.count('unique overview notice'), 1)
        self.assertNotIn('unique bottom notice', readme)
        self.assertIn('Installation body.', readme)
        self.assertEqual(readme.count('This file is part of the WebQuiz system.'), 1)
        usage = readme.split('```text\n', 1)[1].split('```', 1)[0]
        self.assertEqual(usage, 'usage: webquiz [SETTINGS]\n')
        self.assertNotIn('Copyright', usage)
        self.assertNotIn('GNU General Public License', usage)
        self.assertNotIn('WebQuizBodyStart', usage)
        man = (self.root / 'doc/webquiz.1').read_text()
        self.assertNotIn('unique overview notice', man)
        self.assertIn('.\\"     Copyright (C) Andrew Mathas', man)

    def test_generated_snippet_ranges_reject_broken_markers_and_accept_old_snippets(self):
        self.assertEqual(docs.snippet_body('usage: old help\n'), 'usage: old help')
        self.assertEqual(docs.snippet_body(docs.source_snippet('usage', 'Help', 'actual help\n')),
                         'actual help')
        for source in ('# WebQuizBodyStart\nmissing end',
                       '# WebQuizBodyEnd\n# WebQuizBodyStart',
                       '# WebQuizBodyStart\n# WebQuizBodyStart\n# WebQuizBodyEnd'):
            with self.subTest(source=source), self.assertRaises(ValueError):
                docs.snippet_body(source)

    def test_failed_pandoc_keeps_existing_readme_and_man_page(self):
        readme = self.write('doc/README.md', 'previous README')
        man = self.write('doc/webquiz.1', 'previous man page')
        self.write('doc/webquiz.usage', 'usage')
        with patch.object(docs, 'run', side_effect=RuntimeError('Pandoc failed')):
            with self.assertRaisesRegex(RuntimeError, 'Pandoc failed'):
                docs.generate_readme(self.root)
        self.assertEqual(readme.read_text(), 'previous README')
        self.assertEqual(man.read_text(), 'previous man page')

    def test_failed_images_stop_manual_build_without_replacing_references(self):
        good = self.write('doc/examples/quiz-good.png', 'reviewed reference')
        with patch.object(docs, 'generate_sources'), patch.object(docs, 'build_themes'), \
             patch.object(docs, 'build_images', return_value=1), patch.object(docs, 'build_pdf') as pdf:
            self.assertEqual(docs.main(['--all'], root=self.root), 1)
        pdf.assert_not_called()
        self.assertEqual(good.read_text(), 'reviewed reference')

    def test_fast_flag_works_in_any_position_and_aliases_build_images_once(self):
        for args in (['--all', '--fast', '--images', '--pdf'], ['--fast', '--all', '--images', '--pdf']):
            with patch.object(docs, 'generate_sources'), patch.object(docs, 'build_themes'), \
                 patch.object(docs, 'build_images', return_value=0) as images, \
                 patch.object(docs, 'build_pdf') as pdf, redirect_stdout(io.StringIO()):
                self.assertEqual(docs.main(args, root=self.root), 0)
            images.assert_called_once_with(self.root, ['--diff', '--no-open'])
            pdf.assert_called_once_with(self.root)

    def test_pdf_build_announces_work_and_uses_pdflatex_for_both_manuals(self):
        for online in (False, True):
            name = 'webquiz-online-manual' if online else 'webquiz'
            with self.subTest(online=online), redirect_stdout(io.StringIO()) as output:
                def run(command, *args):
                    self.assertIn(f'Building {name}.pdf', output.getvalue())
                    self.assertIn('several passes', output.getvalue())
                    self.assertIn('-pdf', command)
                    self.assertNotIn('-pdfps', command)
                    self.assertEqual(Path(command[-1]).name, name + '.tex')
                    build = Path(args[-1])
                    self.assertNotEqual(build, self.root / 'doc')
                    for suffix in ('.pdf', '.log', '.fls'):
                        (build / (name + suffix)).write_text('compiled output')
                with patch.object(docs, 'run', side_effect=run):
                    docs.build_pdf(self.root, online=online)

    def test_pdf_build_ignores_old_references_and_the_users_tex_paths(self):
        self.write('doc/webquiz.aux', 'old references')
        def run(command, root, build):
            with patch.dict(os.environ, {'TEXINPUTS': '.:..:/somewhere//:'}):
                self.assertEqual(docs.build_environment(root)['TEXINPUTS'].split(os.pathsep)[0], '.')
            self.assertEqual((Path(build) / 'webquiz.aux').read_text(), '\\relax\n')
            for suffix in ('.pdf', '.log'):
                (Path(build) / ('webquiz' + suffix)).write_text('compiled output')
        with patch.object(docs, 'run', side_effect=run), redirect_stdout(io.StringIO()):
            docs.build_pdf(self.root)
        self.assertEqual((self.root / 'doc/webquiz.aux').read_text(), 'old references')

    def test_unresolved_references_fail_the_build_and_keep_the_previous_pdf(self):
        pdf = self.write('doc/webquiz.pdf', 'previous PDF')
        def run(command, root, build):
            (Path(build) / 'webquiz.pdf').write_text('incomplete PDF')
            (Path(build) / 'webquiz.log').write_text(
                "LaTeX Warning: Reference `SS:scorm' on page 46 undefined on input line 2154.\n")
        with patch.object(docs, 'run', side_effect=run), redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, 'SS:scorm'):
                docs.build_pdf(self.root)
        self.assertEqual(pdf.read_text(), 'previous PDF')

    def test_online_pdf_failure_preserves_previous_pdf_and_html_auxiliary_files(self):
        pdf = self.write('doc/webquiz-online-manual.pdf', 'previous PDF')
        log = self.write('doc/webquiz-online-manual.log', 'previous log')
        aux = self.write('doc/webquiz-online-manual.aux', 'TeX4ht references')
        with patch.object(docs, 'run', side_effect=RuntimeError('compiler failed')), redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, 'compiler failed'):
                docs.build_pdf(self.root, online=True)
        self.assertEqual(pdf.read_text(), 'previous PDF')
        self.assertEqual(log.read_text(), 'previous log')
        self.assertEqual(aux.read_text(), 'TeX4ht references')
        self.assertFalse(list((self.root / 'doc').glob('.online-pdf-*')))

    def test_main_pdf_failure_preserves_previous_pdf_log_and_auxiliaries(self):
        old = {suffix: self.write('doc/webquiz' + suffix, 'previous ' + suffix)
               for suffix in ('.pdf', '.log', '.fls', '.aux')}
        def fail(command, root, directory):
            self.assertNotEqual(Path(directory), self.root / 'doc')
            (Path(directory) / 'webquiz.pdf').write_text('incomplete replacement')
            raise RuntimeError('compiler failed after page one')
        with patch.object(docs, 'run', side_effect=fail), redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, 'after page one'):
                docs.build_pdf(self.root)
        for suffix, path in old.items():
            self.assertEqual(path.read_text(), 'previous ' + suffix)
        self.assertFalse(list((self.root / 'doc').glob('.webquiz-pdf-*')))

    def test_expected_sources_detect_changes_without_modifying_existing_outputs(self):
        docs.generate_sources(self.root)
        before = {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        expected = docs.expected_sources(self.root)
        self.assertEqual(set(expected), {'webquiz.languages', 'webquiz.themes', 'webquiz.usage',
                                        'webquiz.settings', 'README.md', 'webquiz.1'})
        for name, text in expected.items():
            self.assertEqual((self.root / 'doc' / name).read_text(), text)
        self.assertEqual(before, {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()})

    def test_generated_help_is_independent_of_the_maintainers_terminal_width(self):
        self.write('webquiz/webquiz.py', '''import argparse
parser = argparse.ArgumentParser(description='A longer description that must wrap consistently '
    'in the generated documentation regardless of the maintainer terminal size.')
parser.add_argument('--long-option', help='An explanatory help message which is sufficiently '
    'long to wrap differently on a narrow terminal and a wide terminal.')
parser.parse_args()
''')
        with patch.dict(os.environ, {'COLUMNS': '40'}):
            narrow = docs.expected_usage(self.root)
        with patch.dict(os.environ, {'COLUMNS': '120'}):
            wide = docs.expected_usage(self.root)
        self.assertEqual(narrow, wide)

    def test_image_audit_excludes_references_and_expands_themes(self):
        self.write('doc/webquiz.tex', r'\ScreenShot{Quiz}{quiz}\ShowcaseThemes')
        for name in ('quiz', 'quiz-good', 'quiz-diff', 'theme-blue', 'theme-default'):
            self.write('doc/examples/' + name + '.png', 'image fixture')
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(docs.check_examples(self.root), 0)
        self.assertIn('Missing images: none', output.getvalue())
        (self.root / 'doc/examples/quiz.png').unlink()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(docs.check_examples(self.root), 1)
        self.assertIn('Missing images: quiz', output.getvalue())


class DocumentationEntryPointTests(unittest.TestCase):
    root = Path(__file__).resolve().parents[1]

    def test_explicit_manual_diff_can_open_images_with_selected_workers(self):
        with patch.object(docs, 'build_images', return_value=0) as images:
            self.assertEqual(docs.main(['--images', '--quiet'], root=self.root,
                                      show_diffs=True, image_workers=8), 0)
        images.assert_called_once_with(self.root, ['--force', '--diff', '--quiet', '--workers', '8'])

    def test_interrupted_image_subprocess_returns_cancellation_status(self):
        with patch.object(docs, 'run_foreground', side_effect=KeyboardInterrupt), \
             redirect_stderr(io.StringIO()) as output:
            self.assertEqual(docs.build_images(self.root, ['--diff']), 130)
        self.assertIn('Image check interrupted.', output.getvalue())

    def test_image_child_sigint_uses_the_same_cancellation_status(self):
        result = subprocess.CompletedProcess([], -2)
        with patch.object(docs, 'run_foreground', return_value=result) as run:
            self.assertEqual(docs.build_images(self.root, ['--diff', 'name with spaces']), 130)
        run.assert_called_once_with(
            ['uv', 'run', '--no-project', '--script', str(self.root / 'tools/check_images.py'),
             '--diff', 'name with spaces'], cwd=self.root, check=False)

    def test_interrupted_images_prevent_later_documentation_builds(self):
        with patch.object(docs, 'build_images', return_value=130), \
             patch.object(docs, 'build_pdf') as pdf:
            self.assertEqual(docs.main(['--images', '--pdf', '--online-manual'], root=self.root), 130)
        pdf.assert_not_called()

    @unittest.skipUnless(os.name in ('posix', 'nt'), 'Native process signalling required')
    def test_parent_only_image_wrapper_interrupt_cleans_children_before_later_docs(self):
        from process_cancellation import check_cancelled
        check_cancelled(self, self.root, 'images', foreground='docs')

    @unittest.skipUnless(os.name in ('posix', 'nt'), 'Native process signalling required')
    def test_parent_only_cached_image_wrapper_interrupt_stops_following_release_stages(self):
        from process_cancellation import check_cancelled
        check_cancelled(self, self.root, 'images', foreground='setup')

    @unittest.skipUnless(os.name in ('posix', 'nt'), 'Native process signalling required')
    def test_foreground_deadline_fallback_kills_only_owned_native_trees(self):
        from process_cancellation import check_cancelled
        check_cancelled(self, self.root, 'images', foreground='fallback')

    def test_foreground_output_modes_and_nonzero_status_match_subprocess_run(self):
        from tools.webquiz_process import run_foreground
        command = [sys.executable, '-c', "import sys;print('out');print('err',file=sys.stderr);raise SystemExit(3)"]
        reference = subprocess.run(command, capture_output=True)
        result = run_foreground(command, capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (3, 'out\n', 'err\n'))
        result = run_foreground(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(result.returncode, 3)
        self.assertIn(reference.stdout, result.stdout)
        self.assertIn(reference.stderr, result.stdout)
        self.assertIsNone(result.stderr)
        with self.assertRaises(subprocess.CalledProcessError) as raised:
            run_foreground(command, capture_output=True, check=True)
        self.assertEqual(raised.exception.returncode, 3)
        self.assertEqual(raised.exception.stdout, reference.stdout)

    def test_foreground_text_normalises_raw_newlines_but_binary_is_unchanged(self):
        from tools.webquiz_process import run_foreground
        command = [sys.executable, '-c', r"import sys;sys.stdout.buffer.write(b'one\r\ntwo\rthree\n');sys.stderr.buffer.write(b'a\r\nb\rc\n')"]
        binary = subprocess.run(command, capture_output=True)
        result = run_foreground(command, capture_output=True)
        self.assertEqual((result.stdout, result.stderr), (binary.stdout, binary.stderr))
        self.assertEqual(result.stdout, b'one\r\ntwo\rthree\n')
        reference = subprocess.run(command, capture_output=True, text=True)
        result = run_foreground(command, capture_output=True, text=True)
        self.assertEqual((result.stdout, result.stderr), (reference.stdout, reference.stderr))
        self.assertEqual((result.stdout, result.stderr), ('one\ntwo\nthree\n', 'a\nb\nc\n'))

    def test_foreground_rejects_unbounded_grace_before_starting_children(self):
        from tools.webquiz_process import run_foreground
        for grace in (-1, float('inf'), float('nan')):
            with self.subTest(grace=grace), patch('tools.webquiz_process.subprocess.Popen') as process:
                with self.assertRaises(ValueError):
                    run_foreground(['not-started'], grace=grace)
                process.assert_not_called()

    def test_foreground_deferred_console_interrupt_runs_between_wait_slices(self):
        from tools import webquiz_process as processes
        waits = []
        class DeferredConsoleProcess:
            def wait(child, timeout=None):
                # Model Windows' native wait: Python cannot dispatch the
                # pending console handler until a finite native wait returns.
                self.assertIsNotNone(timeout, 'An infinite native wait defers console cancellation')
                self.assertGreater(timeout, 0)
                self.assertLessEqual(timeout, .1)
                waits.append(timeout)
                if len(waits) == 1:
                    raise subprocess.TimeoutExpired(['controlled-child'], timeout)
                signal.getsignal(signal.SIGINT)(signal.SIGINT, None)
        child = DeferredConsoleProcess()
        with patch.object(processes.subprocess, 'Popen', return_value=child), \
             patch.object(processes, '_cancel_foreground') as cancel:
            with self.assertRaises(KeyboardInterrupt) as interrupted:
                processes.run_foreground(['controlled-child'], capture_output=True, text=True)
        self.assertEqual(len(waits), 2)
        cancel.assert_called_once_with(child, 5)
        self.assertEqual(interrupted.exception.stdout, '')

    def test_cancellation_timeout_retains_output_and_owned_process_state(self):
        import process_cancellation as cancellation
        class ControlledProcess:
            pid = 987654321
            returncode = None
            calls = 0
            def poll(child): return child.returncode
            def send_signal(child, event): pass
            def communicate(child, timeout):
                child.calls += 1
                if child.calls == 1:
                    raise subprocess.TimeoutExpired(['controlled-fixture'], timeout)
                return 'partial stdout\n', 'partial stderr\n'
            def kill(child): child.returncode = -1
        class Sentinel:
            pid = 987654322
            returncode = None
            def poll(child): return child.returncode
            def terminate(child): child.returncode = 0
            def wait(child, timeout): return child.returncode
        calls = []
        def start(command, **kwargs):
            calls.append(command)
            if len(calls) == 1:
                folder = Path(command[4])
                (folder/'native-first.pid').write_text('987654323')
                (folder/'native-second.pid').write_text('987654324')
                return ControlledProcess()
            return Sentinel()
        with tempfile.TemporaryDirectory(prefix='webquiz-diagnostic-test-') as temporary, \
             patch.dict(os.environ, {'WEBQUIZ_TEST_DIAGNOSTICS':temporary,
                                     'WEBQUIZ_TEST_CANCEL_CONSOLE':'1'}), \
             patch.object(cancellation.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, 'S\n', '')), \
             patch.object(cancellation.subprocess, 'Popen', side_effect=start), \
             patch.object(cancellation, 'alive', return_value=False):
            with self.assertRaises(subprocess.TimeoutExpired):
                cancellation.check_cancelled(self, self.root, 'images')
            files = list(Path(temporary).glob('*/proof.json'))
            self.assertEqual(len(files), 1)
            proof = json.loads(files[0].read_text())
            self.assertFalse(proof['passed'])
            self.assertEqual(proof['communicate_timeout'], 10)
            self.assertIn('TimeoutExpired', proof['error'])
            self.assertEqual(proof['processes_before_cleanup'],
                {'native-first.pid':False, 'native-second.pid':False})
            self.assertEqual((files[0].parent/'stdout.log').read_text(), 'partial stdout\n')
            self.assertEqual((files[0].parent/'stderr.log').read_text(), 'partial stderr\n')

    def test_setup_docs_forwards_arguments_and_exit_status(self):
        for status in (0, 1, 130):
            with self.subTest(status=status), \
                 patch.object(docs, 'main', return_value=status) as main, \
                 patch.object(sys, 'argv', ['setup.py', 'docs', '--online-manual', '--quiet']), \
                 patch.object(sys, 'path', list(sys.path)):
                with self.assertRaises(SystemExit) as result:
                    runpy.run_path(str(self.root / 'setup.py'), run_name='__main__')
            self.assertEqual(result.exception.code, status)
            main.assert_called_once_with(['--online-manual', '--quiet'], root=self.root)

    def test_setup_docs_help_works_outside_the_repository(self):
        with tempfile.TemporaryDirectory(prefix='webquiz-entry-test-') as directory:
            result = subprocess.run([sys.executable, '-B', str(self.root / 'setup.py'), 'docs', '--help'],
                                    cwd=directory, text=True, capture_output=True, timeout=30,
                                    env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--online-manual', result.stdout)
        self.assertIn('--images', result.stdout)

    @unittest.skipIf(os.name == 'nt', 'check_release is a POSIX shell entry point')
    def test_check_release_routes_commands_and_preserves_arguments(self):
        with tempfile.TemporaryDirectory(prefix='webquiz-entry-test-') as directory:
            temporary = Path(directory)
            python = temporary / 'python3'
            python.write_text('#!/bin/sh\nprintf \'%s\\n\' "$@" > "$WEBQUIZ_TEST_ARGV"\n')
            python.chmod(0o755)
            output = temporary / 'arguments'
            environment = dict(os.environ, PATH=str(temporary) + os.pathsep + os.defpath,
                               WEBQUIZ_TEST_ARGV=str(output))
            for arguments, forwarded in (
                ([], ['release']),
                (['--diff-images', 'answer-integer'],
                 ['release', '--diff-images', 'answer-integer']),
                (['--upd', 'theme-*'], ['release', '--upd', 'theme-*']),
                (['images', '--update', 'theme-*', 'name with spaces'],
                 ['images', '--update', 'theme-*', 'name with spaces']),
                (['docs', '--online-manual'], ['docs', '--online-manual']),
            ):
                with self.subTest(arguments=arguments):
                    result = subprocess.run([str(self.root / 'check_release'), *arguments],
                                            cwd=directory, env=environment, text=True,
                                            capture_output=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(output.read_text().splitlines(),
                                     [str(self.root / 'setup.py'), *forwarded])


class SassCompilerTests(unittest.TestCase):
    def test_ruby_sass_is_skipped_and_platform_executable_resolution_is_used(self):
        with patch.object(docs.os, 'get_exec_path', return_value=['ruby-bin', 'dart-bin']), \
             patch.object(docs.shutil, 'which', side_effect=lambda name, path: path+'/sass' if path in ('ruby-bin','dart-bin') else None), \
             patch.object(docs.subprocess, 'run', side_effect=[
                 docs.subprocess.CompletedProcess([],0,'Ruby Sass 3.7',''),
                 docs.subprocess.CompletedProcess([],0,'1.89.2 compiled with dart2js','')]) as run:
            self.assertEqual(docs.sass_executable(),'dart-bin/sass')
        self.assertEqual(run.call_count,2)
        self.assertTrue(all(call.kwargs['timeout']==5 for call in run.call_args_list))


if __name__ == '__main__':
    unittest.main()
