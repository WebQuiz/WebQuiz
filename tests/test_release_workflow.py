"""Release publication against isolated local Git remotes, without GitHub writes."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools import webquiz_release as workflow


FAKE_GITBUMP = r'''import argparse, json, re, subprocess
from pathlib import Path
import sys
parser = argparse.ArgumentParser()
levels = parser.add_mutually_exclusive_group()
for flag, name in [('-m', 'minor'), ('-M', 'major'), ('-p', 'patch')]:
    levels.add_argument(flag, dest='level', action='store_const', const=name)
parser.add_argument('--inifile', required=True)
parser.add_argument('--debug', action='store_true')
parser.add_argument('message', nargs='*')
options = parser.parse_args()
with Path(__file__).with_suffix('.calls').open('a') as file:
    file.write(json.dumps(sys.argv[1:]) + '\n')
path = Path(options.inifile)
values = dict(line.split('=', 1) for line in path.read_text().splitlines()
              if '=' in line and not line.lstrip().startswith('#'))
values = {key.strip(): value.strip() for key, value in values.items()}
current = values['version']
parts = [int(value) for value in current.split('-')[0].split('.')]
if '-' not in current:
    level = {'major': 0, 'minor': 1, 'patch': 2}[options.level or 'patch']
    parts[level] += 1
    for index in range(level + 1, 3): parts[index] = 0
version = '.'.join(map(str, parts))
tag = 'v' + version
update = 'Updated webquiz version to ' + tag
message = ' '.join(options.message)
commit_message = update + ': ' + message if message else update
tag_message = message if message else update
if options.debug:
    print('Git tag            = ' + tag)
    print('Git commit message = ' + commit_message)
    print('Git tag message    = ' + tag_message)
else:
    values['version'] = version
    # Deliberately drop comments, matching GitBump's current INI writer.
    path.write_text(''.join(key + ' = ' + value + '\n' for key, value in values.items()))
    subprocess.run(['git', 'commit', '-m', commit_message, '--', str(path)], check=True)
    subprocess.run(['git', 'tag', '-a', tag, '-m', tag_message], check=True)
'''


@unittest.skipUnless(shutil.which('git'), 'git is required')
class ReleaseWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name).resolve()
        self.root = self.directory / 'checkout'
        self.root.mkdir()
        self.remote = self.directory / 'remote.git'
        self.git('init', '--initial-branch=develop')
        self.git('config', 'user.name', 'Release Test')
        self.git('config', 'user.email', 'release@example.invalid')
        self.git('config', 'commit.gpgSign', 'false')
        self.git('config', 'tag.gpgSign', 'false')
        self.git('config', 'core.excludesFile', str(self.directory / 'no-excludes'))
        self.git('config', 'core.hooksPath', str(self.directory / 'no-hooks'))
        self.bump_program = self.directory / 'bin/git-bump'
        self.bump_program.parent.mkdir()
        self.bump_program.write_text('#!/usr/bin/env python3\n' + FAKE_GITBUMP)
        self.bump_program.chmod(0o755)
        # Git prefers an installed external command to an alias of the same
        # name, so put the controlled executable first on the child PATH.
        self.bump_environment = patch.dict(os.environ, {
            'PATH': str(self.bump_program.parent) + os.pathsep + os.environ.get('PATH', '')})
        self.bump_environment.start()
        self.addCleanup(self.bump_environment.stop)
        self.write('latex/webquiz.ini', '# Copyright Example; GNU General Public License\nversion = 6.0.0-r3\n'
                   'release date = 3 December 2026 AEDT\ncopyright = 2004-2026 Example\n')
        self.write('pyproject.toml', '[project]\nname = "webquiz"\nversion = "6.0.0-r3" # keep\n'
                   '\n[tool.example]\nversion = "untouched"\n')
        self.write('webquiz/source.py', '# protected author source\n')
        self.write('doc/examples/answer-good.png', 'reviewed reference')
        self.git('add', '.')
        self.git('commit', '-m', 'Initial checkout')
        subprocess.run(['git', 'init', '--bare', str(self.remote)], check=True,
                       capture_output=True)
        self.git('config', 'core.hooksPath', str(self.remote / 'hooks'), remote=True)
        self.git('remote', 'add', 'origin', str(self.remote))
        self.git('push', 'origin', 'develop')
        self.original = self.git('rev-parse', 'HEAD')
        self.checks = Mock(return_value=[])
        self.cdn = Mock(return_value=None)
        self.package = Mock(return_value=self.root / 'webquiz-6.0.0.zip')
        self.messages = []
        self.assets = patch.object(workflow.assets, 'build_assets', side_effect=self.build_assets)
        self.assets.start()
        self.addCleanup(self.assets.stop)
        self.docs = patch.object(workflow.docs, 'main', side_effect=self.build_docs)
        self.docs.start()
        self.addCleanup(self.docs.stop)

    def git(self, *arguments, remote=False):
        command = ['git', '--git-dir=' + str(self.remote)] if remote else ['git']
        return subprocess.run([*command, *arguments], cwd=self.root, check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def build_assets(self, root):
        self.assertEqual(Path(root), self.root)
        self.write('javascript/webquiz.min.js', 'compiled runtime')
        self.write('javascript/webquiz.min.js.map', 'matching map')
        return 'Assets built'

    def build_docs(self, arguments, root):
        self.assertEqual(arguments, ['--all', '--quiet'])
        self.assertTrue((self.root / 'javascript/webquiz.min.js').is_file())
        self.assertEqual(workflow.docs.metadata(root)['version'], '6.0.0')
        self.write('doc/webquiz.pdf', 'rebuilt manual')
        return 0

    def publish(self, **options):
        return workflow.publish(self.root, checks=self.checks, cdn_checks=self.cdn,
            package=self.package, report=lambda *args, **kwargs: self.messages.append((args, kwargs)), **options)

    def assert_unpublished(self):
        self.assertEqual(self.git('rev-parse', 'refs/heads/develop', remote=True), self.original)
        self.assertEqual(self.git('tag', '--list', remote=True), '')
        self.package.assert_not_called()

    def bump_calls(self):
        return [json.loads(line) for line in self.bump_program.with_suffix('.calls').read_text().splitlines()]

    def test_release_publishes_exact_checked_files_and_annotated_tag(self):
        def local(root, **options):
            self.assertEqual(options, dict(skip_cdn=True, skip_git=True, jobs=2))
            self.assertNotEqual(self.git('rev-parse', 'HEAD'), self.original)
            self.assertEqual(self.git('rev-parse', 'v6.0.0^{}'), self.git('rev-parse', 'HEAD'))
            self.assertEqual(self.git('rev-parse', 'refs/heads/develop', remote=True), self.original)
            return []
        self.checks.side_effect = local
        def published(root):
            self.assertEqual(self.git('rev-parse', 'v6.0.0^{}', remote=True), self.git('rev-parse', 'HEAD'))
            self.assertEqual(self.git('status', '--porcelain'), '')
            return None
        self.cdn.side_effect = published
        result = self.publish(jobs=2, message='Release with checked assets')
        head = self.git('rev-parse', 'HEAD')
        self.assertNotEqual(head, self.original)
        self.assertEqual(self.git('rev-parse', 'refs/heads/develop', remote=True), head)
        self.assertEqual(self.git('cat-file', '-t', 'v6.0.0', remote=True), 'tag')
        self.assertEqual(self.git('show', 'v6.0.0:javascript/webquiz.min.js.map', remote=True), 'matching map')
        self.assertIn('version = "6.0.0" # keep', (self.root / 'pyproject.toml').read_text())
        self.assertIn('version = "untouched"', (self.root / 'pyproject.toml').read_text())
        self.assertIn('# Copyright Example; GNU General Public License',
                      (self.root / 'latex/webquiz.ini').read_text())
        self.assertEqual(self.git('log', '-1', '--format=%s'),
                         'Updated webquiz version to v6.0.0: Release with checked assets')
        self.assertEqual(self.git('for-each-ref', '--format=%(contents)', 'refs/tags/v6.0.0'),
                         'Release with checked assets')
        self.assertEqual(self.git('rev-list', '--count', 'HEAD'), '2')
        self.assertIn('No CTAN upload', result)
        self.package.assert_called_once_with(self.root)

    def test_dry_run_does_not_write_commit_tag_push_or_build(self):
        self.write('notes.txt', 'uncommitted work')
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*')
                  if p.is_file() and '.git' not in p.relative_to(self.root).parts}
        result = self.publish(dry_run=True)
        after = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*')
                 if p.is_file() and '.git' not in p.relative_to(self.root).parts}
        self.assertEqual(before, after)
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.original)
        self.assertEqual(self.git('tag', '--list'), '')
        self.checks.assert_not_called()
        self.cdn.assert_not_called()
        self.assertIn('plan only', result)
        self.assert_unpublished()

    def test_dirty_checkout_is_rejected_without_changing_metadata(self):
        path = self.write('webquiz/source.py', '# unfinished work\n')
        for staged in (False, True):
            if staged:
                self.git('add', str(path))
            with self.assertRaisesRegex(ValueError, 'clean checkout'):
                self.publish()
        self.assertEqual(workflow.docs.metadata(self.root)['version'], '6.0.0-r3')
        self.assert_unpublished()

    def test_detached_head_is_rejected(self):
        self.git('checkout', '--detach')
        with self.assertRaisesRegex(ValueError, 'detached'):
            self.publish()
        self.assert_unpublished()

    def test_existing_local_and_remote_tags_are_never_moved(self):
        self.git('tag', '-a', 'v6.0.0', '-m', 'Existing release')
        with self.assertRaisesRegex(ValueError, 'exists locally'):
            self.publish()
        self.git('push', 'origin', 'v6.0.0')
        remote_tag = self.git('rev-parse', 'refs/tags/v6.0.0', remote=True)
        self.git('tag', '-d', 'v6.0.0')
        with self.assertRaisesRegex(ValueError, 'exists on origin'):
            self.publish()
        self.assertEqual(self.git('rev-parse', 'refs/tags/v6.0.0', remote=True), remote_tag)
        self.assertEqual(workflow.docs.metadata(self.root)['version'], '6.0.0-r3')

    def test_failed_images_retain_the_local_bump_without_publishing(self):
        with patch.object(workflow.docs, 'main', return_value=1):
            with self.assertRaisesRegex(RuntimeError, 'screenshot build failed'):
                self.publish()
        self.assertEqual(workflow.docs.metadata(self.root)['version'], '6.0.0')
        self.assertEqual((self.root / 'doc/examples/answer-good.png').read_text(), 'reviewed reference')
        self.assertNotEqual(self.git('rev-parse', 'HEAD'), self.original)
        self.assertEqual(self.git('tag', '--list'), 'v6.0.0')
        self.checks.assert_not_called()
        self.assert_unpublished()

    def test_failed_local_checks_prevent_finalisation_and_publication(self):
        self.checks.return_value = ['A test failed']
        with self.assertRaisesRegex(RuntimeError, 'Local release checks failed'):
            self.publish()
        self.assertNotEqual(self.git('rev-parse', 'HEAD'), self.original)
        self.assertEqual(self.git('rev-parse', 'v6.0.0^{}'), self.git('rev-parse', 'HEAD'))
        self.cdn.assert_not_called()
        self.assert_unpublished()

    def test_concurrent_source_or_reference_changes_are_not_committed(self):
        self.checks.side_effect = lambda *args, **kwargs: self.write('doc/examples/answer-good.png', 'unreviewed') and []
        with self.assertRaisesRegex(RuntimeError, 'Author source files changed'):
            self.publish()
        self.assertNotEqual(self.git('rev-parse', 'HEAD'), self.original)
        self.assert_unpublished()

    def test_unexpected_new_files_are_not_silently_added(self):
        self.checks.side_effect = lambda *args, **kwargs: self.write('notes.txt', 'concurrent note') and []
        with self.assertRaisesRegex(RuntimeError, 'unexpected changed files'):
            self.publish()
        self.assertNotEqual(self.git('rev-parse', 'HEAD'), self.original)
        self.assert_unpublished()

    def test_rejected_atomic_push_preserves_remote_branch_and_tag_absence(self):
        hook = self.remote / 'hooks/pre-receive'
        hook.write_text('#!/bin/sh\nexit 1\n')
        hook.chmod(0o755)
        with self.assertRaisesRegex(RuntimeError, 'local commit and v6.0.0 are retained'):
            self.publish()
        self.assertNotEqual(self.git('rev-parse', 'HEAD'), self.original)
        self.assertEqual(self.git('tag', '--list'), 'v6.0.0')
        self.cdn.assert_not_called()
        self.assert_unpublished()

    def test_cdn_failure_retains_published_tag_and_does_not_package(self):
        self.cdn.return_value = 'Assets not yet available'
        with self.assertRaisesRegex(RuntimeError, 'has been published and is unchanged'):
            self.publish()
        self.assertEqual(self.git('rev-parse', 'v6.0.0^{}', remote=True), self.git('rev-parse', 'HEAD'))
        self.package.assert_not_called()

    def test_malformed_python_metadata_is_detected_before_any_write(self):
        self.write('pyproject.toml', '[project]\nversion = 123\n')
        self.git('add', '.')
        self.git('commit', '-m', 'Broken metadata')
        with self.assertRaisesRegex(ValueError, 'literal project version'):
            self.publish()
        self.assertEqual(workflow.docs.metadata(self.root)['version'], '6.0.0-r3')
        self.package.assert_not_called()

    def test_all_bump_levels_are_forwarded_and_default_messages_are_kept(self):
        self.publish(bump='major')
        calls = self.bump_calls()
        self.assertEqual(len(calls), 2)
        self.assertIn('--debug', calls[0])
        self.assertNotIn('--debug', calls[1])
        self.assertTrue(all('-M' in call for call in calls))
        self.assertTrue(all('--' not in call for call in calls))
        self.assertEqual(self.git('log', '-1', '--format=%s'), 'Updated webquiz version to v6.0.0')
        self.assertEqual(self.git('for-each-ref', '--format=%(contents)', 'refs/tags/v6.0.0'),
                         'Updated webquiz version to v6.0.0')

    def test_stable_version_preview_uses_each_gitbump_level(self):
        path = self.root / 'latex/webquiz.ini'
        path.write_text(path.read_text().replace('6.0.0-r3', '6.0.0'))
        self.git('add', '.')
        self.git('commit', '-m', 'Stable version')
        for level, version in [('patch', '6.0.1'), ('minor', '6.1.0'), ('major', '7.0.0')]:
            self.messages.clear()
            self.publish(bump=level, dry_run=True)
            self.assertIn((('heading', 'WebQuiz release ' + version), {}), self.messages)
            self.assertIn(workflow.BUMP_FLAGS[level], self.bump_calls()[-1])

    def test_custom_multiline_message_is_preserved_when_the_tag_is_finalised(self):
        message = 'Release summary\n\nDetails on another line.'
        self.publish(message=message)
        self.assertIn(message, self.git('log', '-1', '--format=%B'))
        self.assertEqual(self.git('for-each-ref', '--format=%(contents)', 'refs/tags/v6.0.0'), message)
        self.assertEqual(self.bump_calls()[1][-2:], ['--', message])

    def test_resume_finishes_the_same_release_without_bumping_again(self):
        self.checks.return_value = ['Failure']
        with self.assertRaisesRegex(RuntimeError, '--resume'):
            self.publish()
        calls = self.bump_calls()
        self.checks.return_value = []
        self.publish(resume=True)
        self.assertEqual(self.bump_calls(), calls)
        self.assertEqual(self.git('rev-parse', 'v6.0.0^{}', remote=True), self.git('rev-parse', 'HEAD'))
        self.assertEqual(workflow.docs.metadata(self.root)['version'], '6.0.0')

    def test_resume_keeps_separately_committed_review_fixes(self):
        self.checks.return_value = ['Failure']
        with self.assertRaises(RuntimeError):
            self.publish()
        self.write('webquiz/source.py', '# reviewed source fix\n')
        self.git('add', '.')
        self.git('commit', '-m', 'Reviewed source fix')
        fix = self.git('rev-parse', 'HEAD')
        self.checks.return_value = []
        self.publish(resume=True)
        self.git('merge-base', '--is-ancestor', fix, 'HEAD')
        self.assertEqual(self.git('log', '-1', '--format=%s', fix), 'Reviewed source fix')
        self.assertEqual(self.git('rev-parse', 'v6.0.0^{}', remote=True), self.git('rev-parse', 'HEAD'))

    def test_a_tag_published_while_checks_run_is_not_amended(self):
        def publish_early(*args, **kwargs):
            self.git('push', 'origin', 'v6.0.0')
            return []
        self.checks.side_effect = publish_early
        with self.assertRaisesRegex(RuntimeError, 'already exists on origin'):
            self.publish()
        self.assertEqual(self.git('rev-parse', 'v6.0.0'), self.git('rev-parse', 'v6.0.0', remote=True))
        self.assertEqual(self.git('rev-parse', 'refs/heads/develop', remote=True), self.original)
        self.package.assert_not_called()

    def test_expected_version_mismatch_stops_before_bumping(self):
        with self.assertRaisesRegex(ValueError, 'GitBump selects'):
            self.publish(version='6.1.0')
        self.assertEqual(len(self.bump_calls()), 1)
        self.assertIn('--debug', self.bump_calls()[0])
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.original)
        self.assert_unpublished()

    def test_resuming_a_published_release_is_rejected(self):
        self.publish()
        head = self.git('rev-parse', 'HEAD')
        with self.assertRaisesRegex(ValueError, 'already exists on origin'):
            self.publish(resume=True)
        self.assertEqual(self.git('rev-parse', 'HEAD'), head)


class ReleaseVersionTests(unittest.TestCase):
    def test_bump_commands_forward_the_selected_level_without_inventing_a_message(self):
        for level, flag in [('minor', '-m'), ('major', '-M'), ('patch', '-p'), (None, '-p')]:
            with self.subTest(level=level):
                self.assertEqual(workflow.bump_command(level), ['bump', flag, '--inifile', 'latex/webquiz.ini'])
                self.assertEqual(workflow.bump_command(level, debug=True)[-1], '--debug')

    def test_finalising_a_prerelease_keeps_the_target_version(self):
        self.assertEqual(workflow.release_version('6.0.0-r3'), '6.0.0')
        self.assertEqual(workflow.release_version('6.0.0'), '6.0.0')
        self.assertEqual(workflow.release_version('6.0.0', '6.1.0'), '6.1.0')

    def test_invalid_and_backwards_versions_are_rejected(self):
        for current, requested in [('6.0.0-r3', '6.0.0-rc4'), ('6.0.0', '5.2.0'),
                                   ('nonsense', None), ('6.0.0', '06.1.0')]:
            with self.subTest(current=current, requested=requested), self.assertRaises(ValueError):
                workflow.release_version(current, requested)
