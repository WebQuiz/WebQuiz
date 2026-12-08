"""Configuration selection, literal text values and recoverable CLI startup."""
from contextlib import chdir, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'webquiz'))
SPEC = importlib.util.spec_from_file_location('webquiz_settings_cli', ROOT / 'webquiz/webquiz.py')
cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cli)

# Each subprocess uses real argument parsing, config reading/writing and exit
# handling. Expanduser is isolated without changing the user's HOME variable.
HARNESS = r'''
import os,runpy,subprocess,sys
from pathlib import Path
from unittest.mock import patch
source, home, missing, *arguments = sys.argv[1:]
sys.path.insert(0,str(Path(source).parent))
expanduser=os.path.expanduser
run=subprocess.run
check_output=subprocess.check_output
def expand(path):
    value=os.fspath(path)
    if value=='~':return home
    if value.startswith('~/'):return str(Path(home)/value[2:])
    return expanduser(value)
def check(command,*args,**kwargs):
    if missing=='yes' and command[0]=='kpsewhich':raise FileNotFoundError('kpsewhich is unavailable')
    return check_output(command,*args,**kwargs)
def execute(command,*args,**kwargs):
    if missing=='yes' and command[0] in ('kpsewhich','make4ht','pdflatex'):
        raise FileNotFoundError(command[0]+' is unavailable')
    return run(command,*args,**kwargs)
sys.argv=['webquiz',*arguments]
with patch('os.path.expanduser',side_effect=expand),patch('subprocess.check_output',side_effect=check),patch('subprocess.run',side_effect=execute):
    runpy.run_path(source,run_name='__main__')
'''


class SettingsRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='webquiz-settings-recovery-')
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.home = self.directory / 'personal'
        self.home.mkdir()

    def run_cli(self, *arguments, missing_tools=False, source=None):
        return subprocess.run([sys.executable, '-c', HARNESS,
                str(source or ROOT / 'webquiz/webquiz.py'), str(self.home),
                'yes' if missing_tools else 'no', *map(str,arguments)],
            cwd=self.directory, text=True, errors='replace', capture_output=True,
            env={**os.environ, 'PYTHONDONTWRITEBYTECODE':'1'}, timeout=30)

    def test_bare_settings_and_reserved_queries_keep_their_existing_meanings(self):
        for arguments in (('--settings',), ('--settings', 'all'),
                          ('--settings', 'help'), ('--settings', 'verbose')):
            with self.subTest(arguments=arguments):
                result = self.run_cli(*arguments, missing_tools=True)
                self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
                self.assertIn('theme', result.stdout)
                self.assertNotIn('Effective settings for', result.stdout)

    def test_settings_filenames_are_not_interpreted_as_setting_names(self):
        for name in ('missing.tex', 'missing', './theme', 'missing folder/quiz.tex'):
            with self.subTest(name=name):
                result = self.run_cli('--settings', name, missing_tools=True)
                expected = (self.directory/name).resolve()
                if not expected.suffix:
                    expected = expected.with_name(expected.name+'.tex')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('cannot read file '+str(expected), result.stdout)
                self.assertNotIn('unknown setting', result.stdout)

    def test_setting_queries_or_updates_with_filenames_fail_without_writing_rc(self):
        personal = self.home/'.webquizrc'
        personal.write_text('theme = fresh\n')
        for name in ('theme', 'theme=blue', 'all'):
            with self.subTest(name=name):
                result = self.run_cli('--settings', name, 'quiz.tex')
                self.assertEqual(result.returncode, 2)
                self.assertIn('--settings cannot combine a setting query or update with quiz filenames', result.stderr)
                self.assertEqual(personal.read_text(), 'theme = fresh\n')

    def test_diagnostics_without_a_file_still_shows_the_build_hint(self):
        result = self.run_cli('--diagnostics', missing_tools=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn('For an end-to-end local build check, use webquiz --diagnostics QUIZ.tex.', result.stdout)

    def test_missing_explicit_rcfile_never_reads_or_writes_the_personal_file(self):
        personal = self.home / '.webquizrc'
        personal.write_text('theme = fresh\n')
        missing = self.directory / 'missing' / 'selected.rc'
        for setting in ('theme', 'theme=blue'):
            with self.subTest(setting=setting):
                result = self.run_cli('--rcfile', missing, '--settings', setting)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn(str(missing), result.stdout)
                self.assertEqual(personal.read_text(), 'theme = fresh\n')
                self.assertFalse(missing.exists())
        personal.unlink()
        result = self.run_cli('--rcfile', missing, '--settings', 'theme=blue')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(personal.exists())

    def test_missing_quiz_paths_report_the_filename_without_an_internal_error(self):
        for name in ('absent.tex', 'absent', 'missing directory/quiz.tex',
                     'missing directory/quiz', 'missing directory/quiz.xml'):
            with self.subTest(name=name):
                result = self.run_cli(name, missing_tools=True)
                expected = self.directory.resolve() / name
                if not expected.suffix:
                    expected = expected.with_name(expected.name + '.tex')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('cannot read file ' + str(expected), result.stdout)
                self.assertNotIn('unknown problem', result.stdout + result.stderr)
                self.assertNotIn('Traceback', result.stdout + result.stderr)
                self.assertFalse(expected.parent.exists() if '/' in name else expected.exists())

    def test_a_root_directory_is_reported_as_an_unreadable_quiz(self):
        root = Path(self.directory.anchor)
        result = self.run_cli(root, missing_tools=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('cannot read file ' + str(root), result.stdout)
        self.assertNotIn('unknown problem', result.stdout + result.stderr)

    def test_explicit_configuration_bypasses_a_broken_personal_file(self):
        personal = self.home / '.webquizrc'
        personal.write_text('old-removed-setting = true\n')
        selected = self.directory / 'selected.rc'
        selected.write_text('theme = fresh\n')
        result = self.run_cli('--rcfile', selected, '--settings', 'theme')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), 'fresh')
        result = self.run_cli('--rcfile', selected, '--settings', 'theme=vibrant')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_cli('--rcfile', selected, '--settings', 'theme')
        self.assertEqual(result.stdout.strip(), 'vibrant')
        self.assertEqual(personal.read_text(), 'old-removed-setting = true\n')

    def test_explicit_configuration_is_independent_of_personal_defaults(self):
        (self.home / '.webquizrc').write_text('theme = fresh\nfeedback = false\n')
        selected = self.directory / 'selected.rc'
        selected.write_text('theme = blue\n')
        result = self.run_cli('--rcfile', selected, '--settings', 'feedback')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), 'True')

    def test_help_version_and_shorthelp_ignore_a_broken_personal_file(self):
        (self.home / '.webquizrc').write_text('unknown-setting = true\n')
        for argument in ('--help','--shorthelp','--version'):
            with self.subTest(argument=argument):
                result = self.run_cli(argument, missing_tools=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn('unknown-setting', result.stdout)
                self.assertNotIn('Traceback', result.stderr)

    def test_diagnostics_report_missing_tools_and_survive_a_broken_config(self):
        (self.home / '.webquizrc').write_text('unknown-setting = true\n')
        result = self.run_cli('--diagnostics', missing_tools=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('showing factory settings', result.stdout)
        self.assertIn('WebQuiz diagnostics', result.stdout)
        for tool in ('Kpsewhich','Make4ht','TeX'):
            self.assertRegex(result.stdout, tool + r':\s+unavailable')
        self.assertIn('WebQuiz: ' + cli.metadata.version, result.stdout)
        self.assertNotIn('Traceback', result.stderr)

    def test_diagnostics_show_effective_defaults_and_the_transient_url_override(self):
        source=self.home/'.webquizrc'
        source.write_text('webquiz-url = \n')
        result=self.run_cli('--diagnostics',missing_tools=True)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('https://cdn.jsdelivr.net/gh/WebQuiz/WebQuiz@'+cli.metadata.version,result.stdout)
        result=self.run_cli('--diagnostics','--webquiz-url','/preview',missing_tools=True)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertRegex(result.stdout,r'webquiz-url\s+= /preview')
        self.assertEqual(source.read_text(),'webquiz-url = \n')

    def test_metadata_recovery_also_works_for_an_installed_script_without_ini(self):
        installed = self.directory / 'installed' / 'scripts'
        installed.mkdir(parents=True)
        for path in (ROOT/'webquiz').glob('*.py'):
            shutil.copy2(path, installed/path.name)
        source = installed / 'webquiz.py'
        for arguments in (['--help'],['--diagnostics']):
            with self.subTest(arguments=arguments):
                result = self.run_cli(*arguments, source=source, missing_tools=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn('Traceback', result.stderr)
        result = self.run_cli('--diagnostics', source=source, missing_tools=True)
        self.assertIn('Cannot read webquiz.ini', result.stdout)
        self.assertIn('WebQuiz: unknown', result.stdout)

    def test_saved_text_values_round_trip_hashes_quotes_backslashes_and_unicode(self):
        values = {
            'department': 'Laboratory #1',
            'institution': 'Université d’été = Faculty #2',
            'breadcrumbs': 'A "quoted" value with \\path # detail',
            'webquiz-url': 'https://example.org/caf%C3%A9/?x=1&y=2#section # literal',
        }
        for name,value in values.items():
            with self.subTest(name=name):
                result = self.run_cli('--settings', name+'='+value)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                result = self.run_cli('--settings', name)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(result.stdout.strip(), value)
        stored = (self.home/'.webquizrc').read_text()
        self.assertIn('"Laboratory #1"', stored)

    def test_quoted_text_and_legacy_inline_comments_are_both_supported(self):
        (self.home/'.webquizrc').write_text(
            '# comment with =\n'
            'department = "Laboratory #1" # visible comment\n'
            'theme = blue # visible comment\n'
            'webquiz-url = https://example.org/assets?v=6#content # comment\n')
        for name,expected in [('department','Laboratory #1'),('theme','blue'),
                              ('webquiz-url','https://example.org/assets?v=6#content')]:
            with self.subTest(name=name):
                result = self.run_cli('--settings', name)
                self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
                self.assertEqual(result.stdout.strip(),expected)

    def test_malformed_quoted_value_fails_without_rewriting_the_file(self):
        source = self.home/'.webquizrc'
        text = 'department = "Laboratory #1" trailing garbage\n'
        source.write_text(text)
        result = self.run_cli('--settings','theme=blue')
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(source.read_text(),text)

    def test_loaded_relative_config_keeps_its_destination_after_changing_directory(self):
        source=self.directory/'selected.rc'
        source.write_text('theme = blue\n')
        other=self.directory/'other'
        other.mkdir()
        with chdir(self.directory):
            settings=cli.WebQuizSettings(rcfile='selected.rc')
        with chdir(other),redirect_stdout(io.StringIO()):
            settings['department']='Laboratory #1'
            settings.write_webquizrc(interactive=False)
        self.assertFalse((other/'selected.rc').exists())
        self.assertEqual(cli.WebQuizSettings(rcfile=str(source))['department'],'Laboratory #1')

    def test_failed_atomic_save_retains_the_previous_config_and_cleans_temporary(self):
        source = self.directory/'selected.rc'
        text='department = "Laboratory #1"\n'
        source.write_text(text)
        settings = cli.WebQuizSettings(rcfile=str(source))
        settings['theme']='blue'
        with patch.object(cli.os,'replace',side_effect=OSError('cannot replace config')), \
             redirect_stdout(io.StringIO()),self.assertRaises(SystemExit):
            settings.write_webquizrc(interactive=False)
        self.assertEqual(source.read_text(),text)
        self.assertFalse(list(self.directory.glob('.selected.rc-*')))

    @unittest.skipUnless(hasattr(os,'symlink'),'symlinks are unavailable')
    def test_atomic_save_retains_a_personal_config_symlink(self):
        target=self.directory/'selected.rc'
        target.write_text('theme = blue\n')
        target.chmod(0o640)
        link=self.home/'.webquizrc'
        link.symlink_to(target)
        result=self.run_cli('--settings','department=Laboratory #1')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertTrue(link.is_symlink())
        self.assertEqual(target.stat().st_mode & 0o777,0o640)
        settings=cli.WebQuizSettings(rcfile=str(target))
        self.assertEqual(settings['department'],'Laboratory #1')


if __name__=='__main__':
    unittest.main()
