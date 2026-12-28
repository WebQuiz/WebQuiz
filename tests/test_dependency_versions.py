"""Pinned mathematics-library checks; fixtures and mocked npm replies only."""
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools import webquiz_dependencies as dependencies

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('webquiz_dependency_setup', ROOT / 'setup.py')
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


class DependencyVersionsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='webquiz-dependencies-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / 'webquiz').mkdir()
        self.config = self.root / 'webquiz/webquiz_config.py'
        self.config.write_text("""MATHJAX_VERSION = '4.1.3'
MATHJAX_FONT_VERSION = '4.1.3'
MATHJS_VERSION = '15.3.0'
DEFAULT_MATHJAX_URL = f'https://cdn.jsdelivr.net/npm/mathjax@{MATHJAX_VERSION}/mml-chtml.js'
DEFAULT_MATHJAX_FONT_URL = f'https://cdn.jsdelivr.net/npm/@mathjax/mathjax-newcm-font@{MATHJAX_FONT_VERSION}'
DEFAULT_MATHJS_URL = f'https://cdn.jsdelivr.net/npm/mathjs@{MATHJS_VERSION}/lib/browser/math.js'
raise RuntimeError('The release checker must not execute checkout code')
""")
        self.offline = self.root / 'webquiz/webquiz_offline.py'
        self.offline.write_text("""PACKAGES = {
    'mathjax': ('4.1.3', 'verified-checksum'),
    '@mathjax/mathjax-newcm-font': ('4.1.3', 'verified-font-checksum'),
    'mathjs': ('15.3.0', 'another-checksum'),
}
""")

    def test_exact_pins_are_read_without_executing_checkout_code(self):
        self.assertEqual(dependencies.pinned_versions(self.root), {
            'mathjax': '4.1.3', '@mathjax/mathjax-newcm-font': '4.1.3', 'mathjs': '15.3.0'})
        pins = dependencies.pinned_versions(self.root)
        with patch.object(dependencies, 'latest_version', side_effect=lambda package, **_: pins[package]) as latest:
            summary = dependencies.check_versions(self.root)
        self.assertIn('match npm latest stable releases', summary)
        self.assertEqual(latest.call_count, 3)
        self.assertIn('mathjs 15.3.0', summary)

    def test_checkout_online_and_offline_mathematics_pins_are_consistent(self):
        pins = dependencies.pinned_versions(ROOT)
        with patch.object(dependencies, 'latest_version', side_effect=lambda package, **_: pins[package]):
            self.assertIn('match npm latest stable releases', dependencies.check_versions(ROOT))

    def test_new_release_fails_with_review_instructions_without_changing_pins(self):
        before = self.config.read_bytes(), self.offline.read_bytes()
        with patch.object(dependencies, 'latest_version', return_value='4.2.0'):
            with self.assertRaisesRegex(ValueError, 'pinned 4.1.3, latest 4.2.0.*Review and test'):
                dependencies.check_versions(self.root)
        self.assertEqual(before, (self.config.read_bytes(), self.offline.read_bytes()))

    def test_pin_ahead_of_latest_is_distinguished_from_newer_upstream(self):
        with patch.object(dependencies, 'latest_version', return_value='4.1.2'):
            with self.assertRaisesRegex(ValueError, 'pin differs from the upstream latest tag'):
                dependencies.check_versions(self.root)

    def test_new_mathjs_release_is_reported_without_updating_files(self):
        before = self.config.read_bytes(), self.offline.read_bytes()
        pins = dependencies.pinned_versions(self.root)
        with patch.object(dependencies, 'latest_version', side_effect=lambda package, **_: '15.4.0' if package == 'mathjs' else pins[package]):
            with self.assertRaisesRegex(ValueError, 'mathjs: pinned 15.3.0, latest 15.4.0.*Review and test'):
                dependencies.check_versions(self.root)
        self.assertEqual(before, (self.config.read_bytes(), self.offline.read_bytes()))

    def test_floating_mathjs_url_and_mismatched_offline_pin_fail_before_network(self):
        original = self.config.read_text()
        for change, diagnostic in (("'15.3.0'", 'MATHJS_VERSION'), ('@{MATHJS_VERSION}/', 'DEFAULT_MATHJS_URL')):
            with self.subTest(change=change):
                replacement = "'latest'" if change.startswith("'") else '@latest/'
                self.config.write_text(original.replace(change, replacement))
                with patch.object(dependencies, 'latest_version') as latest:
                    with self.assertRaisesRegex(ValueError, diagnostic):
                        dependencies.check_versions(self.root)
                latest.assert_not_called()
        self.config.write_text(original)
        self.offline.write_text(self.offline.read_text().replace("'mathjs': ('15.3.0'", "'mathjs': ('15.2.0'"))
        with patch.object(dependencies, 'latest_version') as latest:
            with self.assertRaisesRegex(ValueError, 'Offline mathjs version differs'):
                dependencies.check_versions(self.root)
        latest.assert_not_called()

    def test_floating_urls_and_inconsistent_offline_pins_fail_before_network(self):
        original = self.config.read_text()
        self.config.write_text(original.replace('@{MATHJAX_VERSION}/', '@latest/'))
        with patch.object(dependencies, 'latest_version') as latest:
            with self.assertRaisesRegex(ValueError, 'DEFAULT_MATHJAX_URL must use the exact'):
                dependencies.check_versions(self.root)
        latest.assert_not_called()
        self.config.write_text(original)
        self.offline.write_text(self.offline.read_text().replace("'mathjax': ('4.1.3'", "'mathjax': ('4.0.0'"))
        with patch.object(dependencies, 'latest_version') as latest:
            with self.assertRaisesRegex(ValueError, 'Offline mathjax version differs'):
                dependencies.check_versions(self.root)
        latest.assert_not_called()

    def test_latest_tag_is_used_and_beta_next_tags_are_ignored(self):
        def fetch(request, **options):
            self.assertEqual(request.full_url,
                'https://registry.npmjs.org/-/package/@mathjax%2Fmathjax-newcm-font/dist-tags')
            self.assertEqual(options, {'timeout': 7})
            return io.BytesIO(json.dumps({'latest': '4.1.3', 'next': '5.0.0-rc.1', 'beta': '9.0.0-beta.1'}).encode())
        with patch.object(dependencies, 'urlopen', side_effect=fetch):
            self.assertEqual(dependencies.latest_version('@mathjax/mathjax-newcm-font', timeout=7), '4.1.3')

    def test_prerelease_latest_or_invalid_metadata_never_reports_success(self):
        for data in (b'not json', b'[]', b'{}', b'{"latest": 4}', b'{"latest":"5.0.0-rc.1"}',
                     b'{"latest":"latest"}', b'{"latest":"04.1.3"}', b'\xff'):
            with self.subTest(data=data), patch.object(dependencies, 'urlopen', return_value=io.BytesIO(data)):
                with self.assertRaises(ValueError):
                    dependencies.latest_version('mathjax')

    def test_registry_unavailable_and_metadata_limit_are_explicit(self):
        with patch.object(dependencies, 'urlopen', side_effect=TimeoutError('timed out')):
            with self.assertRaisesRegex(ValueError, 'npm registry unavailable.*timed out'):
                dependencies.latest_version('mathjax')
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = b'x' * (dependencies.MAX_METADATA + 1)
        with patch.object(dependencies, 'urlopen', return_value=response):
            with self.assertRaisesRegex(ValueError, 'metadata exceeds the size limit'):
                dependencies.latest_version('mathjax')
        response.read.assert_called_once_with(dependencies.MAX_METADATA + 1)

    def test_direct_release_action_checks_dependencies_without_packaging_or_tests(self):
        for arguments in ([], ['--workers', '3'], ['--jobs=2']):
            with self.subTest(arguments=arguments), \
                 patch.object(build, 'check_dependency_versions', return_value='current') as check, \
                 patch.object(build, 'release') as release, patch.object(build, 'run_tests') as tests, \
                 patch.object(build.docs, 'build_images') as images, redirect_stdout(io.StringIO()):
                self.assertEqual(build.main(['release', '--check-dependencies', *arguments]), 0)
            check.assert_called_once_with(build.ROOT)
            release.assert_not_called()
            tests.assert_not_called()
            images.assert_not_called()

    def test_direct_release_action_returns_failure_and_rejects_other_actions(self):
        with patch.object(build, 'check_dependency_versions', side_effect=ValueError('newer stable release available')), \
             redirect_stdout(io.StringIO()) as output:
            self.assertEqual(build.main(['release', '--check-dependencies']), 1)
        self.assertIn('newer stable release available', output.getvalue())
        for flag in ('--check-cdn', '--check-only', '--skip-cdn', '--tests', '--force', '--manual', '--workers=0'):
            with self.subTest(flag=flag), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as failure:
                    build.main(['release', '--check-dependencies', flag])
                self.assertEqual(failure.exception.code, 2)


if __name__ == '__main__':
    unittest.main()
