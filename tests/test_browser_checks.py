"""Real-browser scheduling and cancellation without launching Chrome."""
from contextlib import redirect_stderr
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools import check_browsers as browsers

_RUN_CHECK = browsers.run_check


def run_check_with_worker_identity(task, progress):
    """Pass the spawned worker's identity through an intervening launcher."""
    name, root, destination, command = task
    # Windows virtual-environment Python can introduce a launcher process.
    # A native child's PPID therefore need not identify its persistent worker.
    relay = "import subprocess,sys;raise SystemExit(subprocess.call(sys.argv[1:]))"
    command = [sys.executable, '-c', relay, *command, str(os.getpid())]
    return _RUN_CHECK((name, root, destination, command), progress)


class BrowserCheckTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.directory=Path(temporary.name);self.output=self.directory/'reports'
        reporter=patch('setup.report');self.report=reporter.start();self.addCleanup(reporter.stop)

    def command(self,root,name,destination,cache):
        return [sys.executable,'-u','-c',"import sys;print('stdout:'+sys.argv[1]);print('stderr:'+sys.argv[1],file=sys.stderr)",name]

    def test_default_and_explicit_limits_run_concurrently_with_separate_logs(self):
        names=list(browsers.DEFAULT_CHECKS)
        program=self.directory/'checks.py'
        program.write_text('''import os,sys,time
from pathlib import Path
folder,name,expected,worker=Path(sys.argv[1]),sys.argv[2],int(sys.argv[3]),sys.argv[4]
assert int(worker)!=os.getppid(), 'Fixture must exercise an intermediary launcher'
(folder/(name+'.worker')).write_text(worker)
(folder/(name+'.started')).touch()
deadline=time.monotonic()+10
while len(list(folder.glob('*.started')))<expected:
 if time.monotonic()>deadline:raise RuntimeError('insufficient concurrency')
 time.sleep(.01)
print('stdout:'+name,flush=True)
print('stderr:'+name,file=sys.stderr,flush=True)
''')
        for requested,expected in ((None,8),(3,3)):
            with self.subTest(jobs=requested):
                output=self.output/str(expected);output.mkdir(parents=True)
                def command(root,name,destination,cache):
                    return [sys.executable,'-u',str(program),str(output),name,str(expected)]
                with patch.object(browsers,'browser_command',side_effect=command), \
                     patch.object(browsers,'run_check',new=run_check_with_worker_identity):
                    rows=browsers.run(ROOT,output,names,jobs=requested)
                self.assertEqual([row['name'] for row in rows],names)
                self.assertTrue(all(row['passed'] for row in rows))
                self.assertEqual(len({path.read_text() for path in output.glob('*.worker')}),expected)
                self.assertEqual(json.loads((output/'results.json').read_text()),rows)
                self.assertFalse(json.loads((output/'summary.json').read_text())['interrupted'])
                for name in names:
                    log=(output/name/'run.log').read_text()
                    self.assertIn('stdout:'+name,log);self.assertIn('stderr:'+name,log)

    def test_serial_uses_selected_order_and_deduplicates_checks(self):
        with patch.object(browsers,'browser_command',side_effect=self.command):
            rows=browsers.run(ROOT,self.output,['mathjax','reload','mathjax','interface'],jobs=1)
        self.assertEqual([row['name'] for row in rows],['mathjax','reload','interface'])
        self.assertTrue(all(row['passed'] for row in rows))

    def test_failure_and_launch_error_keep_logs_without_cancelling_later_checks(self):
        def command(root,name,destination,cache):
            if name=='start-page':return [str(self.directory/'missing-program')]
            if name=='reload':return [sys.executable,'-u','-c',"print('failure detail');raise SystemExit(1)"]
            return self.command(root,name,destination,cache)
        names=['reload','start-page','mathjax','interface']
        with patch.object(browsers,'browser_command',side_effect=command):
            rows=browsers.run(ROOT,self.output,names,jobs=2)
        self.assertEqual([row['passed'] for row in rows],[False,False,True,True])
        self.assertIn('failure detail',(self.output/'reload/run.log').read_text())
        self.assertTrue((self.output/'interface/run.log').is_file())

    def test_timeout_cleans_owned_command_and_keeps_partial_log(self):
        process=Mock();process.__enter__=Mock(return_value=process);process.__exit__=Mock(return_value=False)
        process.wait.side_effect=[subprocess.TimeoutExpired(['probe'],240),0];process.pid=12345
        with patch.object(browsers.subprocess,'Popen',return_value=process),patch.object(browsers,'stop_processes') as cleanup:
            row=browsers.run_check(('reload',ROOT,self.output,['probe']),lambda result:None)
        cleanup.assert_called_once_with([12345],include_roots=True)
        self.assertFalse(row['passed']);self.assertIn('timed out',(self.output/'run.log').read_text())

    def test_platform_dispatch_and_default_selection_are_explicit(self):
        self.assertIn('accessibility',browsers.DEFAULT_CHECKS)
        for name in ('firefox','edge','safari'):self.assertNotIn(name,browsers.DEFAULT_CHECKS)
        for name,expected in [('accessibility','chrome'),('firefox','firefox'),('edge','edge'),('safari','safari')]:
            command=browsers.browser_command(ROOT,name,self.output,Path('/cache'))
            self.assertEqual(command[command.index('--browser')+1],expected)
            self.assertEqual(command[command.index('--asset-cache')+1],str(Path('/cache')))
            self.assertIn(str(ROOT/'tests/browser_platforms.py'),command)

    def test_cli_forwards_selection_cache_workers_and_cancellation_status(self):
        for flags,expected in (([],8),(['--jobs','3'],3),(['-j','1'],1)):
            with self.subTest(flags=flags),patch.object(browsers,'run',return_value=[{'passed':True}]) as run:
                self.assertEqual(browsers.main(['--only','reload','--asset-cache','/cache',*flags]),0)
                run.assert_called_once_with(output=None,names=['reload'],asset_cache=Path('/cache'),jobs=expected)
        with patch.object(browsers,'run',side_effect=KeyboardInterrupt):self.assertEqual(browsers.main([]),130)
        with patch.object(browsers,'run',return_value=[{'passed':False}]):self.assertEqual(browsers.main([]),1)

    def test_invalid_workers_rejected_before_output_mutations(self):
        for value in (0,-1):
            with self.subTest(jobs=value):
                with self.assertRaises(ValueError):browsers.run(ROOT,self.output,jobs=value)
                self.assertFalse(self.output.exists())
                with patch.object(browsers,'run') as run,redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):browsers.main(['--jobs',str(value)])
                run.assert_not_called()

    @unittest.skipUnless(os.name in ('posix','nt'),'Native process signalling required')
    def test_real_parent_only_cancellation_preserves_partial_logs_and_stops_native_trees(self):
        from process_cancellation import check_cancelled
        check_cancelled(self,ROOT,'browser')

    @unittest.skipUnless(os.name in ('posix','nt'),'Native process signalling required')
    def test_real_serial_cancellation_stops_native_tree(self):
        from process_cancellation import check_cancelled
        check_cancelled(self,ROOT,'browser',workers=1)

    @unittest.skipUnless(os.name=='posix','POSIX process-group signals required')
    def test_real_whole_group_cancellation_leaves_unrelated_sentinel(self):
        from process_cancellation import check_cancelled
        check_cancelled(self,ROOT,'browser',whole_group=True)

if __name__=='__main__':unittest.main()
