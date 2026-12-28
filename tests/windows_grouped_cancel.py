"""Run the genuine Windows console cancellation probe in an isolated console."""
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import traceback


FIXTURE = r'''import os,signal,subprocess,sys,time,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class Probe(unittest.TestCase):
 def slow(self,name,separate_group):
  print('PYTHON INTERRUPT DETAIL '+name,flush=True)
  (ROOT/('worker-'+name+'.pid')).write_text(str(os.getpid()))
  child="import os,signal,sys,time;from pathlib import Path;signal.signal(signal.SIGINT,signal.SIG_IGN);signal.signal(signal.SIGBREAK,signal.SIG_IGN);print('NATIVE DETAIL '+sys.argv[2],flush=True);Path(sys.argv[1]).write_text(str(os.getpid()));time.sleep(60)"
  flags=subprocess.CREATE_NEW_PROCESS_GROUP if separate_group else 0
  process=subprocess.Popen([sys.executable,'-u','-c',child,str(ROOT/('native-'+name+'.pid')),name],creationflags=flags,stdout=sys.stdout,stderr=sys.stderr)
  process.wait()
 def test_00_done(self):print('COMPLETED DETAIL',flush=True);(ROOT/'completed').touch()
 def test_01_slow(self):self.slow('first',False)
 def test_02_slow(self):self.slow('second',True)
 def test_03_queued(self):(ROOT/'queued-third').touch()
 def test_04_queued(self):(ROOT/'queued-fourth').touch()
'''


def process_api():
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    kernel.TerminateProcess.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.restype = wintypes.BOOL
    return kernel


def probe(runner, root):
    kernel = process_api()
    handles = {}
    def track(pid):
        if pid not in handles:
            handle = kernel.OpenProcess(0x00100001, False, pid)  # SYNCHRONIZE + TERMINATE for owned cleanup
            if not handle:
                raise ctypes.WinError(ctypes.get_last_error())
            handles[pid] = handle
    def alive(pid):
        value = kernel.WaitForSingleObject(handles[pid], 0)
        if value not in (0, 258):
            raise ctypes.WinError(ctypes.get_last_error())
        return value == 258
    taskkill = str(Path(os.environ.get('SystemRoot', 'C:/Windows')) / 'System32/taskkill.exe')
    def stop_tree(pid):
        # An open handle identifies this exact process; never kill a reused PID.
        try:
            if alive(pid):
                subprocess.run([taskkill, '/F', '/T', '/PID', str(pid)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        except (OSError, subprocess.SubprocessError) as error:
            proof.setdefault('cleanup_errors', []).append(str(error))
        # This fallback uses the held handle, never a possibly recycled PID.
        if alive(pid):
            kernel.TerminateProcess(handles[pid], 1)
            kernel.WaitForSingleObject(handles[pid], 5000)
    def markers():
        found = {}
        for path in root.glob('*.pid'):
            try:
                text = path.read_text().strip()
            except OSError:
                continue
            if text.isdecimal():
                found[path.name] = int(text)
        return found
    root.mkdir(parents=True, exist_ok=True)
    (root / 'tests').mkdir()
    (root / 'tests/test_latex_windows_interrupt_probe.py').write_text(FIXTURE, encoding='utf-8')
    report = root / 'result.json'
    environment = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONUTF8': '1'}
    process = sentinel = None
    proof = dict(platform=sys.platform, event='CTRL_BREAK_EVENT',
                 creationflags='CREATE_NEW_PROCESS_GROUP', passed=False)
    try:
        process = subprocess.Popen([sys.executable, '-B', str(runner), '--root', str(root),
            '--report', str(report), '--jobs', '2'], cwd=runner.parent.parent,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding='utf-8', errors='replace', env=environment)
        track(process.pid)
        sentinel = subprocess.Popen([sys.executable, '-B', '-c', 'import time;time.sleep(60)'],
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=environment)
        required = {'worker-first.pid', 'worker-second.pid', 'native-first.pid', 'native-second.pid'}
        deadline = time.monotonic() + 15
        while not required.issubset(markers()):
            assert process.poll() is None, 'Runner exited before native fixtures started'
            assert time.monotonic() < deadline, 'Windows worker/native fixtures did not become ready'
            time.sleep(.02)
        owned = {markers()[name] for name in required}
        assert len(owned) == 4 and sentinel.pid not in owned
        for pid in owned:
            track(pid)
        assert all(alive(pid) for pid in owned)
        assert (root / 'completed').is_file()
        started = time.monotonic()
        process.send_signal(signal.CTRL_BREAK_EVENT)
        output, error = process.communicate(timeout=12)
        (root / 'runner.stdout.log').write_text(output, encoding='utf-8')
        (root / 'runner.stderr.log').write_text(error, encoding='utf-8')
        assert process.returncode == 130, (process.returncode, output, error)
        assert sentinel.poll() is None, 'Cancellation killed the unrelated process group'
        assert 'Traceback' not in output + error and not error, error
        data = json.loads(report.read_text(encoding='utf-8'))
        assert data['interrupted'] is True
        assert (data['tests'], data['selected_tests'], data['failures']) == (1, 5, 0), data
        assert len(data['unfinished_tests']) == 4, data
        assert all('test_00_done' not in name for name in data['unfinished_tests'])
        assert not (root / 'queued-third').exists() and not (root / 'queued-fourth').exists()
        assert 'Interrupted' in output and 'tests passed' not in output
        assert data['timings'][0]['interrupted'] is True
        assert sum(row['tests'] for row in data['timings'][0]['worker_timings']) == 1
        log = next((root / 'tests/.check-test-logs').glob('*.log')).read_text(encoding='utf-8')
        for message in ('COMPLETED DETAIL', 'PYTHON INTERRUPT DETAIL first',
                        'NATIVE DETAIL first', 'NATIVE DETAIL second'):
            assert message in log, (message, log)
        deadline = time.monotonic() + 3
        while any(alive(pid) for pid in owned) and time.monotonic() < deadline:
            time.sleep(.02)
        assert not any(alive(pid) for pid in owned), 'Owned worker or native process survived cancellation'
        proof.update(passed=True, exit_status=process.returncode, partial_report=data,
                     owned_pids=sorted(owned), pid_roles={name: markers()[name] for name in sorted(required)},
                     owned_processes_gone=True, unrelated_sentinel_pid=sentinel.pid,
                     unrelated_sentinel_survived=True, seconds=round(time.monotonic() - started, 3))
    except BaseException:
        proof['error'] = traceback.format_exc()
        raise
    finally:
        try:
            # Recheck handles, including all known markers if startup failed.
            for pid in markers().values():
                if pid not in handles:
                    try:
                        track(pid)
                    except OSError:
                        pass
            ordered = ([process.pid] if process is not None and process.pid in handles else [])
            ordered += [pid for pid in handles if process is None or pid != process.pid]
            for pid in ordered:
                try:
                    stop_tree(pid)
                except OSError as error:
                    proof.setdefault('cleanup_errors', []).append(str(error))
            if process is not None and not (root / 'runner.stdout.log').exists():
                try:
                    output, error = process.communicate(timeout=5)
                    (root / 'runner.stdout.log').write_text(output, encoding='utf-8')
                    (root / 'runner.stderr.log').write_text(error, encoding='utf-8')
                except subprocess.TimeoutExpired:
                    proof.setdefault('cleanup_errors', []).append('Runner pipes did not close after cleanup')
        finally:
            if sentinel is not None and sentinel.poll() is None:
                sentinel.terminate()
                sentinel.wait(timeout=5)
            for handle in handles.values():
                kernel.CloseHandle(handle)
            (root / 'windows-proof.json').write_text(json.dumps(proof, indent=2) + '\n', encoding='utf-8')
    return proof


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runner', type=Path, required=True)
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args(argv)
    if os.name != 'nt':
        parser.error('This fixture requires genuine Windows console events')
    proof = probe(args.runner.resolve(), args.root.resolve())
    print(json.dumps(proof, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
