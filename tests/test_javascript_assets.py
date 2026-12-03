#!/usr/bin/env python3
# WebQuiz | Minified release asset integrity and failed-build preservation
# Copyright (C) Andrew Mathas, University of Sydney.
# Distributed under the GNU General Public License, version 3 or later.
# This file is part of the WebQuiz system.
"""Verify source maps and content freshness without installing build tools."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import webquiz_assets as assets


class JavascriptAssetTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.directory = self.root / 'javascript'
        self.directory.mkdir()
        self.source = '/*! WebQuiz. Copyright (C) Example. GNU General Public License. */\nwindow.answer=42;\n'
        (self.directory / assets.SOURCE).write_text(self.source)
        self.bad_map = False
        self.bad_syntax = False

    def compile(self, command, **options):
        if command[0] == 'npm':
            self.assertIn('--package=' + assets.MINIFIER, command)
            self.assertIn('--no-module', command)
            self.assertIn('--mangle', command)
            work = options['cwd']
            bundle = assets.notice(self.source) + '\nwindow.answer=42;\n//# sourceMappingURL=' + assets.MAP
            (work / assets.BUNDLE).write_text(bundle)
            (work / assets.MAP).write_text(json.dumps(dict(version=3, file=assets.BUNDLE,
                sources=[assets.SOURCE], sourcesContent=['wrong' if self.bad_map else self.source],
                names=[], mappings='AAAA')))
            return subprocess.CompletedProcess(command, 0, '', '')
        self.assertEqual(command[:2], ['node', '--check'])
        return subprocess.CompletedProcess(command, int(self.bad_syntax), '', 'syntax error' if self.bad_syntax else '')

    def build(self):
        with patch.object(assets.shutil, 'which', return_value='/tool/npm'), \
             patch.object(assets.subprocess, 'run', side_effect=self.compile):
            return assets.build_assets(self.root)

    def snapshot(self):
        return {name: (self.directory / name).read_bytes() for name in (assets.BUNDLE, assets.MAP)}

    def test_source_bundle_and_map_match_and_cached_build_needs_no_minifier(self):
        self.build()
        self.assertEqual((self.directory / assets.SOURCE).read_text(), self.source)
        before = self.snapshot()
        self.assertIn('minified bytes', assets.validate_assets(self.root))
        with patch.object(assets.subprocess, 'run', side_effect=AssertionError('unnecessary rebuild')):
            assets.build_assets(self.root)
        self.assertEqual(self.snapshot(), before)
        mapping = json.loads(before[assets.MAP])
        self.assertEqual(mapping['sources'], ['webquiz.js'])
        self.assertEqual(mapping['sourcesContent'], [self.source])

    def test_source_or_bundle_tampering_is_detected_without_changing_outputs(self):
        self.build()
        before = self.snapshot()
        (self.directory / assets.SOURCE).write_text(self.source + '// changed\n')
        with self.assertRaisesRegex(ValueError, 'stale'):
            assets.validate_assets(self.root)
        self.assertEqual(self.snapshot(), before)
        (self.directory / assets.SOURCE).write_text(self.source)
        (self.directory / assets.BUNDLE).write_bytes(before[assets.BUNDLE] + b'// changed')
        with self.assertRaisesRegex(ValueError, 'stale'):
            assets.validate_assets(self.root)

    def test_failed_minification_map_or_syntax_preserves_both_previous_assets(self):
        self.build()
        before = self.snapshot()
        self.source += '// rebuild\n'
        (self.directory / assets.SOURCE).write_text(self.source)
        for fault in ('minifier', 'map', 'syntax'):
            with self.subTest(fault=fault):
                self.bad_map = fault == 'map'
                self.bad_syntax = fault == 'syntax'
                if fault == 'minifier':
                    with patch.object(assets.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, '', 'failed')), \
                         self.assertRaisesRegex(RuntimeError, 'minification failed'):
                        assets.build_assets(self.root)
                else:
                    with self.assertRaises((ValueError, RuntimeError)):
                        self.build()
                self.assertEqual(self.snapshot(), before)

    def test_release_browser_failure_log_retains_the_underlying_diagnostic(self):
        import setup as build
        def fail(command, **options):
            report = Path(command[command.index('--report') + 1])
            report.write_text(json.dumps({'results': [dict(passed=False, detail='Actual browser failure')]}))
            return subprocess.CompletedProcess(command, 1, 'short summary', '')
        with patch.object(build.assets, 'validate_assets', return_value='current'),              patch.object(build.subprocess, 'run', side_effect=fail),              self.assertRaisesRegex(ValueError, 'local-web-assets.log'):
            build.check_local_assets(self.root)
        self.assertIn('Actual browser failure',
            (self.root / 'tests/.check-test-logs/local-web-assets.log').read_text())

    def test_checkout_bundle_and_map_are_current(self):
        self.assertIn('minified bytes', assets.validate_assets())


if __name__ == '__main__':
    unittest.main()
