#!/usr/bin/env python3
"""File-only discriminating control, NOT an EFS workload or device benchmark.
Six private WAL-like files: 1KiB pwrite then fdatasync; reserve EOF by 1MiB.
Max 64MiB/file (384MiB total); capped runs are censored. Retains all files.
Optional fragment mix keeps 32 live plus one in-flight 69,632-byte file per each of 3 workers.
No raw-device access, tuning, removal outside this root, EFS process or weakened durability.
"""
import argparse
import ctypes
import mmap
import hashlib
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--owned-root', type=Path, required=True)
p.add_argument('--quiet-window', required=True)
p.add_argument('--stage-a-ready',type=Path)
p.add_argument('--stage-a-go',type=Path)
p.add_argument('--stage-a-stop',type=Path)
p.add_argument('--stage-a-nonce')
p.add_argument('--fragment-mix', action='store_true', help='add 3 paced O_DIRECT create/delete workers and 3 syncfs workers')
a = p.parse_args()
if any((a.stage_a_ready,a.stage_a_go,a.stage_a_stop,a.stage_a_nonce)) and not all((a.stage_a_ready,a.stage_a_go,a.stage_a_stop,a.stage_a_nonce)):
    p.error('all four Stage A gate arguments are required together')
if socket.gethostname() != 'nuc':
    p.error('authorized only on nuc')
gate = Path('/tmp/efs-nuc-throughput-decay-gate.lock')
gate.mkdir()
owner = gate/'throughput-decay-owner.json'
stop = threading.Event()
fds = []
threads = []
task_gate = None
mu = threading.Lock()
rows = [dict(ok=0, errors=0, sync_s=0., reserve_s=0., max_s=0., capped=False) for _ in range(6)]
CAP = 64*1024*1024
CHUNK = 1024*1024
PAYLOAD = bytes(1024)
fragment_rows = [dict(files=0, bytes=0, errors=0) for _ in range(3)]
barrier_rows = [dict(barriers=0, seconds=0., errors=0) for _ in range(3)]
thread_errors = []


def emit(**row):
    print(json.dumps(row, sort_keys=True), flush=True)


def thread_failure(args):
    with mu:
        thread_errors.append(str(args.exc_value))
    stop.set()
    emit(event='thread-error', error=str(args.exc_value))


threading.excepthook = thread_failure


def worker(w):
    fd = fds[w]
    offset = allocated = 0
    while time.monotonic() < end and not stop.is_set():
        if offset + len(PAYLOAD) > CAP:
            with mu:
                rows[w]['capped'] = True
            break
        t = time.monotonic()
        try:
            reserved = 0.
            if offset + len(PAYLOAD) > allocated:
                allocated += CHUNK
                r0 = time.monotonic()
                os.posix_fallocate(fd, allocated-CHUNK, CHUNK)
                reserved = time.monotonic()-r0
            n = os.pwrite(fd, PAYLOAD, offset)
            if n != len(PAYLOAD):
                raise OSError('short write')
            s0 = time.monotonic()
            os.fdatasync(fd)
            done = time.monotonic()
            offset += n
            with mu:
                r = rows[w]
                r['ok'] += 1
                r['sync_s'] += done-s0
                r['reserve_s'] += reserved
                r['max_s'] = max(r['max_s'], done-t)
        except OSError as e:
            with mu:
                rows[w]['errors'] += 1
            emit(event='error', worker=w, error=str(e))
            stop.set()


def fragment_worker(w):
    directory = a.owned_root/f'fragments-{w}'
    # mmap base and 17*4096 length meet Linux O_DIRECT alignment; EFS files are 69,632 B.
    buffer = mmap.mmap(-1, 17*4096)
    sequence = 0
    tick = begin
    try:
        while time.monotonic()<end and not stop.is_set():
            stop.wait(max(0,tick-time.monotonic()))
            if stop.is_set() or time.monotonic()>=end:
                break
            path = directory/f'frag-{sequence}'
            fd = os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_CLOEXEC|os.O_DIRECT,0o600)
            try:
                if os.write(fd,buffer)!=len(buffer):
                    raise OSError('short direct write')
            finally:
                os.close(fd)
            if sequence>=32:
                (directory/f'frag-{sequence-32}').unlink()
            with mu:
                fragment_rows[w]['files']+=1
                fragment_rows[w]['bytes']+=len(buffer)
            sequence+=1
            tick=max(tick+.005,time.monotonic()) # at most 200 files/s/worker; no catch-up burst
    except OSError as e:
        with mu:
            fragment_rows[w]['errors']+=1
        emit(event='fragment-error',worker=w,error=str(e));stop.set()
    finally:
        buffer.close()


def barrier_worker(w):
    fd=os.open(a.owned_root/f'fragments-{w}',os.O_RDONLY|os.O_DIRECTORY|os.O_CLOEXEC)
    libc=ctypes.CDLL(None,use_errno=True)
    libc.syncfs.argtypes=[ctypes.c_int];libc.syncfs.restype=ctypes.c_int
    tick=begin
    try:
        while time.monotonic()<end and not stop.is_set():
            stop.wait(max(0,tick-time.monotonic()))
            if stop.is_set() or time.monotonic()>=end:
                break
            t=time.monotonic()
            if libc.syncfs(fd):
                raise OSError(ctypes.get_errno(),'syncfs failed')
            with mu:
                barrier_rows[w]['barriers']+=1
                barrier_rows[w]['seconds']+=time.monotonic()-t
            tick=max(tick+.05,time.monotonic()) # at most 20 barriers/s/worker
    except OSError as e:
        with mu:
            barrier_rows[w]['errors']+=1
        emit(event='barrier-error',worker=w,error=str(e));stop.set()
    finally:
        os.close(fd)


try:
    owner.write_text(json.dumps(dict(task='throughput-decay-file-only-control', pid=os.getpid(),
        ownedroot=str(a.owned_root), quiet_window=a.quiet_window)))
    a.owned_root.mkdir(parents=True, exist_ok=False)
    fds = [os.open(a.owned_root/f'wal-{w}', os.O_CREAT|os.O_EXCL|os.O_RDWR|os.O_CLOEXEC, 0o600) for w in range(6)]
    if a.fragment_mix:
        for w in range(3):
            (a.owned_root/f'fragments-{w}').mkdir()
    if a.stage_a_ready:
        from stage_a_gate import TaskGate
        specs=[(worker,w,f'wal-{w}') for w in range(6)]
        if a.fragment_mix:
            specs += [(fragment_worker,w,f'fragment-{w}') for w in range(3)]
            specs += [(barrier_worker,w,f'barrier-{w}') for w in range(3)]
        task_gate=TaskGate(specs,a.stage_a_ready,a.stage_a_go,a.stage_a_nonce,Path(__file__))
        threads=task_gate.threads
        try:task_gate.arm()
        except BaseException:
            task_gate.abort();raise
    begin = time.monotonic()
    end = begin+150
    emit(event='identity', command=sys.argv, driver_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
         monotonic=begin, unix=time.time(), threads=6, bytes_per_record=1024,
         reserve_bytes=CHUNK, cap_bytes_per_file=CAP, seconds=150, fragment_mix=a.fragment_mix,
         fragment_bytes=69632, max_fragment_files_s=600, max_barriers_s=60)
    if task_gate:
        task_gate.release()
    else:
        threads = [threading.Thread(target=worker,args=(w,),daemon=True) for w in range(6)]
        if a.fragment_mix:
            threads += [threading.Thread(target=fragment_worker,args=(w,),daemon=True) for w in range(3)]
            threads += [threading.Thread(target=barrier_worker,args=(w,),daemon=True) for w in range(3)]
        for t in threads:t.start()
    last = begin
    prev = 0
    while time.monotonic() < end and not stop.is_set():
        stop.wait(min(10, max(0, end-time.monotonic())))
        now = time.monotonic()
        if a.stage_a_stop and a.stage_a_stop.exists():
            emit(event='collector-abort');stop.set()
        with mu:
            current = [dict(r) for r in rows]
        count = sum(r['ok'] for r in current)
        emit(event='window', start_s=last-begin, end_s=now-begin, elapsed_s=now-last,
             ops_s=(count-prev)/(now-last), writers=current,
             fragment_workers=fragment_rows, barrier_workers=barrier_rows)
        last, prev = now, count
    stop.set()
    for t in threads:
        t.join(timeout=max(0, begin+180-time.monotonic()))
    if any(t.is_alive() for t in threads):
        raise TimeoutError('file worker did not drain by 180s')
    emit(event='complete', writers=rows, fragment_workers=fragment_rows, barrier_workers=barrier_rows,
         result='FAIL' if thread_errors or any(r['errors'] for r in rows+fragment_rows+barrier_rows)
         else 'CENSORED-CAP' if any(r['capped'] for r in rows) else 'PASS-control-only')
finally:
    stop.set()
    if task_gate:task_gate.abort()
    if not any(t.is_alive() for t in threads):
        for fd in fds:
            os.close(fd)
        owner.unlink(missing_ok=True)
        gate.rmdir()
    # On an unresponsive worker, retain owner marker; outer process-group bound applies.
