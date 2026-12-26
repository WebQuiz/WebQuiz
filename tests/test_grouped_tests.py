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

    def test_parallel_tex_tests_are_isolated_and_retain_child_output_and_subtest_failures(self):
        module = r'''import os,subprocess,sys,time,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class Probe(unittest.TestCase):
 def probe(self):
  (ROOT/('worker-'+str(os.getpid()))).write_text('worker')
  deadline=time.monotonic()+10
  while len(list(ROOT.glob('worker-*')))<2 and time.monotonic()<deadline:
   time.sleep(0.01)
  self.assertEqual(len(list(ROOT.glob('worker-*'))),2,'Tests must use separate workers')
  print('PYTHON DETAIL')
  subprocess.run([sys.executable,'-c',"print('CHILD DETAIL')"],check=True)
 def test_first(self): self.probe()
 def test_second(self): self.probe()
 def test_third(self): self.probe()
 def test_fourth(self):
  self.probe()
  if FAIL_FLAG:
   for n in range(2):
    with self.subTest(n=n): self.fail('deliberate parallel failure')
'''
        for fail in (False, True):
            with self.subTest(fail=fail), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root / 'tests').mkdir()
                (root / 'tests/test_latex_parallel_probe.py').write_text(
                    module.replace('FAIL_FLAG', str(fail)))
                report = root / 'result.json'
                result = subprocess.run([sys.executable, str(ROOT / 'tools/check_tests.py'),
                    '--root', str(root), '--report', str(report), '--jobs', '2'],
                    text=True, capture_output=True, timeout=30)
                self.assertEqual(result.returncode, int(fail), result.stdout + result.stderr)
                summary = json.loads(report.read_text())
                self.assertEqual((summary['tests'], summary['failures']), (4, int(fail)))
                self.assertEqual(summary['timings'][0]['workers'], 2)
                self.assertEqual(len(list(root.glob('worker-*'))), 2)
                self.assertNotIn('PYTHON DETAIL', result.stdout)
                self.assertNotIn('CHILD DETAIL', result.stdout)
                if fail:
                    log = (root / 'tests/.check-test-logs/latex-and-tex4ht.log').read_text()
                    for message in ('Worker 1', 'Worker 2', 'PYTHON DETAIL', 'CHILD DETAIL',
                                    'deliberate parallel failure'):
                        self.assertIn(message, log)

    def test_eight_default_and_requested_workers_apply_to_every_regression_group(self):
        source = '''import os,time,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class Probe(unittest.TestCase):
 def probe(self):
  (ROOT/('GROUP-worker-'+str(os.getpid()))).touch()
  deadline=time.monotonic()+10
  while len(list(ROOT.glob('GROUP-worker-*')))<EXPECTED and time.monotonic()<deadline:
   time.sleep(0.01)
  self.assertEqual(len(list(ROOT.glob('GROUP-worker-*'))),EXPECTED)
for index in range(9):
 setattr(Probe,'test_'+str(index),lambda self:self.probe())
'''
        for flags, workers in (([], 8), (['--jobs', '3'], 3)):
            with self.subTest(flags=flags), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root / 'tests').mkdir()
                for module, group in (('latex', 'tex'), ('settings_recovery', 'settings')):
                    (root / 'tests' / ('test_' + module + '_worker_probe.py')).write_text(
                        source.replace('GROUP', group).replace('EXPECTED', str(workers)))
                report = root / 'result.json'
                result = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/check_tests.py'),
                    '--root', str(root), '--report', str(report), *flags],
                    text=True, capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                data = json.loads(report.read_text())
                self.assertEqual((data['tests'], data['groups'], data['failures']), (18, 2, 0))
                self.assertEqual({row['workers'] for row in data['timings']}, {workers})
                for group in ('tex', 'settings'):
                    self.assertEqual(len(list(root.glob(group + '-worker-*'))), workers)

    def test_non_tex_class_fixture_is_not_repeated_in_every_worker(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'tests').mkdir()
            (root / 'tests/test_themes_fixture_probe.py').write_text('''import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class Probe(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  with (ROOT/'fixture-calls').open('a') as stream: stream.write('setup\\n')
 def test_first(self): pass
 def test_second(self): pass
 def test_third(self): pass
 def test_fourth(self): pass
''')
            report = root / 'result.json'
            result = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/check_tests.py'),
                '--root', str(root), '--report', str(report), '--jobs', '8'],
                text=True, capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((root / 'fixture-calls').read_text().splitlines(), ['setup'])
            self.assertEqual(json.loads(report.read_text())['timings'][0]['workers'], 1)

if __name__=='__main__':unittest.main()
