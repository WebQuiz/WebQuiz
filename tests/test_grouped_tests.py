"""Grouped reporting must retain diagnostics without leaking nested output."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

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
                    for message in ('Unit 1', 'Unit 2', 'PYTHON DETAIL', 'CHILD DETAIL',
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

    def test_idle_workers_pick_up_later_units_without_waiting_for_a_static_batch(self):
        source = '''import os,time,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class Probe(unittest.TestCase):
 def test_1_slow(self):
  (ROOT/'first-worker').write_text(str(os.getpid()))
  deadline=time.monotonic()+5
  while not (ROOT/'later-worker').exists() and time.monotonic()<deadline:time.sleep(.01)
  self.assertTrue((ROOT/'later-worker').exists(),'An idle worker must start the later unit')
 def test_2_fast(self):pass
 def test_3_later(self):
  (ROOT/'later-worker').write_text(str(os.getpid()))
 def test_4_failure(self):self.fail('middle unit failure')
 def test_5_still_runs(self):(ROOT/'last-ran').touch()
'''
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);(root/'tests').mkdir()
            (root/'tests/test_latex_dynamic_probe.py').write_text(source)
            report=root/'result.json'
            result=subprocess.run([sys.executable,'-B',str(ROOT/'tools/check_tests.py'),
                '--root',str(root),'--report',str(report),'--jobs','2'],
                text=True,capture_output=True,timeout=20)
            self.assertEqual(result.returncode,1,result.stdout+result.stderr)
            data=json.loads(report.read_text())
            self.assertEqual((data['tests'],data['failures']),(5,1))
            self.assertNotEqual((root/'first-worker').read_text(),(root/'later-worker').read_text())
            self.assertTrue((root/'last-ran').exists())
            group=data['timings'][0]
            self.assertEqual(len(group['units']),5)
            self.assertEqual(len(group['worker_timings']),2)
            self.assertEqual(sum(row['tests'] for row in group['worker_timings']),5)
            self.assertEqual(sum(row['units'] for row in group['worker_timings']),5)
            self.assertTrue(all(row['seconds']>0 for row in group['units']))
            log=(root/'tests/.check-test-logs/latex-and-tex4ht.log').read_text()
            self.assertIn('middle unit failure',log)
            self.assertNotIn('An idle worker must start',log)
            for first,second in zip(range(1,5),range(2,6)):
                self.assertLess(log.index(f'Unit {first}:'),log.index(f'Unit {second}:'))

    def test_saved_durations_change_dispatch_order_but_never_skip_checks_or_reorder_logs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);(root/'tests').mkdir()
            source='''import unittest
class Probe(unittest.TestCase):
 def test_first(self):self.fail('first failure')
 def test_last(self):self.fail('last failure')
'''
            (root/'tests/test_latex_order_probe.py').write_text(source)
            cache=root/'tests/.check-test-logs/timings.json';cache.parent.mkdir()
            cache.write_text(json.dumps({'version':1,'units':{
                'test_latex_order_probe.Probe.test_first':1,
                'test_latex_order_probe.Probe.test_last':10}}))
            report=root/'result.json'
            result=subprocess.run([sys.executable,'-B',str(ROOT/'tools/check_tests.py'),
                '--root',str(root),'--report',str(report),'--jobs','2'],
                text=True,capture_output=True,timeout=20)
            self.assertEqual(result.returncode,1,result.stdout+result.stderr)
            data=json.loads(report.read_text())
            self.assertEqual((data['tests'],data['failures']),(2,2))
            self.assertEqual([row['tests'][0] for row in data['timings'][0]['units']],
                             ['test_latex_order_probe.Probe.test_first','test_latex_order_probe.Probe.test_last'])
            log=(root/'tests/.check-test-logs/latex-and-tex4ht.log').read_text()
            self.assertLess(log.index('first failure'),log.index('last failure'))
            saved=json.loads(cache.read_text())
            self.assertEqual(set(saved['units']),{'test_latex_order_probe.Probe.test_first',
                                                 'test_latex_order_probe.Probe.test_last'})
            self.assertTrue(all(0<value<10 for value in saved['units'].values()))

    def test_cached_longest_units_are_dispatched_first_and_original_order_is_restored(self):
        from tools import check_tests as runner
        tests=[unittest.FunctionTestCase(lambda:None) for _ in range(3)]
        units=[['first'],['second'],['third']]
        dispatched=[]
        def map_units(function,roots,identifiers,chunksize):
            dispatched.extend(identifiers)
            self.assertEqual(chunksize,1)
            return [dict(tests=1,skipped=0,bad=[],output=unit[0],identifiers=unit,
                         seconds=.1,pid=100+index%2) for index,unit in enumerate(identifiers)]
        with patch.object(runner,'scheduling_units',return_value=units), \
             patch.object(runner,'ProcessPoolExecutor') as executor:
            executor.return_value.__enter__.return_value.map.side_effect=map_units
            result=runner.run_parallel_suite(tests,ROOT,2,{'first':2,'second':9,'third':4})
        self.assertEqual(dispatched,[['second'],['third'],['first']])
        self.assertEqual([row['tests'] for row in result['unit_timings']],units)
        self.assertEqual(result['tests'],3)

    def test_bad_cache_is_ignored_and_valid_values_are_filtered(self):
        from tools import check_tests as runner
        with tempfile.TemporaryDirectory() as temporary:
            cache=Path(temporary)/'timings.json'
            for content in ('bad json','[]','{"version":2,"units":{}}'):
                cache.write_text(content)
                self.assertEqual(runner.load_duration_cache(cache),{})
            cache.write_text(json.dumps({'version':1,'units':{'good':2,'zero':0,'negative':-1,
                'true':True,'string':'2','nan':float('nan'),'infinity':float('inf')}}))
            self.assertEqual(runner.load_duration_cache(cache),{'good':2})
            with patch.object(runner.os,'replace',side_effect=OSError('read only')):
                runner.save_duration_cache(cache,{'good':3})
            self.assertEqual(list(cache.parent.glob('.timings-*')),[])
            with patch.object(runner.os,'replace',side_effect=OSError('read only')), \
                 patch.object(Path,'unlink',side_effect=OSError('cleanup unavailable')):
                runner.save_duration_cache(cache,{'good':3})

    def test_persistent_worker_retains_module_import_paths_for_later_lazy_imports(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);(root/'tests').mkdir();(root/'helpers').mkdir()
            (root/'helpers/lazy_helper.py').write_text('VALUE=17\n')
            (root/'tests/test_path_probe.py').write_text('''import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'helpers'))
class Probe(unittest.TestCase):
 def test_first(self):pass
 def test_second(self):
  import lazy_helper
  self.assertEqual(lazy_helper.VALUE,17)
''')
            script='''import json,sys
from tools.check_tests import run_worker
rows=[run_worker(sys.argv[1],['test_path_probe.Probe.test_'+name]) for name in ('first','second')]
print(json.dumps(rows))
'''
            result=subprocess.run([sys.executable,'-B','-c',script,str(root)],
                cwd=ROOT,text=True,capture_output=True,timeout=15)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            rows=json.loads(result.stdout)
            self.assertEqual([row['bad'] for row in rows],[[],[]],rows)
            self.assertEqual(rows[0]['pid'],rows[1]['pid'])

if __name__=='__main__':unittest.main()
