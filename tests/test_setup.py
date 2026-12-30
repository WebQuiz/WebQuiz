"""Maintainer commands and release gates, using isolated fixtures and no upload."""
import contextlib
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('webquiz_setup', ROOT / 'setup.py')
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.metadata = dict(program='webquiz', version='1.2.3', authors='Example Author',
                             author_email='author@example.invalid', email='contact@example.invalid',
                             description='A quiz',
                             license='GPL', url='https://example.invalid',
                             copyright='2004-2020 Example Author', release_date='2 November 2020 CET')
        for source, _ in build.STATIC_FILES:
            self.write(source, 'Release fixture\n')
        for name in ['latex/webquiz.cls', 'latex/webquiz.cfg',
                     'latex/webquiz-doc.code.tex', 'latex/webquiz-ini.code.tex', 'latex/webquiz-english.lang',
                     'css/webquiz.scss', 'css/webquiz-default.scss', 'css/webquiz-default.css',
                     'doc/examples/example.tex', 'doc/examples/example.png', 'doc/examples/ctanLion.jpg']:
            self.write(name, 'Release fixture\n')
        # A leftover legacy make4ht build file must not enter the archive.
        self.write('latex/webquiz.mk4', '-- obsolete build file\n')
        self.write('doc/examples/example-good.png', 'Reference; do not ship\n')
        self.write('doc/examples/example-diff.png', 'Diff; do not ship\n')
        self.write('doc/examples/pst2pdf-fig-1234.tex', 'Compiler output; do not ship\n')
        self.write_ini()
        self.write('CHANGES.md', '# WebQuiz Changes\n\n## Version 1.2.3\n\nA fix.\n')
        self.write('doc/README-top.md', 'Top\n')
        self.write('doc/webquiz.usage', 'webquiz [SETTINGS]\n')
        self.write('doc/README-bottom.md', 'Bottom\n')
        self.write('doc/README.md', 'Top\nwebquiz <SETTINGS>\nBottom\n')
        self.write('doc/webquiz.languages', r'\newcommand\WebQuizLanguages{English}' + '\n')
        self.write('doc/webquiz.themes', r'\newcommand\WebQuizThemes{default}' + '\n')
        for name in ('webquiz', 'webquiz-online-manual'):
            self.write('doc/' + name + '.log', 'Output written on manual.pdf (1 page).\n')
        self.write('setup.py', '# setup fixture\n')
        for name in build.RUNTIME_SCRIPTS:
            self.write('webquiz/' + name, '# runtime fixture\n')
        self.write('webquiz/webquiz.py', '''from types import SimpleNamespace
metadata = SimpleNamespace(version='1.2.3')
class WebQuizSettings:
    settings = {'language': {'default': 'english'}, 'version': {}}
if __name__ == '__main__':
    print('usage: webquiz.py [SETTINGS]')
''')
        self.write('webquiz/webquiz_console.py', 'def main():\n    pass\n')
        self.write('webquiz/webquiz_experimental.py', '# developer-only module; do not ship\n')
        self.write('tools/check_images.py', 'print("all 1 passed")\n')
        self.write('javascript/webquiz.js', 'console.log("fixture");\n')
        self.write('pyproject.toml', '''[project]
name = "webquiz"
version = "1.2.3"
requires-python = ">=3.12"
license = {text = "GPL-3.0-or-later"}
[project.scripts]
webquiz = "webquiz.webquiz_console:main"
''')
        self.write('doc/README.md', build.docs.expected_readme(self.root))
        self.write('README.md', build.docs.badges(self.root) + '\n\n# WebQuiz\n')
        build.docs.generate_sources(self.root)
        self.write('tests/test_smoke.py', 'import unittest\nclass Smoke(unittest.TestCase):\n'
                                         '    def test_example(self): self.assertEqual(2+2, 4)\n')
        self.newer = time.time_ns() + 1_000_000_000
        for name in ['doc/webquiz.pdf', 'doc/webquiz-online-manual.pdf',
                     'doc/webquiz.log', 'doc/webquiz-online-manual.log', 'css/webquiz-default.css']:
            os.utime(self.root / name, ns=(self.newer, self.newer))
        cdn = patch.object(build, 'check_cdn', return_value='Published assets and browser passed')
        self.cdn_check = cdn.start()
        self.addCleanup(cdn.stop)
        dependencies = patch.object(build, 'check_dependency_versions', return_value='Pinned dependencies are current')
        self.dependency_check = dependencies.start()
        self.addCleanup(dependencies.stop)
        themes = patch.object(build.docs, 'validate_themes', return_value='1 theme matches')
        themes.start()
        self.addCleanup(themes.stop)
        browsers = patch.object(build, 'check_browsers', return_value='Browser checks passed')
        browsers.start()
        self.addCleanup(browsers.stop)
        # The fixture is not a Git checkout; test_release_tags covers tags.
        tag = patch.object(build, 'check_release_tag', return_value='HEAD is the latest release tag v1.2.3')
        self.tag_check = tag.start()
        self.addCleanup(tag.stop)
        local = patch.object(build, 'check_local_assets', return_value='Local minified runtime passed')
        local.start()
        self.addCleanup(local.stop)
        asset_build = patch.object(build.assets, 'build_assets', return_value='Assets already current')
        asset_build.start()
        self.addCleanup(asset_build.stop)
        self.real_checked = build.run_checked
        def checked(command, directory=build.ROOT):
            if command[0] == 'git':
                return ''
            if command[0] == 'pdfinfo':
                return 'Title: WebQuiz - 1.2.3\nPages: 1\n'
            if command[0] == 'node':
                return ''
            if command[:4] == ['uv', 'run', '--no-project', '--script'] and command[4].endswith('/tools/check_images.py'):
                return 'Images checked\n'
            return self.real_checked(command, directory)
        patcher = patch.object(build, 'run_checked', side_effect=checked)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def write_ini(self):
        self.write('latex/webquiz.ini', ''.join(f'{key.replace("_", " ")} = {value}\n'
                                               for key, value in self.metadata.items()))

    def checks(self, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            return build.check_release(self.root, **kwargs)

    def assert_failure(self, label):
        failures = self.checks(skip_tests=True)
        self.assertTrue(any(message.startswith(label + ':') for message in failures), failures)

    def test_ready_release_checks_tests_and_packages_required_files(self):
        self.assertEqual(self.checks(), [])
        with contextlib.redirect_stdout(io.StringIO()):
            archive = build.build_ctan_package(self.root)
        with zipfile.ZipFile(archive) as package:
            self.assertEqual(package.testzip(), None)
            names = package.namelist()
            self.assertEqual(names, sorted(names))
            self.assertEqual(len(names), len(set(names)))
            for name in ['README.md', 'CHANGES.md', 'CONTRIBUTORS.md', 'latex/webquiz.cfg', 'scripts/webquiz.dtd',
                         'scripts/www/javascript/webquiz.js', 'scripts/www/css/webquiz-default.css',
                         'scripts/www/README', 'doc/examples/README',
                         'doc/webquiz-online-manual.tex']:
                self.assertIn('webquiz/' + name, names)
            self.assertNotIn('webquiz/README', names)
            self.assertNotIn('webquiz/script/www/webquiz.js', names)
            self.assertNotIn('webquiz/scripts/www/README.examples', names)
            self.assertNotIn('webquiz/latex/webquiz.mk4', names)
            self.assertNotIn('webquiz/doc/examples/pst2pdf-fig-1234.tex', names)
            self.assertTrue((self.root / 'doc/examples/pst2pdf-fig-1234.tex').is_file())
            runtime = {name for name in names if name.startswith('webquiz/scripts/')
                       and '/' not in name.removeprefix('webquiz/scripts/') and name.endswith('.py')}
            self.assertEqual(runtime, {'webquiz/scripts/' + name for name in build.RUNTIME_SCRIPTS})
            self.assertNotIn('webquiz/scripts/webquiz_console.py', names)
            self.assertNotIn('webquiz/scripts/webquiz_experimental.py', names)
            self.assertFalse(any(name.endswith('.rst') for name in names))
            self.assertFalse(any(name.endswith(('-good.png', '-test.png', '-diff.png')) for name in names))
            link = package.getinfo('webquiz/scripts/webquiz')
            self.assertTrue(stat.S_ISLNK(link.external_attr >> 16))
            self.assertEqual(package.read(link), b'webquiz.py')
        self.assertIn('file=webquiz-1.2.3.zip\n', (self.root / 'webquiz.ctan').read_text())

    def test_ctan_configuration_uses_package_contact_email(self):
        with redirect_stdout(io.StringIO()):
            build.build_ctan_package(self.root)
        configuration = dict(line.split('=', 1) for line in
                             (self.root / 'webquiz.ctan').read_text().splitlines())
        self.assertEqual(configuration['email'], self.metadata['email'])
        self.assertNotEqual(configuration['email'], self.metadata['author_email'])

    def test_contact_email_is_required_even_when_author_email_exists(self):
        for value in (None, ''):
            with self.subTest(email=value):
                if value is None:
                    self.metadata.pop('email', None)
                else:
                    self.metadata['email'] = value
                self.write_ini()
                with self.assertRaisesRegex(ValueError, '^missing ini keys: email$'):
                    build.read_metadata(self.root)
                with self.assertRaisesRegex(ValueError, '^missing ini keys: email$'):
                    build.build_ctan_package(self.root)
                self.assertFalse((self.root / 'webquiz-1.2.3.zip').exists())
                self.assertFalse((self.root / 'webquiz.ctan').exists())

    def test_online_cdn_failure_blocks_release_and_offline_checks_can_skip_it(self):
        self.cdn_check.side_effect = ValueError('old published JavaScript')
        self.assert_failure('Published CDN assets and browser')
        self.cdn_check.reset_mock()
        self.assertEqual(self.checks(skip_tests=True, skip_cdn=True), [])
        self.cdn_check.assert_not_called()
        with patch.object(build, 'build_ctan_package') as package, redirect_stdout(io.StringIO()):
            self.assertFalse(build.release(self.root, skip_tests=True))
        package.assert_not_called()

    def test_dependency_versions_gate_online_releases_and_skip_with_offline_checks(self):
        self.dependency_check.side_effect = ValueError('newer stable release available')
        self.assertEqual(self.checks(skip_tests=True),
                         ['Pinned mathematics libraries: newer stable release available'])
        self.dependency_check.assert_called_once_with(self.root.resolve())
        self.dependency_check.reset_mock()
        self.assertEqual(self.checks(skip_tests=True, skip_cdn=True), [])
        self.dependency_check.assert_not_called()

    def test_check_only_is_read_only_and_preserves_previous_archive(self):
        self.write('webquiz-1.2.3.zip', 'previous archive')
        before = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(build.release(self.root, check_only=True, skip_tests=True))
        self.assertEqual({p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}, before)

    def test_all_failures_are_reported_and_release_is_blocked(self):
        self.metadata['version'] = '1.2.3-r1'
        self.metadata['copyright'] = '2004-2019'
        self.write_ini()
        self.write('webquiz-1.2.3-r1.zip', 'previous')
        failures = self.checks(skip_tests=True)
        self.assertTrue(any(f.startswith('Release version:') for f in failures))
        self.assertTrue(any(f.startswith('Copyright year:') for f in failures))
        with patch.object(build, 'build_ctan_package') as package, contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(build.release(self.root, skip_tests=True))
        package.assert_not_called()
        self.assertEqual((self.root / 'webquiz-1.2.3-r1.zip').read_text(), 'previous')

    def test_readme_copyright_year_must_match_the_release_year(self):
        path = self.root / 'README.md'
        path.write_text(path.read_text() + '\nCopyright (C) 2004-2020\n')
        self.assertEqual(self.checks(skip_tests=True), [])
        path.write_text(path.read_text().replace('2004-2020', '2004-2019'))
        self.assert_failure('Copyright year')

    def test_invalid_and_future_release_dates_are_rejected(self):
        for date in ['not a date', '1 January 2999 UTC']:
            self.metadata['release_date'] = date
            self.write_ini()
            self.assert_failure('Release date')

    def test_metadata_parser_handles_equals_and_rejects_duplicate_keys(self):
        self.metadata['description'] = 'Quiz = questions'
        self.write_ini()
        self.assertEqual(build.read_metadata(self.root)['description'], 'Quiz = questions')
        with (self.root / 'latex/webquiz.ini').open('a') as ini:
            ini.write('version = 9.9.9\n')
        self.assert_failure('INI metadata')

    def test_changelog_and_python_version_must_match(self):
        self.write('CHANGES.md', '## Version 1.2.2\n')
        self.assert_failure('Changelog')
        path = self.root / 'pyproject.toml'
        path.write_text(path.read_text().replace('1.2.3', '9.9.9'))
        self.assert_failure('Python package metadata')

    def test_git_failure_counts_files_without_listing_names(self):
        checked = build.run_checked
        status = ' M changed.py\n?? new-directory/one.py\n?? new-directory/two.py\n'
        def run(command, directory=build.ROOT):
            if command[0] == 'git':
                self.assertIn('--untracked-files=all', command)
                return status
            return checked(command, directory)
        with patch.object(build, 'run_checked', side_effect=run), redirect_stdout(io.StringIO()) as output:
            failures = build.check_release(self.root, skip_tests=True)
        self.assertEqual(failures, ['Git working tree: 3 uncommitted files'])
        self.assertIn('✗ Git working tree: 3 uncommitted files', output.getvalue())
        self.assertNotIn('changed.py', output.getvalue())
        self.assertNotIn('new-directory', output.getvalue())

    def test_release_tag_is_checked_online_and_offline(self):
        self.assertEqual(self.checks(skip_tests=True), [])
        self.tag_check.assert_called_once_with(self.root.resolve(), '1.2.3', online=True)
        self.tag_check.reset_mock()
        self.assertEqual(self.checks(skip_tests=True, skip_cdn=True), [])
        self.tag_check.assert_called_once_with(self.root.resolve(), '1.2.3', online=False)
        self.tag_check.side_effect = ValueError('2 commits after v1.2.3')
        self.assert_failure('Release tag')

    def test_stale_manual_reports_rebuild_without_listing_inputs(self):
        os.utime(self.root / 'doc/webquiz.tex', ns=(self.newer + 1, self.newer + 1))
        with redirect_stdout(io.StringIO()) as output:
            failures = build.check_release(self.root, skip_tests=True)
        self.assertEqual(failures, ['Manual webquiz: PDF needs rebuilding; run ./check_release --manual'])
        self.assertNotIn('doc/webquiz.tex', output.getvalue())
        self.assertIn('./check_release --manual', output.getvalue())

    def test_example_and_language_listings_make_the_manual_stale(self):
        for filename in ('doc/examples/example.tex', 'latex/webquiz-english.lang'):
            with self.subTest(filename=filename):
                path = self.root / filename
                old = path.stat().st_mtime_ns
                os.utime(path, ns=(self.newer + 1, self.newer + 1))
                self.assert_failure('Manual webquiz')
                os.utime(path, ns=(old, old))

    def test_recorder_tracks_local_inputs_with_spaces_and_ignores_outputs(self):
        source = self.write('notes with spaces/source.tex', 'Included listing')
        output = self.write('doc/private-build/temporary.tex', 'Generated scratch')
        self.write('doc/webquiz.fls',
            'PWD ' + str(self.root / 'doc/private-build') + '\n'
            'INPUT ../../notes with spaces/source.tex\n'
            'INPUT temporary.tex\nOUTPUT temporary.tex\n')
        os.utime(output, ns=(self.newer + 2, self.newer + 2))
        self.assertEqual(self.checks(skip_tests=True), [])
        os.utime(source, ns=(self.newer + 1, self.newer + 1))
        self.assert_failure('Manual webquiz')

    def test_recorder_resolves_inputs_from_a_removed_private_build_directory(self):
        source = self.write('doc/included-code.txt', 'Source listing')
        self.write('doc/webquiz-online-manual.fls',
            'PWD ' + str(self.root / 'doc/deleted-private-build') + '\n'
            'INPUT ../included-code.txt\n')
        os.utime(source, ns=(self.newer + 1, self.newer + 1))
        self.assert_failure('Manual webquiz-online-manual')

    def test_recorder_tracks_an_included_pdf_figure(self):
        source = self.write('doc/figures/diagram.pdf', 'Included PDF figure')
        self.write('doc/webquiz.fls', 'PWD ' + str(self.root / 'doc') + '\nINPUT figures/diagram.pdf\n')
        os.utime(source, ns=(self.newer + 1, self.newer + 1))
        self.assert_failure('Manual webquiz')

    def test_recorder_does_not_depend_on_system_tex_timestamps(self):
        with tempfile.TemporaryDirectory(prefix='webquiz-system-tex-') as directory:
            system = Path(directory) / 'article.cls'
            system.write_text('Installed TeX style')
            os.utime(system, ns=(self.newer + 1, self.newer + 1))
            self.write('doc/webquiz.fls', 'PWD ' + str(self.root / 'doc') + '\nINPUT ' + str(system) + '\n')
            self.assertEqual(self.checks(skip_tests=True), [])

    def test_subprocess_diagnostics_preserve_stdout_stderr_order(self):
        code = ("import sys; print('first heading', flush=True); "
                "print('first error', file=sys.stderr, flush=True); "
                "print('second heading', flush=True); "
                "print('second error', file=sys.stderr, flush=True); sys.exit(1)")
        with self.assertRaises(ValueError) as result:
            self.real_checked([sys.executable, '-c', code], self.root)
        self.assertEqual(str(result.exception).splitlines(),
                         ['first heading', 'first error', 'second heading', 'second error'])

    def test_missing_dtd_configuration_or_runtime_blocks_packaging(self):
        for filename in ['webquiz/webquiz.dtd', 'latex/webquiz.cfg', 'webquiz/webquiz.py']:
            with self.subTest(filename=filename):
                path = self.root / filename
                contents = path.read_bytes()
                path.unlink()
                self.assert_failure('Package files')
                with self.assertRaises(FileNotFoundError):
                    build.build_ctan_package(self.root)
                path.write_bytes(contents)

    def test_stale_css_and_documentation_are_reported(self):
        with patch.object(build.docs, 'validate_themes', side_effect=ValueError('CSS differs from Sass')):
            self.assert_failure('CSS themes')
        self.write('doc/README.md', 'stale generated README\n')
        self.assert_failure('Generated documentation')

    def test_generated_help_defaults_and_manpage_are_checked_against_current_sources(self):
        source = self.root / 'webquiz/webquiz.py'
        original = source.read_text()
        for old, new, filename in [('usage: webquiz.py [SETTINGS]', 'usage: webquiz.py --new-option', 'webquiz.usage'),
                                   ("'english'", "'french'", 'webquiz.settings')]:
            with self.subTest(changed=filename):
                source.write_text(original.replace(old, new))
                before = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
                failures = self.checks(skip_tests=True, skip_cdn=True)
                self.assertTrue(any(message.startswith('Generated documentation:') and filename in message
                                    for message in failures), failures)
                self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()})
                source.write_text(original)
        for filename in ('webquiz.usage', 'webquiz.settings', 'webquiz.1'):
            with self.subTest(stale=filename):
                path = self.root / 'doc' / filename
                text = path.read_text()
                path.write_text('old generated content\n')
                self.assert_failure('Generated documentation')
                path.write_text(text)

    def test_stale_manuals_and_unresolved_latex_diagnostics_are_reported(self):
        self.write('doc/webquiz-online-manual.log', '! Undefined control sequence.\n')
        os.utime(self.root / 'doc/webquiz-online-manual.log', ns=(self.newer, self.newer))
        self.assert_failure('Manual webquiz-online-manual')
        os.utime(self.root / 'doc/webquiz.tex', ns=(self.newer + 1, self.newer + 1))
        self.assert_failure('Manual webquiz')

    def test_minified_assets_are_separate_and_readable_source_is_preserved(self):
        notice = '/*! WebQuiz fixture. Copyright (C) Example Author. GNU General Public License. */'
        source = notice + '\nconsole.log("source");\n'
        self.write('javascript/webquiz.js', source)
        def minify(root):
            self.write('javascript/webquiz.min.js', notice + '\nconsole.log("minified");')
            self.write('javascript/webquiz.min.js.map', '{"version":3}')
        with patch.object(build.assets, 'build_assets', side_effect=minify), redirect_stdout(io.StringIO()):
            archive = build.build_ctan_package(self.root, minify=True)
        with zipfile.ZipFile(archive) as package:
            self.assertEqual(package.read('webquiz/scripts/www/javascript/webquiz.js').decode(), source)
            output = package.read('webquiz/scripts/www/javascript/webquiz.min.js').decode()
            self.assertEqual(output.count(notice), 1)
            self.assertIn('console.log("minified");', output)
            self.assertIn('webquiz/scripts/www/javascript/webquiz.min.js.map', package.namelist())

    def test_failed_minifier_preserves_previous_release(self):
        archive = self.write('webquiz-1.2.3.zip', 'previous archive')
        config = self.write('webquiz.ctan', 'previous configuration')
        with patch.object(build.assets, 'build_assets', side_effect=RuntimeError('minifier failed')):
            with self.assertRaisesRegex(RuntimeError, 'minifier failed'):
                build.build_ctan_package(self.root, minify=True)
        self.assertEqual(archive.read_text(), 'previous archive')
        self.assertEqual(config.read_text(), 'previous configuration')
        self.assertEqual(list(self.root.glob('.ctan-*')), [])

    def test_packaging_never_uploads_and_force_is_explicit(self):
        self.metadata['version'] = '1.2.3-r1'
        self.write_ini()
        with patch.object(build, 'build_ctan_package') as package, contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(build.release(self.root, force=True, skip_tests=True))
        package.assert_called_once_with(self.root, minify=False)

    def test_no_test_discovery_or_test_failures_are_not_success(self):
        real_run = subprocess.run
        def captured_run(command, **options):
            return real_run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **options)
        with patch.object(build.subprocess, 'run', side_effect=captured_run), redirect_stdout(io.StringIO()):
            self.write('tests/test_smoke.py', 'import unittest\n')
            with self.assertRaisesRegex(ValueError, 'no tests discovered'):
                build.run_tests(self.root)
            self.write('tests/test_smoke.py', 'raise RuntimeError("failed test import")\n')
            with self.assertRaisesRegex(ValueError, '1 failing tests'):
                build.run_tests(self.root)

    def test_test_run_preamble_does_not_create_an_unsummarised_test(self):
        self.write('tests/test_smoke.py', 'import unittest\n')
        with redirect_stdout(io.StringIO()) as output:
            def run(command, **options):
                self.assertNotIn('Running regression tests', output.getvalue())
                self.assertNotIn('builds may take', output.getvalue())
                Path(command[command.index('--report')+1]).write_text(json.dumps({'tests':1,'failures':0,'groups':1}))
                process = MagicMock()
                process.__enter__.return_value = process
                process.__exit__.return_value = False
                process.wait.return_value = 0
                return process
            with patch.object(build.subprocess, 'Popen', side_effect=run):
                self.assertIn('OK', build.run_tests(self.root))

    def test_release_test_action_returns_cancellation_status(self):
        with patch.object(build, 'run_tests', side_effect=KeyboardInterrupt), \
             patch.object(build, 'release') as release, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(build.main(['release', '--tests']), 130)
        release.assert_not_called()
        self.assertIn('Interrupted; remaining checks were not run', output.getvalue())

    def test_parallel_worker_option_reaches_tests_and_release_and_rejects_unused_values(self):
        with patch.object(build, 'run_tests', return_value='4 tests; OK') as tests, redirect_stdout(io.StringIO()):
            self.assertEqual(build.main(['release', '--tests', '-w', '2']), 0)
        tests.assert_called_once_with(jobs=2)
        with patch.object(build, 'release', return_value=True) as release, redirect_stdout(io.StringIO()):
            self.assertEqual(build.main(['release', '--check-only', '--workers', '3']), 0)
        self.assertEqual(release.call_args.kwargs['jobs'], 3)
        for arguments in (['--workers', '0'], ['--workers', '-1']):
            with self.subTest(arguments=arguments), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                build.main(['release', *arguments])
            self.assertEqual(error.exception.code, 2)

    def test_full_release_checks_share_worker_count_with_cached_images_and_browsers(self):
        for count in (8, 3):
            with self.subTest(count=count), \
                 patch.object(build, 'check_manual_images', return_value='images passed') as images, \
                 patch.object(build, 'check_browsers', return_value='browsers passed') as browsers, \
                 patch.object(build, 'run_tests', return_value='tests passed') as tests:
                options = {} if count == 8 else {'jobs': count}
                self.assertEqual(self.checks(**options), [])
            images.assert_called_once_with(self.root.resolve(), jobs=count)
            browsers.assert_called_once_with(self.root.resolve(), jobs=count)
            tests.assert_called_once_with(self.root.resolve(), jobs=count)

    def test_cached_image_helper_forwards_default_and_explicit_worker_count(self):
        for count in (8, 3):
            with self.subTest(count=count), patch.object(build, 'run_foreground',
                    return_value=subprocess.CompletedProcess([], 0, 'all 1 passed')) as run:
                options = {} if count == 8 else {'jobs': count}
                self.assertEqual(build.check_manual_images(self.root, **options), 'all 1 passed')
            command = run.call_args.args[0]
            self.assertEqual(command[:5], ['uv', 'run', '--no-project', '--script', str(self.root.resolve() / 'tools/check_images.py')])
            self.assertEqual(command[command.index('--workers') + 1], str(count))

    def test_cached_image_helper_requires_a_successful_comparison_summary(self):
        for code, output in ((0, ''), (0, 'Done'), (0, '1 of 1 failed'), (1, 'all 1 passed')):
            with self.subTest(code=code, output=output), patch.object(build, 'run_foreground',
                    return_value=subprocess.CompletedProcess([], code, output)):
                with self.assertRaises(ValueError):
                    build.check_manual_images(self.root)

    def test_cached_image_child_cancellation_is_not_a_regular_failed_check(self):
        for code in (130, -signal.SIGINT):
            with self.subTest(code=code), patch.object(build, 'run_foreground',
                    return_value=subprocess.CompletedProcess([], code, 'Manual images interrupted')):
                with self.assertRaises(KeyboardInterrupt):
                    build.check_manual_images(self.root)

    def test_existing_links_are_idempotent_and_backups_are_preserved(self):
        source = self.write('source', 'new')
        target = self.write('destination', 'old')
        self.write('destination-orig', 'older')
        with contextlib.redirect_stdout(io.StringIO()):
            build.install_link(source, target, ask=lambda message: 'yes')
            build.install_link(source, target, ask=lambda message: self.fail('link already correct'))
        self.assertTrue(target.is_symlink())
        self.assertEqual((self.root / 'destination-orig').read_text(), 'older')
        self.assertEqual((self.root / 'destination-orig-2').read_text(), 'old')

    def test_failed_link_creation_restores_original_file(self):
        source = self.write('source', 'new')
        target = self.write('destination', 'old')
        with patch.object(Path, 'symlink_to', side_effect=OSError('cannot create link')):
            with self.assertRaisesRegex(OSError, 'cannot create link'):
                build.install_link(source, target, ask=lambda message: 'y')
        self.assertEqual(target.read_text(), 'old')

    def test_console_entry_point_executes_script_and_restores_import_path(self):
        spec = importlib.util.spec_from_file_location('webquiz_entry', ROOT / 'webquiz/webquiz_console.py')
        entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(entry)
        original_path = sys.path[:]
        with patch.object(entry.runpy, 'run_path') as run:
            entry.main()
        run.assert_called_once_with(str(ROOT / 'webquiz/webquiz.py'), run_name='__main__')
        self.assertEqual(sys.path, original_path)


class RunnerCancellationTests(unittest.TestCase):
    """Runner lifecycle checks need no documentation or external build tools."""
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='webquiz-runner-test-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        tests = self.root / 'tests'
        tests.mkdir()
        (tests / 'test_probe.py').write_text(
            'import unittest\nclass Probe(unittest.TestCase):\n'
            '    def test_probe(self): pass\n', encoding='utf-8')

    def test_interrupted_runner_never_reports_success_or_zero_test_failure(self):
        for code, interrupted in ((130, True), (0, True)):
            with self.subTest(code=code), redirect_stdout(io.StringIO()):
                def runner(command, **options):
                    Path(command[command.index('--report')+1]).write_text(json.dumps(
                        {'tests':0, 'failures':0, 'groups':1, 'interrupted':interrupted}))
                    process = MagicMock()
                    process.__enter__.return_value = process
                    process.__exit__.return_value = False
                    process.wait.return_value = code
                    return process
                with patch.object(build.subprocess, 'Popen', side_effect=runner):
                    with self.assertRaises(KeyboardInterrupt):
                        build.run_tests(self.root)

    def test_parent_interrupt_waits_for_child_cleanup_before_removing_report_directory(self):
        processes = []
        def runner(command, **options):
            report_path = Path(command[command.index('--report')+1])
            process = MagicMock()
            process.__enter__.return_value = process
            process.__exit__.return_value = False
            process.poll.return_value = None
            initial_waits = []
            def wait(timeout=None):
                self.assertIsNotNone(timeout, 'Native waits must permit Python console signal dispatch')
                if timeout == .1:
                    initial_waits.append(timeout)
                    if len(initial_waits) == 1:
                        raise subprocess.TimeoutExpired(command, timeout)
                    raise KeyboardInterrupt
                self.assertTrue(report_path.parent.is_dir())
                report_path.write_text(json.dumps({'interrupted':True}))
                return 130
            process.wait.side_effect = wait
            processes.append(process)
            return process
        with patch.object(build.subprocess, 'Popen', side_effect=runner):
            with self.assertRaises(KeyboardInterrupt):
                build.run_tests(self.root)
        expected = signal.CTRL_BREAK_EVENT if os.name == 'nt' else signal.SIGINT
        processes[0].send_signal.assert_called_once_with(expected)
        self.assertGreaterEqual(processes[0].wait.call_args_list.count(unittest.mock.call(timeout=.1)), 2)
        processes[0].wait.assert_any_call(timeout=5)

    def test_test_runner_sigbreak_handler_cleanup_and_restoration(self):
        # On POSIX an available real signal exercises the optional SIGBREAK
        # branch without pretending that a direct exception was a console event.
        optional = getattr(signal, 'SIGBREAK', None) or signal.SIGUSR1
        previous = {number: signal.getsignal(number) for number in (signal.SIGINT, optional)}
        prior_handlers = {signal.SIGINT: lambda *_: None, optional: lambda *_: None}
        try:
            for number, handler in prior_handlers.items():
                signal.signal(number, handler)
            with patch.object(signal, 'SIGBREAK', optional, create=True):
                for interrupted in (False, True):
                    with self.subTest(interrupted=interrupted):
                        processes = []
                        def runner(command, **options):
                            report = Path(command[command.index('--report')+1])
                            report.write_text(json.dumps({'tests':1, 'failures':0, 'groups':1}))
                            child = MagicMock()
                            child.__enter__.return_value = child
                            child.__exit__.return_value = False
                            child.poll.return_value = None
                            def assert_ignored(*args):
                                for number in (signal.SIGINT, optional):
                                    self.assertEqual(signal.getsignal(number), signal.SIG_IGN)
                            def wait(timeout=None):
                                if timeout == .1:
                                    self.assertEqual(signal.getsignal(optional), signal.default_int_handler)
                                    if interrupted:
                                        signal.getsignal(optional)(optional, None)
                                    return 0
                                self.assertEqual(timeout, 5)
                                assert_ignored()
                                self.assertTrue(report.parent.is_dir())
                                report.write_text(json.dumps({'interrupted':True}))
                                return 130
                            child.wait.side_effect = wait
                            child.send_signal.side_effect = assert_ignored
                            processes.append(child)
                            return child
                        with patch.object(build.subprocess, 'Popen', side_effect=runner):
                            if interrupted:
                                with self.assertRaises(KeyboardInterrupt):
                                    build.run_tests(self.root)
                            else:
                                self.assertIn('OK', build.run_tests(self.root))
                        for number, handler in prior_handlers.items():
                            self.assertIs(signal.getsignal(number), handler)
                        if interrupted:
                            expected = signal.CTRL_BREAK_EVENT if os.name == 'nt' else signal.SIGINT
                            processes[0].send_signal.assert_called_once_with(expected)
                            processes[0].wait.assert_any_call(timeout=5)
                        else:
                            processes[0].send_signal.assert_not_called()
        finally:
            for number, handler in previous.items():
                signal.signal(number, handler)


class PythonPackagingTests(unittest.TestCase):
    def test_python_metadata_separates_author_from_package_contact(self):
        metadata = dict(program='webquiz', version='1.2.3', authors='Example Author',
                        author_email='author@example.invalid', email='contact@example.invalid',
                        description='A quiz', url='https://example.invalid', license='GPL')
        for name in ('Example Maintainer', '', None):
            with self.subTest(name=name):
                if name is None:
                    metadata.pop('name', None)
                else:
                    metadata['name'] = name
                with patch.object(build, 'read_metadata', return_value=metadata), \
                        patch('setuptools.setup') as setup, \
                        patch('setuptools.find_packages', return_value=['webquiz']):
                    self.assertEqual(build.main(['egg_info']), 0)
                options = setup.call_args.kwargs
                self.assertEqual(options['author'], 'Example Author')
                self.assertEqual(options['author_email'], 'author@example.invalid')
                self.assertEqual(options['maintainer'], name or 'Example Author')
                self.assertEqual(options['maintainer_email'], 'contact@example.invalid')

    def test_package_paths_are_relative_and_caller_directory_is_restored(self):
        calls = []
        def setup(**options):
            calls.append((Path.cwd(), options))
        with tempfile.TemporaryDirectory() as temporary, contextlib.chdir(temporary):
            caller = Path.cwd()
            with patch('setuptools.setup', side_effect=setup), \
                    patch('setuptools.find_packages', return_value=['webquiz']):
                self.assertEqual(build.main(['egg_info']), 0)
            self.assertEqual(Path.cwd(), caller)
            self.assertEqual(calls[0][0], ROOT)
            self.assertEqual(calls[0][1]['package_dir'], {'': '.'})
            self.assertEqual(calls[0][1]['packages'], ['webquiz'])
            with patch('setuptools.setup', side_effect=RuntimeError('metadata failure')), \
                    patch('setuptools.find_packages', return_value=['webquiz']), \
                    self.assertRaisesRegex(RuntimeError, 'metadata failure'):
                build.main(['egg_info'])
            self.assertEqual(Path.cwd(), caller)


class ReleaseOptionsTests(unittest.TestCase):
    def test_shared_worker_default_and_override_reach_images_regressions_and_browsers(self):
        for flags, count in (([], 8), (['-w', '3'], 3)):
            with self.subTest(flags=flags), patch.object(build.docs, 'build_images', return_value=0) as images, \
                 patch.object(build, 'run_tests', return_value='tests passed') as tests, \
                 patch.object(build, 'check_browsers', return_value='browsers passed') as browsers, \
                 patch.object(build, 'release') as release, redirect_stdout(io.StringIO()):
                self.assertEqual(build.main(['release', '-i', '--tests', '--browsers', *flags]), 0)
            arguments = images.call_args.args[1]
            self.assertEqual(arguments[arguments.index('--workers') + 1], str(count))
            tests.assert_called_once_with(jobs=count)
            browsers.assert_called_once_with(ROOT, jobs=count)
            release.assert_not_called()

    def test_browser_only_action_forwards_shared_workers_without_packaging(self):
        for flags, count in (([], 8), (['-w', '3'], 3), (['--workers', '1'], 1)):
            with self.subTest(flags=flags), patch.object(build, 'check_browsers') as browsers, \
                 patch.object(build, 'release') as release, redirect_stdout(io.StringIO()):
                self.assertEqual(build.main(['release', '--browsers', *flags]), 0)
            browsers.assert_called_once_with(ROOT, jobs=count)
            release.assert_not_called()

    def test_browser_helper_forwards_default_and_explicit_workers_and_retains_failure(self):
        for count in (8, 3, 1):
            with self.subTest(count=count), patch('tools.check_browsers.run',
                    return_value=[{'passed': True}, {'passed': True}]) as run:
                options = {} if count == 8 else {'jobs': count}
                self.assertEqual(build.check_browsers(ROOT, **options), '2 browser checks passed')
            run.assert_called_once_with(ROOT, jobs=count)
        with patch('tools.check_browsers.run', return_value=[{'passed': False}, {'passed': True}]):
            with self.assertRaisesRegex(ValueError, '1 browser check'):
                build.check_browsers(ROOT, jobs=3)

    def test_common_workers_apply_to_image_only_and_manual_only_actions(self):
        with patch.object(build.docs, 'build_images', return_value=0) as images, redirect_stdout(io.StringIO()):
            self.assertEqual(build.main(['release', '-d', '-w', '3', 'answer-integer']), 0)
        images.assert_called_once_with(ROOT, ['--diff', '--quiet', '--summary', '--workers', '3', '--', 'answer-integer'])
        for flags, count in (([], 8), (['--workers', '3'], 3)):
            with self.subTest(flags=flags), patch.object(build.docs, 'main', return_value=0) as manual, \
                 redirect_stdout(io.StringIO()):
                self.assertEqual(build.main(['release', '--manual', *flags]), 0)
            manual.assert_called_once_with(['--all', '--quiet'], root=ROOT, image_workers=count)

    def test_release_help_is_generated_with_canonical_names_and_hidden_compatibility(self):
        with redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit) as result:
            build.main(['release', '--help'])
        self.assertEqual(result.exception.code, 0)
        text = output.getvalue()
        self.assertTrue(text.startswith('usage: check_release '), text)
        for option in ('-u, --update-images', '-d, --diff-images', '--initialise-images',
                       '-t, --themes', '--tests', '--image-workers N'):
            self.assertIn(option, text)
        self.assertRegex(text, r'-w(?: N)?, --workers N')
        for hidden in ('--jobs', '-b,', '-j ', '-t, --tests', 'setup.py release'):
            self.assertNotIn(hidden, text)

    def test_image_action_names_and_unique_prefixes_imply_images_without_packaging(self):
        cases = [
            (('--update-images', '--update', '--upd', '-u'), '--update', True),
            (('--initialise-images', '--initialise', '--init'), '--initialise', True),
            (('--diff-images', '--diff', '--dif', '-d'), None, False),
        ]
        for spellings, action, force in cases:
            for flag in spellings:
                with self.subTest(flag=flag), patch.object(build.docs, 'build_images', return_value=0) as images, \
                     patch.object(build, 'release') as release, \
                     patch.object(build, 'run_cdn_checks') as cdn, redirect_stdout(io.StringIO()):
                    self.assertEqual(build.main(['release', flag, 'answer-*']), 0)
                arguments = (['--force'] if force else []) + ['--diff', '--quiet', '--summary']
                if force:
                    arguments += ['--no-open', action]
                images.assert_called_once_with(ROOT, arguments + ['--workers', '8', '--', 'answer-*'])
                release.assert_not_called()
                cdn.assert_not_called()

    def test_theme_short_option_and_independent_regression_and_image_worker_counts(self):
        with patch.object(build.docs, 'build_themes') as themes, patch.object(build, 'run_tests') as tests, \
             patch.object(build, 'release') as release, redirect_stdout(io.StringIO()):
            self.assertEqual(build.main(['release', '-t']), 0)
        themes.assert_called_once_with(ROOT)
        tests.assert_not_called()
        release.assert_not_called()
        with patch.object(build.docs, 'build_images', return_value=0) as images, \
             patch.object(build, 'run_tests', return_value='3 tests; OK') as tests, \
             patch.object(build, 'release') as release, redirect_stdout(io.StringIO()):
            self.assertEqual(build.main(['release', '-d', '--tests', '-w', '3', '--image-workers', '6', 'theme-*']), 0)
        images.assert_called_once_with(ROOT, ['--diff', '--quiet', '--summary', '--workers', '6', '--', 'theme-*'])
        tests.assert_called_once_with(jobs=3)
        release.assert_not_called()

    def test_manual_forwards_separate_worker_counts_and_hidden_aliases_still_work(self):
        with patch.object(build.docs, 'main', return_value=0) as manual, \
             patch.object(build, 'run_tests', return_value='2 tests; OK') as tests, redirect_stdout(io.StringIO()):
            self.assertEqual(build.main(['release', '--manual', '--tests', '--workers', '2', '--image-workers', '7']), 0)
        manual.assert_called_once_with(['--all', '--quiet'], root=ROOT, image_workers=7)
        tests.assert_called_once_with(jobs=2)
        for flag in ('-j', '--jobs'):
            with self.subTest(flag=flag), patch.object(build, 'run_tests', return_value='2 tests; OK') as tests, \
                 redirect_stdout(io.StringIO()):
                self.assertEqual(build.main(['release', '--tests', flag, '2']), 0)
            tests.assert_called_once_with(jobs=2)
        with patch.object(build.docs, 'build_themes') as themes, redirect_stdout(io.StringIO()):
            self.assertEqual(build.main(['release', '-b']), 0)
        themes.assert_called_once_with(ROOT)

    def test_release_never_changes_the_version(self):
        # Versions are bumped and tagged with git bump before ./check_release.
        for arguments in (['--release'], ['-M'], ['--minor'], ['--patch'], ['--dry-run'], ['--resume'],
                          ['--message', 'Release'], ['--release-version', '6.0.0']):
            with self.subTest(arguments=arguments), redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as error:
                build.main(['release', *arguments])
            self.assertEqual(error.exception.code, 2)

    def test_report_uses_symbols_and_no_ansi_when_redirected(self):
        stream = io.StringIO()
        build.report('heading', 'Release checks', stream=stream)
        build.report('success', 'Python syntax', stream=stream)
        build.report('failure', 'Images changed\nReview the diff', stream=stream)
        build.report('warning', 'Forced build', stream=stream)
        build.report('skip', 'Tests skipped', stream=stream)
        output = stream.getvalue()
        self.assertIn('✓ Python syntax', output)
        self.assertIn('✗ Images changed\n    Review the diff', output)
        self.assertIn('! Forced build', output)
        self.assertIn('- Tests skipped', output)
        self.assertNotIn('SUCCESS', output)
        self.assertNotIn('FAILURE', output)
        self.assertNotIn('\033[', output)

    def test_report_uses_forest_green_and_resets_terminal_colours(self):
        class Terminal(io.StringIO):
            def isatty(self):
                return True
        stream = Terminal()
        build.report('success', 'Python syntax', stream=stream)
        build.report('failure', 'Images changed', stream=stream)
        self.assertIn('\033[1;38;2;34;139;34m✓\033[0m\033[39m\033[49m Python syntax', stream.getvalue())
        self.assertIn('\033[1;31m✗\033[0m\033[39m\033[49m Images changed', stream.getvalue())
        stream.seek(0)
        stream.truncate()
        build.report('failure', '\033[31mNested tool error', stream=stream)
        build.report('success', 'Passed', stream=stream)
        self.assertNotIn('\033[31mNested', stream.getvalue())
        self.assertIn('\033[1;31m✗\033[0m\033[39m\033[49m Nested tool error', stream.getvalue())
        self.assertIn('\033[1;38;2;34;139;34m✓\033[0m\033[39m\033[49m Passed', stream.getvalue())
        self.assertTrue(stream.getvalue().endswith('Passed\033[0m\033[39m\033[49m\n'))
        class AsciiStream(io.StringIO):
            encoding = 'ascii'
        stream = AsciiStream()
        build.report('success', 'Passed', stream=stream)
        build.report('failure', 'Failed', stream=stream)
        self.assertEqual(stream.getvalue(), '  + Passed\n  x Failed\n')

    def test_long_results_wrap_below_their_heading_within_terminal_width(self):
        stream = io.StringIO()
        path = '/a/very/long/path/' + 'quiz-' * 20 + '.tex'
        message = 'Manual checks: PDF is older than ' + path + '; rebuild it.'
        with patch.object(build.shutil, 'get_terminal_size', return_value=os.terminal_size((48, 24))):
            build.report('failure', message, stream=stream)
        lines = stream.getvalue().splitlines()
        self.assertEqual(lines[0], '  ✗ Manual checks')
        self.assertTrue(all(line.startswith('    ') for line in lines[1:]))
        self.assertTrue(all(len(line) <= 47 for line in lines))
        self.assertIn(''.join(path.split()), ''.join(stream.getvalue().split()))

    def test_explicit_heading_and_nested_diagnostics_keep_their_indentation(self):
        stream = io.StringIO()
        details = ('Checking assets at https://example.invalid/releases/1.2.3\n'
                   '✗ javascript/webquiz.js: published content differs from the checkout; '
                   'publish matching assets under a fresh tag or commit\n'
                   '  Expected: abcdef0123456789')
        with patch.object(build.shutil, 'get_terminal_size', return_value=os.terminal_size((48, 24))):
            build.report('failure', 'Published CDN assets and browser', details=details, stream=stream)
        lines = stream.getvalue().splitlines()
        self.assertEqual(lines[0], '  ✗ Published CDN assets and browser')
        self.assertTrue(all(len(line) <= 47 for line in lines))
        child = next(index for index, line in enumerate(lines) if line.startswith('    ✗ javascript/'))
        self.assertTrue(lines[child + 1].startswith('      '))
        self.assertEqual(lines[-1], '      Expected: abcdef0123456789')

    def test_child_results_keep_equal_indent_and_long_explicit_heading_wraps(self):
        stream = io.StringIO()
        with patch.object(build.shutil, 'get_terminal_size', return_value=os.terminal_size((28, 24))):
            build.report('failure', 'Published CDN assets and browser', details='  ✗ one\n  ✗ two', stream=stream)
        lines = stream.getvalue().splitlines()
        self.assertTrue(all(len(line) <= 27 for line in lines))
        self.assertEqual(lines[-2:], ['    ✗ one', '    ✗ two'])
        self.assertTrue(lines[1].startswith('    '))

    def test_long_free_form_messages_get_a_short_heading(self):
        stream = io.StringIO()
        message = 'A failure without a label ' + 'many details ' * 12
        with patch.object(build.shutil, 'get_terminal_size', return_value=os.terminal_size((40, 24))):
            build.report('failure', message, stream=stream)
        lines = stream.getvalue().splitlines()
        self.assertEqual(lines[0], '  ✗ Check failed')
        self.assertTrue(all(len(line) < 40 for line in lines))
        self.assertTrue(all(line.startswith('    ') for line in lines[1:]))

    def test_nested_grey_and_hyperlink_styles_cannot_leak_between_lines(self):
        class Terminal(io.StringIO):
            def isatty(self):
                return True
        stream = Terminal()
        reset = '\033[0m\033[39m\033[49m'
        message = ('PDF check: \033[2;90mMuted child output\n' + 'extra details ' * 8 + '\x9b90m' +
                   '\033]8;;https://example.invalid\033\\link\033]8;;\033\\')
        with patch.object(build.shutil, 'get_terminal_size', return_value=os.terminal_size((45, 24))):
            build.report('failure', message, stream=stream)
            build.report('success', 'Passed', color_text=True, stream=stream)
            build.report('progress', 'Next check', stream=stream)
        output = stream.getvalue()
        self.assertNotIn('\033[2;90m', output)
        self.assertNotIn('\033]8', output)
        self.assertNotIn('\x9b90m', output)
        for line in output.splitlines():
            self.assertTrue(line.startswith(reset), repr(line))
            self.assertTrue(line.endswith(reset), repr(line))
        self.assertIn(reset + '  …' + reset + ' Next check' + reset, output)

    def test_cdn_shortcut_checks_preview_without_packaging(self):
        with patch.object(build, 'check_cdn', return_value='assets and browser passed') as cdn,              patch.object(build, 'release') as release, redirect_stdout(io.StringIO()):
            self.assertEqual(build.main(['release', '--check-cdn', '--cdn-url', 'https://host/commit']), 0)
        cdn.assert_called_once_with(ROOT, 'https://host/commit')
        release.assert_not_called()

    def test_cdn_preview_and_skip_options_cannot_leak_into_an_unintended_action(self):
        for arguments in (['--cdn-url', 'https://host'], ['--skip-cdn'], ['--check-cdn', '-i'],
                          ['--check-cdn', '--check-only'], ['--check-cdn', '--skip-tests']):
            with self.subTest(arguments=arguments), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as failure:
                    build.main(['release', *arguments])
                self.assertEqual(failure.exception.code, 2)
        with patch.object(build, 'release', return_value=True) as release:
            self.assertEqual(build.main(['release', '--check-only', '--skip-cdn']), 0)
        self.assertTrue(release.call_args.kwargs['skip_cdn'])

    def test_images_flag_rebuilds_with_diffs_and_never_packages(self):
        for flag in ['-i', '--images']:
            with self.subTest(flag=flag), \
                 patch.object(build.docs, 'run_foreground', return_value=subprocess.CompletedProcess([], 0)) as run, \
                 patch.object(build, 'release') as release, \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(build.main(['release', flag]), 0)
                run.assert_called_once_with(['uv', 'run', '--no-project', '--script', str(ROOT / 'tools/check_images.py'), '--force', '--diff', '--quiet', '--summary', '--no-open', '--workers', '8'],
                                            cwd=ROOT, check=False)
                release.assert_not_called()

    def test_combined_images_tests_runs_tests_even_when_images_differ(self):
        with patch.object(build.docs, 'run_foreground', return_value=subprocess.CompletedProcess([], 1)), \
             patch.object(build, 'run_tests', return_value='Ran 57 tests; OK') as tests, \
             patch.object(build, 'release') as release, contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(build.main(['release', '-i', '--tests']), 1)
        tests.assert_called_once_with(jobs=8)
        release.assert_not_called()
        self.assertNotIn('✗ Image generation/comparison', output.getvalue()) # child prints its own summary
        self.assertIn('✗ Some checks failed.', output.getvalue())
        self.assertNotIn('✓ All tests passed.', output.getvalue())
        self.assertEqual(output.getvalue().count('Test outcome'), 1)

    def test_manual_and_images_only_rebuild_images_once(self):
        with patch.object(build.docs, 'main', return_value=0) as manual, \
             patch.object(build.docs, 'build_images') as images, \
             patch.object(build, 'release') as release, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(build.main(['release', '-mi']), 0)
        manual.assert_called_once_with(['--all', '--quiet'], root=ROOT, image_workers=8)
        images.assert_not_called()
        release.assert_not_called()

    def test_interrupted_images_stop_following_tests_and_pdf_builds(self):
        for status in (130, -2):
            with self.subTest(status=status), \
                 patch.object(build.docs, 'build_images', return_value=status), \
                 patch.object(build.docs, 'build_pdf') as pdf, \
                 patch.object(build, 'run_tests') as tests, \
                 patch.object(build, 'release') as release, redirect_stdout(io.StringIO()):
                self.assertEqual(build.main(['release', '-ip', '--tests']), 130)
            pdf.assert_not_called()
            tests.assert_not_called()
            release.assert_not_called()

    def test_interrupted_manual_does_not_start_regression_tests(self):
        with patch.object(build.docs, 'main', return_value=130), \
             patch.object(build, 'run_tests') as tests, \
             patch.object(build, 'release') as release, redirect_stdout(io.StringIO()):
            self.assertEqual(build.main(['release', '-m', '--tests']), 130)
        tests.assert_not_called()
        release.assert_not_called()

    def test_image_modes_forward_explicit_selections_and_reference_actions(self):
        cases = [
            (['--diff', 'theme-default'], ['--diff', '--quiet', '--summary', '--', 'theme-default']),
            (['-d', '--image-workers', '8', 'theme-*'], ['--diff', '--quiet', '--summary', '--workers', '8', '--', 'theme-*']),
            (['--diff', '--no-open'], ['--diff', '--quiet', '--summary', '--no-open']),
            (['-i', 'french', 'choice-.*'], ['--force', '--diff', '--quiet', '--summary', '--no-open', '--', 'french', 'choice-.*']),
            (['--images', '--diff', 'answer-integer'], ['--diff', '--quiet', '--summary', '--', 'answer-integer']),
            (['--update-images', 'french'], ['--force', '--diff', '--quiet', '--summary', '--no-open', '--update', '--', 'french']),
            (['--initialise-images', 'quiz with spaces'],
             ['--force', '--diff', '--quiet', '--summary', '--no-open', '--initialise', '--', 'quiz with spaces']),
            (['--check-images'], ['--check-only', '--quiet', '--summary']),
            (['--check-images', '--no-open'], ['--check-only', '--quiet', '--summary']),
            (['--check-images', '-d', 'answer-*'], ['--check-only', '--diff', '--quiet', '--summary', '--', 'answer-*']),
            (['--list-images', 'french'], ['--list', '--', 'french']),
            # A literal selector must not become an option in the child process.
            (['-i', '--', '--update'], ['--force', '--diff', '--quiet', '--summary', '--no-open', '--', '--update']),
        ]
        for arguments, forwarded in cases:
            if '--list-images' not in arguments and '--workers' not in forwarded:
                at = forwarded.index('--') if '--' in forwarded else len(forwarded)
                forwarded = forwarded[:at] + ['--workers', '8'] + forwarded[at:]
            with self.subTest(arguments=arguments), \
                 patch.object(build.docs, 'build_images', return_value=0) as images, \
                 patch.object(build, 'release') as release, \
                 patch.object(build, 'run_cdn_checks') as cdn, \
                 patch.object(build, 'check_dependency_versions') as dependencies, redirect_stdout(io.StringIO()):
                self.assertEqual(build.main(['release', *arguments]), 0)
                images.assert_called_once_with(ROOT, forwarded)
                release.assert_not_called()
                cdn.assert_not_called()
                dependencies.assert_not_called()

    def test_image_selection_and_modifier_errors_precede_all_mutations(self):
        invalid = [
            ['french'], ['--no-open'], ['--image-workers', '8'],
            ['--check-images', '--update'], ['--list-images', '--initialise'],
            ['--list-images', '--diff'], ['--images', '--update', '--initialise'],
            ['--images', '--check-images'], ['--list-images', '--check-images'],
            ['--manual', '-i', 'french'], ['--manual', '-iu'],
            ['--manual', '-i', '--initialise'], ['--manual', '--check-images'],
            ['--manual', '--list-images'], ['--check-cdn', '--check-images'],
            ['--check-dependencies', '--list-images'],
            ['--diff', '--image-workers', '0'], ['--diff', '--image-workers', '-1'],
            ['--list-images', '--image-workers', '8'], ['--list-images', '--no-open'],
            ['--diff', '--check-only'], ['--diff', '--force'], ['--diff', '--minify'],
            ['--diff', '--check-cdn'], ['--diff', '--check-dependencies'],
        ]
        for mode in ('--images', '--check-images', '--list-images'):
            invalid.extend([[mode, flag] for flag in ('--check-only', '--force', '--skip-tests', '--minify')])
        for arguments in invalid:
            with self.subTest(arguments=arguments), contextlib.ExitStack() as stack:
                mutations = [stack.enter_context(patch.object(owner, name)) for owner, name in (
                    (build.docs, 'build_images'), (build.docs, 'main'), (build.docs, 'generate_sources'),
                    (build.docs, 'build_themes'), (build.docs, 'build_pdf'), (build.assets, 'build_assets'),
                    (build, 'release'), (build, 'run_tests'), (build, 'run_cdn_checks'),
                    (build, 'check_dependency_versions'))]
                stack.enter_context(redirect_stderr(io.StringIO()))
                stack.enter_context(redirect_stdout(io.StringIO()))
                with self.assertRaises(SystemExit) as error:
                    build.main(['release', *arguments])
                self.assertEqual(error.exception.code, 2)
                for mutation in mutations:
                    mutation.assert_not_called()

    def test_image_checks_and_listing_propagate_nonzero_without_packaging(self):
        for mode in ('--check-images', '--list-images'):
            with self.subTest(mode=mode), patch.object(build.docs, 'build_images', return_value=1), \
                 patch.object(build, 'release') as release, redirect_stdout(io.StringIO()) as output:
                self.assertEqual(build.main(['release', mode]), 1)
                self.assertIn('Some checks failed.', output.getvalue())
                release.assert_not_called()

    def test_cached_image_failure_still_runs_selected_tests_and_workers(self):
        with patch.object(build.docs, 'build_images', return_value=1) as images, \
             patch.object(build, 'run_tests', return_value='4 tests; OK') as tests, \
             patch.object(build, 'release') as release, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(build.main(['release', '--check-images', '--tests', '--workers', '2', 'french']), 1)
        images.assert_called_once_with(ROOT, ['--check-only', '--quiet', '--summary', '--workers', '2', '--', 'french'])
        tests.assert_called_once_with(jobs=2)
        release.assert_not_called()
        self.assertEqual(output.getvalue().count('Test outcome'), 1)

    def test_plain_manual_images_with_explicit_diff_build_only_once(self):
        with patch.object(build.docs, 'main', return_value=0) as manual, \
             patch.object(build.docs, 'build_images') as images, redirect_stdout(io.StringIO()):
            self.assertEqual(build.main(['release', '-mid']), 0)
        manual.assert_called_once_with(['--all', '--quiet'], root=ROOT, show_diffs=True, image_workers=8)
        images.assert_not_called()

    def test_manual_forwards_explicit_image_workers_and_viewer_choice(self):
        for flags, expected in (
                (['-md', '--image-workers', '8'], {'show_diffs': True, 'image_workers': 8}),
                (['-md', '--image-workers', '8', '--no-open'], {'image_workers': 8})):
            with self.subTest(flags=flags), patch.object(build.docs, 'main', return_value=0) as manual, \
                 patch.object(build.docs, 'build_images') as images, redirect_stdout(io.StringIO()):
                self.assertEqual(build.main(['release', *flags]), 0)
            manual.assert_called_once_with(['--all', '--quiet'], root=ROOT, **expected)
            images.assert_not_called()

    def test_check_only_remains_a_full_release_check(self):
        with patch.object(build, 'release', return_value=True) as release, \
             patch.object(build.docs, 'build_images') as images:
            self.assertEqual(build.main(['release', '--check-only', '--skip-cdn']), 0)
        self.assertTrue(release.call_args.kwargs['check_only'])
        self.assertTrue(release.call_args.kwargs['skip_cdn'])
        images.assert_not_called()

    def test_direct_docs_failures_and_explicit_image_updates_are_forwarded(self):
        with patch.object(build.docs, 'main', return_value=1) as docs, \
             patch.object(build, 'release') as release:
            self.assertEqual(build.main(['docs', '--generated']), 1)
        docs.assert_called_once_with(['--generated'], root=ROOT)
        release.assert_not_called()
        with patch.object(build.docs, 'build_images', return_value=0) as images:
            self.assertEqual(build.main(['images', '--update', '--diff', 'french']), 0)
        images.assert_called_once_with(ROOT, ['--update', '--diff', 'french'])

    def test_pdf_generated_and_themes_shortcuts_share_the_python_builder(self):
        with patch.object(build.docs, 'generate_sources') as sources, \
             patch.object(build.docs, 'build_themes') as themes, \
             patch.object(build.docs, 'build_pdf') as pdf, \
             patch.object(build.docs, 'build_images') as images, \
             patch.object(build, 'release') as release, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(build.main(['release', '-gtp']), 0)
        sources.assert_called_once_with(ROOT)
        themes.assert_called_once_with(ROOT)
        pdf.assert_called_once_with(ROOT)
        images.assert_not_called()
        release.assert_not_called()

    def test_direct_docs_and_images_commands_forward_their_options(self):
        with patch.object(build.docs, 'main', return_value=0) as docs:
            self.assertEqual(build.main(['docs', '--generated']), 0)
        docs.assert_called_once_with(['--generated'], root=ROOT)
        with patch.object(build.docs, 'build_images', return_value=1) as images:
            self.assertEqual(build.main(['images', '--workers', '2', 'french']), 1)
        images.assert_called_once_with(ROOT, ['--workers', '2', 'french'])

    def test_images_cannot_be_mixed_with_packaging_options(self):
        for flag in ['--check-only', '--force', '--skip-tests', '--minify']:
            with self.subTest(flag=flag), patch.object(build.docs, 'run_foreground') as run, \
                 contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    build.main(['release', '-i', flag])
                self.assertEqual(error.exception.code, 2)
                run.assert_not_called()

    def test_setup_can_load_build_helpers_with_an_isolated_python_path(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, '-I', str(ROOT / 'setup.py'), 'release', '--help'],
                                    cwd=directory, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('-i, --images', result.stdout)

    def test_check_release_wrapper_forwards_options_from_another_directory(self):
        for name in ('check_release',):
            with self.subTest(wrapper=name), tempfile.TemporaryDirectory() as directory:
                result = subprocess.run(['sh', str(ROOT / name), '--help'], cwd=directory,
                                        text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('-i, --images', result.stdout)
            self.assertIn('-p, --pdf', result.stdout)



class CompactReportTests(unittest.TestCase):
    def test_headings_have_only_a_leading_separator(self):
        output = io.StringIO()
        build.report('heading', 'Running prerelease checks for WebQuiz', stream=output)
        build.report('heading', 'Release metadata', stream=output)
        build.report('success', 'Metadata', stream=output)
        self.assertEqual(output.getvalue(), '\nRunning prerelease checks for WebQuiz\n\nRelease metadata\n  ✓ Metadata\n')

    def test_failed_release_has_one_outcome_heading_for_summary_and_archive(self):
        with patch.object(build, 'check_release', return_value=['a failure']), \
             patch.object(build, 'build_ctan_package') as package, redirect_stdout(io.StringIO()) as output:
            self.assertFalse(build.release())
        self.assertEqual(output.getvalue().count('Test outcome'),1)
        self.assertIn('\nTest outcome\n  ✗ 1 release check(s) failed.\n  ✗ Archive not created.',output.getvalue())
        package.assert_not_called()

    def test_cdn_rows_are_single_lines_and_details_stay_in_the_log(self):
        rows=[dict(name='CDN css/webquiz-blue.css',passed=True,summary='matches checkout',detail='exact'),
              dict(name='CDN javascript/webquiz.js',passed=False,summary='differs from checkout',detail='SHA256 local abc, remote def; publish matching assets'),
              dict(name='CDN browser',passed=False,summary='not run (asset verification failed)',detail='Requires exact assets')]
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            def run(command,**options):
                report=Path(command[command.index('--report')+1])
                report.write_text(json.dumps({'results':rows}))
                return subprocess.CompletedProcess(command,1,'verbose subprocess output\n','')
            with patch.object(build.subprocess,'run',side_effect=run), redirect_stdout(io.StringIO()) as output:
                self.assertIsNotNone(build.run_cdn_checks(root))
            self.assertEqual(output.getvalue().splitlines(),[
                '  ✓ CDN css/webquiz-blue.css: matches checkout',
                '  ✗ CDN javascript/webquiz.js: differs from checkout',
                '  ✗ CDN browser: not run (asset verification failed)'])
            log=(root/'tests/.check-test-logs/published-web-assets.log').read_text()
            self.assertIn('SHA256 local abc',log)
            self.assertIn('verbose subprocess output',log)

    def test_cdn_fails_cleanly_if_no_structured_report_is_created(self):
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(build.subprocess,'run',return_value=subprocess.CompletedProcess([],1,'uv failed','')), \
             redirect_stdout(io.StringIO()) as output:
            self.assertIsNotNone(build.run_cdn_checks(Path(temporary)))
        self.assertEqual(len(output.getvalue().splitlines()),2)
        self.assertIn('CDN browser: not run',output.getvalue())

    def test_compact_rows_do_not_wrap_even_at_narrow_terminal_widths(self):
        output=io.StringIO()
        with patch.object(build.shutil,'get_terminal_size',return_value=os.terminal_size((35,24))):
            build.report('failure','CDN javascript/webquiz.js: '+ 'long diagnostic '*12,stream=output,single_line=True)
        self.assertEqual(len(output.getvalue().splitlines()),1)
        self.assertLessEqual(len(output.getvalue().strip('\n')),34)


if __name__ == '__main__':
    unittest.main()
