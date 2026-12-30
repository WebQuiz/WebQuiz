"""Grouped reporting must retain diagnostics without leaking nested output."""
import json
import os
import signal
import time
import shutil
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

    def test_worker_duration_uses_high_resolution_clock_when_deadline_clock_does_not_tick(self):
        from tools import check_tests as runner
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(sys, 'path', list(sys.path)), \
             patch.object(runner, 'run_suite', return_value={'complete': True}), \
             patch.object(runner.time, 'monotonic', return_value=100) as deadline_clock, \
             patch.object(runner.time, 'perf_counter', side_effect=[12, 12.125]):
            result = runner.run_worker(temporary, ['timing_probe.Probe.test_short'])
        self.assertEqual(result['seconds'], .125)
        self.assertEqual(result['pid'], os.getpid())
        deadline_clock.assert_not_called()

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

    def test_cached_longest_units_start_first_without_reordering_diagnostics(self):
        source = '''import os,time,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class Probe(unittest.TestCase):
 def mark(self,name):
  (ROOT/(name+'-started')).write_text(str(os.getpid()))
 def early(self,name):
  self.mark(name)
  deadline=time.monotonic()+5
  while not all((ROOT/(n+'-started')).exists() for n in ('second','third')):
   self.assertLess(time.monotonic(),deadline,'Both longest units must start first')
   time.sleep(.01)
  self.fail(name+' failure')
 def test_first(self):
  # Record causes, not timestamps: several starts can share one Windows tick.
  (ROOT/'first-saw').write_text(','.join(n for n in ('second','third') if (ROOT/(n+'-started')).is_file()))
  self.mark('first');self.fail('first failure')
 def test_second(self):self.early('second')
 def test_third(self):self.early('third')
'''
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);(root/'tests').mkdir()
            (root/'tests/test_latex_dispatch_probe.py').write_text(source)
            cache=root/'tests/.check-test-logs/timings.json';cache.parent.mkdir()
            cache.write_text(json.dumps({'version':1,'units':{
                'test_latex_dispatch_probe.Probe.test_first':2,
                'test_latex_dispatch_probe.Probe.test_second':9,
                'test_latex_dispatch_probe.Probe.test_third':4}}))
            report=root/'result.json'
            result=subprocess.run([sys.executable,'-B',str(ROOT/'tools/check_tests.py'),
                '--root',str(root),'--report',str(report),'--jobs','2'],
                text=True,capture_output=True,timeout=20)
            self.assertEqual(result.returncode,1,result.stdout+result.stderr)
            self.assertEqual((root/'first-saw').read_text(), 'second,third')
            self.assertTrue(all((root/(name+'-started')).is_file()
                                for name in ('first','second','third')))
            data=json.loads(report.read_text())
            self.assertEqual((data['tests'],data['failures']),(3,3))
            self.assertEqual([row['tests'][0] for row in data['timings'][0]['units']],
                ['test_latex_dispatch_probe.Probe.test_'+name for name in ('first','second','third')])
            log=(root/'tests/.check-test-logs/latex-and-tex4ht.log').read_text()
            self.assertLess(log.index('first failure'),log.index('second failure'))
            self.assertLess(log.index('second failure'),log.index('third failure'))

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

    def test_crashed_worker_does_not_cancel_unrelated_queued_tests(self):
        source = "import os,time,unittest\nfrom pathlib import Path\n" \
                 "ROOT=Path(__file__).resolve().parents[1]\nclass Probe(unittest.TestCase):\n" \
                 " def test_01_crash(self):os._exit(7)\n" \
                 " def test_02_wait(self):\n  deadline=time.monotonic()+5\n" \
                 "  while not (ROOT/'later-ran').exists() and time.monotonic()<deadline:time.sleep(.01)\n" \
                 "  self.assertTrue((ROOT/'later-ran').exists())\n" \
                 " def test_03_later(self):(ROOT/'later-ran').touch()\n"
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);(root/'tests').mkdir()
            (root/'tests/test_latex_crash_probe.py').write_text(source)
            report=root/'result.json'
            result=subprocess.run([sys.executable,'-B',str(ROOT/'tools/check_tests.py'),
                '--root',str(root),'--report',str(report),'--jobs','2'],
                text=True,capture_output=True,timeout=15)
            self.assertEqual(result.returncode,1,result.stdout+result.stderr)
            data=json.loads(report.read_text())
            self.assertFalse(data['interrupted'])
            self.assertEqual(data['failures'],1)
            self.assertTrue((root/'later-ran').exists())
            log=(root/'tests/.check-test-logs/latex-and-tex4ht.log').read_text()
            self.assertIn('Worker exited',log)

    @staticmethod
    def live_process(pid):
        try:
            result=subprocess.run(['ps','-o','stat=','-p',str(pid)],capture_output=True,text=True)
        except OSError:
            result=None
        if result is None or result.returncode and result.stderr.strip():
            # Restricted test environments can deny ps even for our own PIDs.
            try:
                os.kill(pid,0)
            except ProcessLookupError:
                return False
            except PermissionError:
                return True
            return True
        return bool(result.stdout.strip()) and not result.stdout.strip().startswith('Z')

    def check_interruption(self, *, whole_group=False, serial_fixture=False, remove_report_parent=False, optional_break=False):
        try:
            inspection=subprocess.run(['ps','-o','stat=','-p',str(os.getpid())],
                                      capture_output=True,text=True)
        except OSError as error:
            self.skipTest('Process inspection is unavailable: '+str(error))
        if inspection.returncode or not inspection.stdout.strip():
            self.skipTest('Process inspection is unavailable in this environment')
        source = '''import os,signal,subprocess,sys,time,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class Probe(unittest.TestCase):
 FIXTURE
 def slow(self,name,detached):
  print('PYTHON INTERRUPT DETAIL '+name,flush=True)
  (ROOT/('worker-'+name+'.pid')).write_text(str(os.getpid()))
  child="import os,signal,sys,time;from pathlib import Path;signal.signal(signal.SIGINT,signal.SIG_IGN);signal.signal(signal.SIGTERM,signal.SIG_IGN);print('NATIVE DETAIL '+sys.argv[2],flush=True);Path(sys.argv[1]).write_text(str(os.getpid()));time.sleep(60)"
  process=subprocess.Popen([sys.executable,'-u','-c',child,str(ROOT/('native-'+name+'.pid')),name],start_new_session=detached)
  process.wait()
 def test_00_done(self):print('COMPLETED DETAIL',flush=True);(ROOT/'completed').touch()
 def test_01_slow(self):self.slow('first',False)
 def test_02_slow(self):self.slow('second',True)
 def test_03_queued(self):(ROOT/'queued-third').touch()
 def test_04_queued(self):(ROOT/'queued-fourth').touch()
'''
        fixture = '@classmethod\n def setUpClass(cls):pass' if serial_fixture else ''
        source=source.replace('FIXTURE',fixture)
        with tempfile.TemporaryDirectory(prefix='webquiz-runner-interrupt-') as temporary:
            root=Path(temporary);(root/'tests').mkdir()
            module='settings_recovery' if serial_fixture else 'latex'
            (root/'tests'/('test_'+module+'_interrupt_probe.py')).write_text(source)
            report=root/'requested-report/result.json';report.parent.mkdir()
            jobs=1 if serial_fixture else 2
            command=[sys.executable,'-B',str(ROOT/'tools/check_tests.py')]
            if optional_break:
                helper=("import os,signal,sys;from pathlib import Path;from tools import check_tests;"
                        "original=signal.getsignal(signal.SIGUSR1);signal.SIGBREAK=signal.SIGUSR1;"
                        "status=check_tests.main(sys.argv[1:]);"
                        "assert signal.getsignal(signal.SIGUSR1)==original;"
                        "Path(os.environ['WEBQUIZ_BREAK_RESTORED']).write_text('restored');sys.exit(status)")
                command=[sys.executable,'-B','-c',helper]
            process=subprocess.Popen(command+[
                '--root',str(root),'--report',str(report),'--jobs',str(jobs)],
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,start_new_session=True,cwd=ROOT,
                env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1',
                     'WEBQUIZ_BREAK_RESTORED':str(root/'break-handler-restored')})
            sentinel=None
            try:
                sentinel=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'],
                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
                deadline=time.monotonic()+10
                while sum(path.read_text().strip().isdecimal() for path in root.glob('native-*.pid'))<jobs:
                    self.assertIsNone(process.poll(),'Runner exited before native fixtures started')
                    self.assertLess(time.monotonic(),deadline,'Native fixtures did not start')
                    time.sleep(.02)
                self.assertTrue((root/'completed').exists())
                pids={int(path.read_text()) for path in root.glob('*.pid')}
                if remove_report_parent:
                    shutil.rmtree(report.parent)
                interrupted=time.monotonic()
                if optional_break:
                    process.send_signal(signal.SIGUSR1)
                elif whole_group:
                    os.killpg(process.pid,signal.SIGINT)
                    time.sleep(.05)
                    if process.poll()is None:os.killpg(process.pid,signal.SIGINT)
                else:process.send_signal(signal.SIGINT)
                output,error=process.communicate(timeout=7)
                self.assertEqual(process.returncode,130,output+error)
                self.assertIsNone(sentinel.poll(),'Cancellation killed an unrelated process')
                if optional_break:self.assertEqual((root/'break-handler-restored').read_text(),'restored')
                self.assertLess(time.monotonic()-interrupted,5)
                self.assertEqual(error,'',error)
                self.assertNotIn('Traceback',output)
                data=json.loads(report.read_text())
                self.assertTrue(data['interrupted'])
                self.assertEqual((data['tests'],data['selected_tests'],data['failures']),(1,5,0))
                self.assertEqual(len(data['unfinished_tests']),4)
                self.assertTrue(all('test_00_done'not in name for name in data['unfinished_tests']))
                self.assertFalse((root/'queued-third').exists())
                self.assertFalse((root/'queued-fourth').exists())
                self.assertIn('Interrupted',output)
                self.assertNotIn('tests passed',output)
                self.assertNotIn('NATIVE DETAIL',output)
                self.assertTrue(data['timings'][0]['interrupted'])
                self.assertEqual(sum(w['tests'] for w in data['timings'][0]['worker_timings']),1)
                log=next((root/'tests/.check-test-logs').glob('*.log')).read_text()
                for message in ('COMPLETED DETAIL','PYTHON INTERRUPT DETAIL first','NATIVE DETAIL first'):
                    self.assertIn(message,log)
                if jobs==2:self.assertIn('NATIVE DETAIL second',log)
                deadline=time.monotonic()+2
                while any(self.live_process(pid) for pid in pids) and time.monotonic()<deadline:
                    time.sleep(.02)
                self.assertFalse(any(self.live_process(pid) for pid in pids),'Owned worker/native child survived cancellation')
            finally:
                try:
                    # Ask the owned runner to clean even an incompletely started
                    # fixture before falling back to its named worker/native PIDs.
                    if process.poll()is None:
                        try:process.send_signal(signal.SIGINT)
                        except OSError:pass
                        try:process.communicate(timeout=5)
                        except subprocess.TimeoutExpired:pass
                    for marker in root.glob('*.pid'):
                        try:
                            pid=int(marker.read_text())
                            if self.live_process(pid):
                                if os.getpgid(pid)==pid:os.killpg(pid,signal.SIGKILL)
                                else:os.kill(pid,signal.SIGKILL)
                        except (OSError,ValueError):pass
                    if process.poll()is None:
                        os.killpg(process.pid,signal.SIGKILL)
                        process.communicate(timeout=3)
                finally:
                    # An inspection/cleanup failure must never skip this sibling.
                    if sentinel is not None and sentinel.poll()is None:
                        sentinel.terminate()
                        sentinel.wait(timeout=3)

    @unittest.skipUnless(os.name=='posix','POSIX signals and owned process groups')
    def test_parent_only_sigint_cancels_queued_units_and_native_children(self):
        self.check_interruption()

    @unittest.skipUnless(os.name=='posix','POSIX signals and owned process groups')
    def test_whole_group_sigint_keeps_partial_report_after_report_parent_removed(self):
        self.check_interruption(whole_group=True,remove_report_parent=True)

    @unittest.skipUnless(os.name=='posix','POSIX signals and owned process groups')
    def test_serial_class_fixture_interrupt_records_completed_methods(self):
        self.check_interruption(serial_fixture=True)

    @unittest.skipUnless(os.name=='posix' and hasattr(signal,'SIGUSR1'),
                         'Portable optional SIGBREAK simulation needs SIGUSR1')
    def test_optional_sigbreak_cancels_and_restores_the_previous_handler(self):
        self.check_interruption(optional_break=True)

    @unittest.skipUnless(os.name == 'nt', 'Requires genuine Windows console CTRL_BREAK_EVENT')
    def test_windows_ctrl_break_cancels_owned_process_groups_and_retains_partial_report(self):
        with tempfile.TemporaryDirectory(prefix='webquiz-windows-runner-') as temporary:
            root = Path(temporary) / 'probe'
            startup = subprocess.STARTUPINFO()
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = subprocess.SW_HIDE
            controller = None
            try:
                # A dedicated console works even when CI itself has no console.
                controller = subprocess.Popen([sys.executable, '-B', str(ROOT / 'tests/windows_grouped_cancel.py'),
                    '--runner', str(ROOT / 'tools/check_tests.py'), '--root', str(root)],
                    cwd=ROOT, creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=startup,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding='utf-8', errors='replace',
                    env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONUTF8': '1'})
                output, error = controller.communicate(timeout=60)
                self.assertEqual(controller.returncode, 0, output + error)
                proof = json.loads((root / 'windows-proof.json').read_text(encoding='utf-8'))
                self.assertTrue(proof['passed'], proof)
                self.assertEqual(proof['exit_status'], 130)
                self.assertTrue(proof['partial_report']['interrupted'])
                self.assertTrue(proof['owned_processes_gone'])
                self.assertTrue(proof['unrelated_sentinel_survived'])
            finally:
                if controller is not None and controller.poll() is None:
                    # A test timeout must not orphan the controller's owned tree.
                    taskkill = str(Path(os.environ.get('SystemRoot', 'C:/Windows')) / 'System32/taskkill.exe')
                    try:
                        subprocess.run([taskkill, '/F', '/T', '/PID', str(controller.pid)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
                    except (OSError, subprocess.SubprocessError):
                        pass
                    finally:
                        if controller.poll() is None:
                            controller.kill()
                        controller.communicate(timeout=5)
                diagnostics = os.environ.get('WEBQUIZ_TEST_DIAGNOSTICS')
                if diagnostics and root.exists():
                    destination = Path(diagnostics) / 'windows-grouped-cancellation'
                    shutil.copytree(root, destination, dirs_exist_ok=True)

if __name__=='__main__':unittest.main()
