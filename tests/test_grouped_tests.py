"""Grouped reporting must retain diagnostics without leaking nested output."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

class GroupedTestsTests(unittest.TestCase):
    def test_python_and_child_output_is_compact_and_failure_details_are_saved(self):
        for fail in (False, True):
            with self.subTest(fail=fail), tempfile.TemporaryDirectory() as temporary:
                root=Path(temporary);(root/'tests').mkdir()
                (root/'tests/test_setup_probe.py').write_text(
                    'import unittest,subprocess,sys\nclass Probe(unittest.TestCase):\n'
                    ' def test_probe(self):\n  print("PYTHON DETAIL")\n'
                    '  subprocess.run([sys.executable,"-c", "print(\\"CHILD DETAIL\\")"])\n'
                    + ('  self.fail("deliberate failure")\n' if fail else ''))
                report=root/'result.json'
                result=subprocess.run([sys.executable,str(ROOT/'tools/check_tests.py'),
                    '--root',str(root),'--report',str(report)],text=True,capture_output=True,timeout=30)
                self.assertEqual(result.returncode,int(fail),result.stdout+result.stderr)
                self.assertIn('Packaging and release\n  '+('✗' if fail else '✓'),result.stdout)
                self.assertNotIn('PYTHON DETAIL',result.stdout)
                self.assertNotIn('CHILD DETAIL',result.stdout)
                self.assertEqual(json.loads(report.read_text())['failures'],int(fail))
                if fail:
                    log=(root/'tests/.check-test-logs/packaging-and-release.log').read_text()
                    self.assertIn('deliberate failure',log)
                    self.assertIn('CHILD DETAIL',log)

if __name__=='__main__':unittest.main()
