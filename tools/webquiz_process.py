# WebQuiz | Owned process lifecycle for maintainer checks
# Copyright (C) Andrew Mathas, University of Sydney.
# Distributed under the GNU General Public License, version 3 or later.
# https://www.gnu.org/licenses/ This file is part of the WebQuiz system.
# <andrew.mathas@gmail.com>
"""Public process primitives for cancellable maintainer checks (Python 3.12+).

Only explicitly started workers and their verified descendants are signalled.
Workers stay alive during cancellation so detached native descendants retain
their ancestry until cleanup; no executor implementation details are used.
"""
from contextlib import ExitStack, contextmanager
import locale
import math
import multiprocessing
from multiprocessing.connection import wait
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time
import traceback


def interrupt_signals():
    return [signal.SIGINT] + ([signal.SIGBREAK] if hasattr(signal, 'SIGBREAK') else [])


@contextmanager
def interrupt_handlers(handler=signal.default_int_handler):
    previous = {number: signal.signal(number, handler) for number in interrupt_signals()}
    try:
        yield
    finally:
        for number, old in previous.items():
            signal.signal(number, old)


def wait_for_process(process):
    """Leave the native wait regularly so Python can dispatch console signals.

    Windows' infinite WaitForSingleObject does not wake for a Python SIGBREAK
    handler. Finite public wait calls preserve normal completion while allowing
    the caller's cancellation handler to forward the signal promptly.
    """
    while True:
        try:
            return process.wait(timeout=.1)
        except subprocess.TimeoutExpired:
            pass


def _windows_processes():
    """Read public Toolhelp parent IDs and process creation identities."""
    import ctypes
    from ctypes import wintypes
    class Entry(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('usage', wintypes.DWORD),
            ('pid', wintypes.DWORD), ('heap', ctypes.c_size_t),
            ('module', wintypes.DWORD), ('threads', wintypes.DWORD),
            ('parent', wintypes.DWORD), ('priority', wintypes.LONG),
            ('flags', wintypes.DWORD), ('exe', wintypes.WCHAR * 260)]
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(Entry))
    kernel.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(Entry))
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = (wintypes.HANDLE, *([ctypes.POINTER(wintypes.FILETIME)] * 4))
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    if snapshot == ctypes.c_void_p(-1).value:
        return {}
    rows, entry = {}, Entry()
    entry.size = ctypes.sizeof(entry)
    try:
        found = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while found:
            handle = kernel.OpenProcess(0x1000, False, entry.pid)
            if handle:
                try:
                    times = [wintypes.FILETIME() for _ in range(4)]
                    if kernel.GetProcessTimes(handle, *(ctypes.byref(value) for value in times)):
                        stamp = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
                        rows[entry.pid] = (entry.parent, 0, str(stamp))
                finally:
                    kernel.CloseHandle(handle)
            found = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    return rows


def process_snapshot():
    if os.name == 'nt':
        return _windows_processes()
    try:
        result = subprocess.run(['ps', '-axo', 'pid=,ppid=,pgid=,stat=,lstart='],
                                capture_output=True, text=True, timeout=0.5)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    rows = {}
    for line in result.stdout.splitlines():
        fields = line.split(None, 4)
        if len(fields) == 5 and all(field.isdecimal() for field in fields[:3]) and not fields[3].startswith('Z'):
            rows[int(fields[0])] = (int(fields[1]), int(fields[2]), fields[4])
    return rows


def descendants(pids, rows=None):
    rows = process_snapshot() if rows is None else rows
    roots = set(pids)
    owned = set(roots)
    while additions := {pid for pid, (parent, _, _) in rows.items() if parent in owned} - owned:
        owned.update(additions)
    return {pid: (rows[pid][1], rows[pid][2]) for pid in owned - roots if pid in rows}


def _signal_verified(owned, number):
    current = process_snapshot()
    for pid, identity in owned.items():
        if pid in current and (current[pid][1], current[pid][2]) == identity:
            try:
                os.kill(pid, number)
            except OSError:
                pass


def _cancel_foreground(process, grace):
    # Snapshot before forwarding. uv may exit before its coordinator, and the
    # retained birth identities let cleanup find those now-reparented children.
    owned = descendants([process.pid])
    try:
        if os.name == 'nt':
            process.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            os.killpg(process.pid, signal.SIGINT)
    except OSError:
        pass
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        rows = process_snapshot()
        live = {pid: identity for pid, identity in owned.items()
                if pid in rows and (rows[pid][1], rows[pid][2]) == identity}
        roots = list(live) + ([process.pid] if process.poll() is None else [])
        owned.update(descendants(roots, rows))
        if process.poll() is not None and not live:
            return
        time.sleep(0.03)
    # Cooperative cleanup has a deadline. Escalate only verified descendants
    # and the Popen root that this caller created; never a global process name.
    _signal_verified(owned, signal.SIGTERM)
    time.sleep(0.1)
    _signal_verified(owned, getattr(signal, 'SIGKILL', signal.SIGTERM))
    if process.poll() is None:
        stop_processes([process.pid], include_roots=True)
        if process.poll() is None:
            process.kill()
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        pass


def run_foreground(command, *, grace=5, capture_output=False, text=False,
                   encoding=None, errors=None, check=False, **options):
    """Run one owned foreground group, forwarding cancellation before cleanup.

    Inherited streams remain inherited. PIPE/capture_output streams use files
    so a detached native process cannot hold communicate() open indefinitely.
    Cancellation raises KeyboardInterrupt with any captured stdout/stderr.
    """
    if not math.isfinite(grace) or grace < 0:
        raise ValueError('Cancellation grace must be finite and not negative')
    if capture_output:
        if options.get('stdout') is not None or options.get('stderr') is not None:
            raise ValueError('capture_output cannot be combined with stdout/stderr')
        options.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    with ExitStack() as stack:
        streams = {}
        for name in ('stdout', 'stderr'):
            if options.get(name) == subprocess.PIPE:
                streams[name] = stack.enter_context(tempfile.TemporaryFile())
                options[name] = streams[name]
        def output(name, cancelling=False):
            if name not in streams:
                return None
            streams[name].seek(0)
            value = streams[name].read()
            if text or encoding:
                decoded = value.decode(encoding or locale.getpreferredencoding(False),
                                       'replace' if cancelling else errors or 'strict')
                return decoded.replace('\r\n', '\n').replace('\r', '\n')
            return value
        if os.name == 'nt':
            options['creationflags'] = options.get('creationflags', 0) | subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            options['start_new_session'] = True
        requested = [False]
        def starting_interrupt(*_):
            requested[0] = True
        # Do not raise halfway through Popen construction, before its owned PID
        # has reached this caller. Forward such an event as soon as it returns.
        with interrupt_handlers(starting_interrupt):
            process = subprocess.Popen(command, **options)
            try:
                with interrupt_handlers():
                    if requested[0]:
                        raise KeyboardInterrupt
                    status = wait_for_process(process)
                if requested[0]:
                    raise KeyboardInterrupt
            except KeyboardInterrupt as error:
                with interrupt_handlers(signal.SIG_IGN):
                    _cancel_foreground(process, grace)
                    error.stdout, error.stderr = output('stdout', True), output('stderr', True)
                raise
        result = subprocess.CompletedProcess(command, status, output('stdout'), output('stderr'))
        if check and status:
            raise subprocess.CalledProcessError(status, command, output=result.stdout, stderr=result.stderr)
        return result


def stop_processes(pids, *, include_roots=False, excluded=()):
    """Stop owned native trees while their caller/worker is still alive."""
    pids = list(pids)
    if not pids:
        return
    if os.name == 'nt':
        # Callers pass explicit subprocess roots on Windows, not this process.
        if include_roots:
            taskkill = str(Path(os.environ.get('SystemRoot', 'C:/Windows')) / 'System32/taskkill.exe')
            command = [taskkill, '/F', '/T']
            for pid in pids:
                command += ['/PID', str(pid)]
            try:
                subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                pass
        return
    rows = process_snapshot()
    owned = descendants(pids, rows)
    if include_roots:
        owned.update({pid: (rows[pid][1], rows[pid][2]) for pid in pids if pid in rows})
    owned = {pid: value for pid, value in owned.items() if pid not in excluded}
    _signal_verified(owned, signal.SIGTERM)
    time.sleep(0.1)
    _signal_verified(owned, signal.SIGKILL)


@contextmanager
def owned_scope():
    """Clean new native descendants after a serial check is interrupted."""
    before = descendants([os.getpid()])
    try:
        yield
    except KeyboardInterrupt:
        with interrupt_handlers(signal.SIG_IGN):
            stop_processes([os.getpid()], excluded=before)
        raise


def _park():
    with interrupt_handlers(signal.SIG_IGN):
        while True:
            if os.name == 'posix':
                try:
                    while os.waitpid(-1, os.WNOHANG)[0]:
                        pass
                except ChildProcessError:
                    pass
            time.sleep(0.02)


def _worker(function, connection, cancelled):
    with interrupt_handlers(signal.SIG_IGN):
        if os.name == 'posix':
            os.setsid()
        connection.send(('ready',))
        try:
            while True:
                command = connection.recv()
                if cancelled.is_set() or command[0] == 'cancel':
                    _park()
                if command[0] == 'stop':
                    return
                _, index, item = command
                if cancelled.is_set():
                    _park()
                def progress(value):
                    connection.send(('progress', index, value))
                try:
                    with interrupt_handlers():
                        value = function(item, progress)
                except KeyboardInterrupt:
                    connection.send(('cancelled', index))
                    cancelled.set()
                    _park()
                except BaseException:
                    connection.send(('error', index, traceback.format_exc()))
                else:
                    connection.send(('result', index, value))
        except (EOFError, BrokenPipeError):
            return
        finally:
            connection.close()


def _cleanup(workers, cancelled):
    if os.name == 'nt':
        stop_processes([worker['process'].pid for worker in workers
                        if worker['process'].is_alive()], include_roots=True)
    else:
        owned = descendants([worker['process'].pid for worker in workers])
        for worker in workers:
            process = worker['process']
            try:
                worker['connection'].send(('cancel' if cancelled else 'stop',))
                if cancelled and worker['ready']:
                    os.killpg(process.pid, signal.SIGINT)
            except (OSError, EOFError):
                pass
        deadline = time.monotonic() + 0.35
        while time.monotonic() < deadline and any(w['process'].is_alive() for w in workers):
            time.sleep(0.02)
        owned.update(descendants([worker['process'].pid for worker in workers]))
        _signal_verified(owned, signal.SIGTERM)
        time.sleep(0.1)
        _signal_verified(owned, signal.SIGKILL)
        time.sleep(0.1)
    for worker in workers:
        if worker['process'].is_alive():
            if os.name == 'posix' and worker['ready']:
                try:os.killpg(worker['process'].pid, signal.SIGTERM)
                except ProcessLookupError:pass
            else:worker['process'].terminate()
    deadline = time.monotonic() + 0.3
    while time.monotonic() < deadline and any(w['process'].is_alive() for w in workers):
        time.sleep(0.02)
    for worker in workers:
        if worker['process'].is_alive():
            if os.name == 'posix' and worker['ready']:
                try:os.killpg(worker['process'].pid, signal.SIGKILL)
                except ProcessLookupError:pass
            else:worker['process'].kill()
    deadline = time.monotonic() + 0.5
    for worker in workers:
        worker['process'].join(max(0, deadline - time.monotonic()))


def run_tasks(function, items, workers, on_result, *, on_progress=None, on_error=None):
    """Dispatch one task per persistent spawned worker; never preload a queue.

    Callbacks execute in the coordinator. Progress sent before interruption is
    drained after owned-tree cleanup, preserving completed image aliases/logs.
    """
    items = list(items)
    if not items:
        return
    context = multiprocessing.get_context('spawn')
    cancelled = context.Event()
    requested = [False]
    processes = []
    next_index = completed = 0
    def handler(*_):
        requested[0] = True
    def stopping():
        if requested[0]:
            cancelled.set()
        return cancelled.is_set()
    def consume(worker, message):
        nonlocal completed
        kind = message[0]
        if kind == 'ready':
            worker['ready'] = True
        elif kind == 'progress':
            if on_progress is not None:
                on_progress(message[1], message[2])
        elif kind in ('result', 'error'):
            completed += 1
            worker['active'] = None
            if kind == 'result':
                on_result(message[1], message[2])
            elif on_error is not None:
                on_error(message[1], message[2])
            else:
                raise RuntimeError(message[2])
        elif kind == 'cancelled':
            cancelled.set()
    with interrupt_handlers(handler):
        try:
            for _ in range(min(workers, len(items))):
                if stopping():
                    break
                parent, child = context.Pipe()
                process = context.Process(target=_worker, args=(function, child, cancelled))
                process.start()
                child.close()
                processes.append(dict(process=process, connection=parent, ready=False, active=None, closed=False))
            while completed < len(items) and not stopping():
                connections = [w['connection'] for w in processes if not w['closed']]
                for connection in wait(connections, timeout=0.05):
                    worker = next(w for w in processes if w['connection'] is connection)
                    try:
                        consume(worker, connection.recv())
                    except (EOFError, OSError):
                        worker['closed'] = True
                        if worker['active'] is not None:
                            completed += 1
                            if on_error is not None:
                                on_error(worker['active'], 'Worker exited before reporting its check')
                        # A broken worker cannot service additional tasks.
                        raise RuntimeError('Check worker exited unexpectedly')
                for worker in processes:
                    if worker['ready'] and worker['active'] is None and next_index < len(items) and not stopping():
                        worker['active'] = next_index
                        worker['connection'].send(('run', next_index, items[next_index]))
                        next_index += 1
        except KeyboardInterrupt:
            requested[0] = True
            cancelled.set()
        finally:
            interrupted = stopping()
            # Ignore repeated console events while cleanup/result draining runs.
            with interrupt_handlers(signal.SIG_IGN):
                _cleanup(processes, interrupted)
                for worker in processes:
                    try:
                        while worker['connection'].poll():
                            consume(worker, worker['connection'].recv())
                    except (EOFError, OSError):
                        pass
                    finally:
                        worker['connection'].close()
            if interrupted or requested[0]:
                raise KeyboardInterrupt
