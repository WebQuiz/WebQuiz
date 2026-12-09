"""Release tag checks against isolated local Git remotes, without GitHub writes."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools import webquiz_release as releases


@unittest.skipUnless(shutil.which('git'), 'git is required')
class ReleaseTagTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        directory = Path(self.temporary.name).resolve()
        self.root = directory / 'checkout'
        self.root.mkdir()
        self.remote = directory / 'remote.git'
        self.git('init', '--initial-branch=develop')
        self.git('config', 'user.name', 'Release Test')
        self.git('config', 'user.email', 'release@example.invalid')
        self.git('config', 'commit.gpgSign', 'false')
        self.git('config', 'tag.gpgSign', 'false')
        self.git('config', 'push.followTags', 'false')
        self.git('config', 'core.hooksPath', str(directory / 'no-hooks'))
        self.commit('Initial checkout')
        subprocess.run(['git', 'init', '--bare', str(self.remote)], check=True, capture_output=True)
        self.git('remote', 'add', 'origin', str(self.remote))
        self.git('push', 'origin', 'develop')

    def git(self, *arguments):
        return subprocess.run(['git', *arguments], cwd=self.root, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, message='Later work'):
        (self.root / 'source.py').write_text('# ' + message + '\n')
        self.git('add', '.')
        self.git('commit', '-m', message)

    def test_check_release_needs_head_at_the_latest_tag(self):
        check = releases.check_release_tag
        for online in (True, False):
            with self.assertRaisesRegex(ValueError, 'v6.0.0-r3 does not exist; tag the release with git bump'):
                check(self.root, '6.0.0-r3', online=online)
        self.git('tag', '-a', 'v6.0.0-r3', '-m', 'Prerelease')
        self.assertEqual(check(self.root, '6.0.0-r3', online=False),
                         'HEAD is the latest release tag v6.0.0-r3 (origin not checked)')
        with self.assertRaisesRegex(ValueError, 'v6.0.0-r3 has not been pushed to origin'):
            check(self.root, '6.0.0-r3')
        self.git('push', 'origin', 'v6.0.0-r3')
        self.assertEqual(check(self.root, '6.0.0-r3'), 'HEAD is the latest release tag v6.0.0-r3, also on origin')
        self.git('tag', '-d', 'v6.0.0-r3')
        self.git('tag', '-a', 'v6.0.0-r3', '-m', 'Moved locally')
        with self.assertRaisesRegex(ValueError, 'v6.0.0-r3 on origin differs from the local tag'):
            check(self.root, '6.0.0-r3')
        self.commit()
        for online in (True, False):
            with self.assertRaisesRegex(ValueError, '1 commit after v6.0.0-r3; tag a new release with git bump'):
                check(self.root, '6.0.0-r3', online=online)
        self.git('tag', '-a', 'v6.0.0-r4', '-m', 'Newer prerelease')
        for online in (True, False):
            with self.assertRaisesRegex(ValueError, 'latest tag v6.0.0-r4 is newer than version 6.0.0-r3'):
                check(self.root, '6.0.0-r3', online=online)

    def test_a_tag_on_another_branch_is_rejected(self):
        self.git('switch', '-c', 'other')
        self.commit('Other branch')
        self.git('tag', '-a', 'v6.0.0', '-m', 'Release on another branch')
        self.git('switch', 'develop')
        with self.assertRaisesRegex(ValueError, 'v6.0.0 is not an ancestor of this branch'):
            releases.check_release_tag(self.root, '6.0.0', online=False)

    def test_invalid_versions_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Invalid release version'):
            releases.check_release_tag(self.root, 'six', online=False)


class ReleaseTagOrderTests(unittest.TestCase):
    def test_release_tags_are_ordered_by_version(self):
        tags = ['v6.0.1', 'v6.0.0', 'v6.0.0-r10', 'v5.2', 'v6.0.0-r4', 'v6.0.0-r1']
        self.assertEqual(sorted(tags, key=releases.tag_key),
                         ['v5.2', 'v6.0.0-r1', 'v6.0.0-r4', 'v6.0.0-r10', 'v6.0.0', 'v6.0.1'])
        for tag in ['6.0.0', 'v6', 'v06.0.0', 'release-1']:
            self.assertIsNone(releases.tag_key(tag), tag)


if __name__ == '__main__':
    unittest.main()
