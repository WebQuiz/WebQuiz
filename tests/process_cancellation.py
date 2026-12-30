"""Real, Chrome-free cancellation fixtures shared by maintainer runner tests."""
from contextlib import nullcontext
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import traceback


def alive(pid):
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel.GetExitCodeProcess.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
        finally:
            kernel.CloseHandle(handle)
    result = subprocess.run(['ps', '-o', 'stat=', '-p', str(pid)], capture_output=True, text=True)
    return bool(result.stdout.strip()) and not result.stdout.strip().startswith('Z')


def check_cancelled(case, root, mode, *, workers=2, whole_group=False, foreground=None):
    """Interrupt only our new coordinator; its native children resist signals."""
    if os.name == 'nt' and os.environ.get('WEBQUIZ_TEST_CANCEL_CONSOLE') != '1':
        # CI shells may not own a console. A separate controller gives the
        # child group real CTRL_BREAK delivery without touching the CI host.
        controller = "import sys,unittest;from pathlib import Path;sys.path.insert(0,str(Path(sys.argv[1])/'tests'));from process_cancellation import check_cancelled;check_cancelled(unittest.TestCase(),Path(sys.argv[1]),sys.argv[2],workers=int(sys.argv[3]),foreground=sys.argv[4] or None)"
        result = subprocess.run([sys.executable, '-B', '-c', controller, str(root), mode, str(workers), foreground or ''],
            creationflags=subprocess.CREATE_NEW_CONSOLE, capture_output=True, text=True, timeout=45,
            env={**os.environ, 'WEBQUIZ_TEST_CANCEL_CONSOLE':'1', 'PYTHONDONTWRITEBYTECODE':'1'})
        case.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        return
    if os.name == 'posix':
        try:
            probe = subprocess.run(['ps', '-o', 'stat=', '-p', str(os.getpid())], capture_output=True, text=True)
        except OSError as error:
            case.skipTest('Process inspection unavailable: '+str(error))
        if probe.returncode or not probe.stdout.strip():
            case.skipTest('Process inspection unavailable')
    diagnostics = os.environ.get('WEBQUIZ_TEST_DIAGNOSTICS')
    if diagnostics:
        retained = Path(diagnostics)
        retained.mkdir(parents=True, exist_ok=True)
        label = f'cancellation-{mode}-{foreground or "direct"}-{workers}-'
        context = nullcontext(tempfile.mkdtemp(prefix=label, dir=retained))
    else:
        context = tempfile.TemporaryDirectory(prefix='webquiz-cancel-check-')
    with context as temporary:
        directory = Path(temporary)
        proof = dict(platform=sys.platform, mode=mode, foreground=foreground,
                     workers=workers, passed=False, communicate_timeout=10)
        output = error = ''
        def markers():
            result = {}
            for path in directory.glob('*.pid'):
                try:
                    value = path.read_text().strip()
                except OSError:
                    continue
                if value.isdecimal():
                    result[path.name] = int(value)
            return result
        def live_markers():
            result = {}
            for name, pid in markers().items():
                try:
                    result[name] = alive(pid)
                except OSError as inspection_error:
                    result[name] = str(inspection_error)
            return result
        helper = directory/'helper.py'
        helper.write_text(r'''import json,os,signal,subprocess,sys,time
from pathlib import Path
root,folder,mode=Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3]
sys.path.insert(0,str(root))
from tools import check_browsers as browsers
if mode=='images':from tools import check_images as images
NATIVE="import os,signal,sys,time;from pathlib import Path;signal.signal(signal.SIGINT,signal.SIG_IGN);signal.signal(signal.SIGTERM,signal.SIG_IGN);signal.signal(getattr(signal,'SIGBREAK',signal.SIGINT),signal.SIG_IGN);print('NATIVE OUTPUT',flush=True);Path(sys.argv[1]).write_text(str(os.getpid()));time.sleep(60)"
def fake_command(root,name,destination,cache):
    if name=='interface':return [sys.executable,'-u','-c',"print('COMPLETE OUTPUT',flush=True)"]
    index=('start-page','reload','dependencies','mathjax').index(name)
    code="import os,subprocess,sys,time;from pathlib import Path;folder=Path(sys.argv[1]);name=sys.argv[2];(folder/('worker-'+name+'.pid')).write_text(str(os.getppid()));(folder/('check-'+name+'.pid')).write_text(str(os.getpid()));kw={'creationflags':subprocess.CREATE_NEW_PROCESS_GROUP} if os.name=='nt' else {'start_new_session':True};child=subprocess.Popen([sys.executable,'-u','-c',sys.argv[3],str(folder/('native-'+name+'.pid'))],**kw);child.wait()"
    if index>=int(sys.argv[4]):
        return [sys.executable,'-c',"from pathlib import Path;import sys;Path(sys.argv[1]).touch()",str(folder/('queued-'+name))]
    return [sys.executable,'-u','-c',code,str(folder),name,NATIVE]
def fake_group(pages,options):
    result=[]
    for page in pages:
        if page.page_out=='complete':
            row=images.ImageResult(page.page_out,True,'')
            result.append(row)
            options.report_progress([row])
            (folder/'completed-image').touch()
        else:
            name=page.page_out
            (folder/('worker-'+name+'.pid')).write_text(str(os.getpid()))
            if name.startswith('queued'):
                (folder/name).touch()
            else:
                kw={'creationflags':subprocess.CREATE_NEW_PROCESS_GROUP} if os.name=='nt' else {'start_new_session':True}
                child=subprocess.Popen([sys.executable,'-u','-c',NATIVE,str(folder/('native-'+name+'.pid'))],**kw)
                child.wait()
    return result
browsers.browser_command=fake_command
if mode=='images':
 images.run_group=fake_group
 images.expand_pages=lambda *args:[images.Convert('source',page_out='complete'),images.Convert('source',page_out='active-first')]+([images.Convert('second',page_out='active-second')] if int(sys.argv[4])==2 else [])+[images.Convert('third',page_out='queued-third'),images.Convert('fourth',page_out='queued-fourth')]
if __name__=='__main__':
    (folder/'coordinator.pid').write_text(str(os.getpid()))
    if mode=='browser':
        names=['interface','start-page']+(['reload'] if int(sys.argv[4])==2 else [])+['dependencies','mathjax']
        sys.exit(browsers.main(['--output',str(folder/'output'),'--jobs',sys.argv[4]]+sum((['--only',name] for name in names),[])))
    sys.exit(images.main(['--examples-dir',str(folder),'--check-only','--workers',sys.argv[4],'--quiet','--summary']))
''', encoding='utf-8')
        options = ({'creationflags':subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == 'nt' else {'start_new_session':True})
        command = [sys.executable, '-B', str(helper), str(root), str(directory), mode, str(workers)]
        if foreground:
            shim = directory/'uv_shim.py'
            shim.write_text("import os,subprocess,sys;from pathlib import Path;Path(sys.argv[1]).write_text(str(os.getpid()));child=subprocess.Popen(sys.argv[2:]);\ntry:sys.exit(child.wait())\nexcept KeyboardInterrupt:sys.exit(130)\n")
            launcher = directory/'foreground_launcher.py'
            launcher.write_text('''import sys
from pathlib import Path
root,folder,kind=Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3]
sys.path.insert(0,str(root))
from tools import webquiz_build as docs
from tools.webquiz_process import run_foreground
command=sys.argv[4:]
docs.image_command=lambda *args:command
if kind=='docs':
 docs.build_pdf=lambda *args,**kwargs:(folder/'later-stage').touch()
 status=docs.main(['--images','--pdf'],root=root)
elif kind=='setup':
 import setup
 def release(**kwargs):
  setup.check_manual_images(root)
  (folder/'later-stage').touch()
  return True
 setup.release=release
 status=setup.main(['release','--check-only','--skip-cdn'])
else:
 try:run_foreground(command,grace=.05,capture_output=True,text=True)
 except KeyboardInterrupt:
  print('INTERRUPTED FALLBACK',flush=True)
  status=130
 else:
  (folder/'later-stage').touch()
  status=0
sys.exit(status)
''')
            command=[sys.executable,'-B',str(launcher),str(root),str(directory),foreground,
                     sys.executable,'-B',str(shim),str(directory/'uv-shim.pid'),*command]
        process = subprocess.Popen(command,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **options,
            env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
        sentinel = subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(60)'],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options)
        proof.update(process_pid=process.pid, sentinel_pid=sentinel.pid)
        try:
            deadline = time.monotonic()+15
            while sum(name.startswith('native-') for name in markers()) < workers:
                case.assertIsNone(process.poll(),'Coordinator exited before native helpers started')
                case.assertLess(time.monotonic(),deadline,'Native helpers did not start')
                time.sleep(.02)
            start = time.monotonic()
            proof.update(pid_roles=markers(), event='CTRL_BREAK_EVENT' if os.name == 'nt' else 'SIGINT')
            if os.name == 'nt':process.send_signal(signal.CTRL_BREAK_EVENT)
            elif whole_group:os.killpg(process.pid,signal.SIGINT)
            else:process.send_signal(signal.SIGINT)
            output,error=process.communicate(timeout=10)
            proof.update(exit_status=process.returncode, seconds=round(time.monotonic()-start, 3))
            case.assertEqual(process.returncode,130,output+error)
            case.assertLess(time.monotonic()-start,8)
            case.assertNotIn('Traceback',error)
            case.assertIsNone(sentinel.poll(),'Unrelated sentinel was killed')
            case.assertFalse(list(directory.glob('queued-*')))
            case.assertFalse((directory/'later-stage').exists())
            if mode=='browser':
                summary=json.loads((directory/'output/summary.json').read_text())
                case.assertTrue(summary['interrupted'])
                case.assertEqual(summary['completed'],['interface'])
                case.assertEqual(len(summary['unfinished']),workers+2)
                rows=json.loads((directory/'output/results.json').read_text())
                case.assertEqual([row['name'] for row in rows],['interface'])
                case.assertIn('COMPLETE OUTPUT',(directory/'output/interface/run.log').read_text())
                case.assertIn('NATIVE OUTPUT',(directory/'output/start-page/run.log').read_text())
            elif foreground == 'fallback':
                case.assertIn('INTERRUPTED FALLBACK',output)
            else:
                case.assertIn(f'interrupted: 1 completed (0 failed); {workers+2} unfinished',output)
                case.assertNotIn('of ',output)
            pids=set(markers().values())
            deadline=time.monotonic()+3
            while any(alive(pid) for pid in pids) and time.monotonic()<deadline:time.sleep(.02)
            case.assertFalse([pid for pid in pids if alive(pid)],'Owned check/worker/native child survived')
            proof.update(passed=True, owned_processes_gone=True, unrelated_sentinel_survived=True)
        except BaseException:
            proof.update(error=traceback.format_exc(), exit_status=process.poll(),
                         pid_roles=markers(), processes_before_cleanup=live_markers(),
                         sentinel_survived=sentinel.poll() is None)
            raise
        finally:
            try:
                # Even assertion failures clean only this fixture's explicit PIDs.
                for pid in set(markers().values()):
                    try:
                        if os.name=='nt':
                            subprocess.run(['taskkill','/PID',str(pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=3)
                        elif alive(pid):os.kill(pid,signal.SIGKILL)
                    except (OSError,ValueError,subprocess.TimeoutExpired):pass
                if process.poll() is None:
                    process.kill()
                try:
                    output,error=process.communicate(timeout=3)
                except subprocess.TimeoutExpired:
                    proof['cleanup_error'] = 'Output pipes stayed open after owned process cleanup'
            finally:
                if sentinel.poll() is None:
                    sentinel.terminate();sentinel.wait(timeout=3)
                if diagnostics:
                    try:
                        (directory/'stdout.log').write_text(output, encoding='utf-8')
                        (directory/'stderr.log').write_text(error, encoding='utf-8')
                        proof['processes_after_cleanup'] = live_markers()
                        (directory/'proof.json').write_text(json.dumps(proof, indent=2)+'\n', encoding='utf-8')
                    except OSError as retention_error:
                        print('Unable to retain cancellation diagnostics:', retention_error, file=sys.stderr)
