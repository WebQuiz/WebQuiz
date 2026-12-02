"""Browser revision checks must never mix builds or reload indefinitely."""
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT=Path(__file__).resolve().parents[1]

class ReloadRuntimeTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is required for runtime checks')
    def test_revision_monitor_and_cache_guard(self):
        result=subprocess.run(['node',str(ROOT/'tests/reload_runtime.cjs'),str(ROOT/'javascript/webquiz.js')],
                              text=True,capture_output=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
