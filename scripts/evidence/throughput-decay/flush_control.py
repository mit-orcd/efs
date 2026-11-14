#!/usr/bin/env python3
"""File-only discriminating control, NOT an EFS workload or device benchmark.
Six private WAL-like files: 1KiB pwrite then fdatasync; reserve EOF by 1MiB.
Max 64MiB/file (384MiB total); capped runs are censored. Retains all files.
No raw-device access, tuning, removal, EFS process or weakened durability.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import sys
import threading
import time

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--owned-root', type=Path, required=True)
p.add_argument('--quiet-window', required=True)
a = p.parse_args()
if socket.gethostname() != 'nuc':
    p.error('authorized only on nuc')
gate = Path('/tmp/efs-nuc-throughput-decay-gate.lock')
gate.mkdir()
owner = gate/'throughput-decay-owner.json'
stop = threading.Event()
fds = []
threads = []
mu = threading.Lock()
rows = [dict(ok=0, errors=0, sync_s=0., reserve_s=0., max_s=0., capped=False) for _ in range(6)]
CAP = 64*1024*1024
CHUNK = 1024*1024
PAYLOAD = bytes(1024)


def emit(**row):
    print(json.dumps(row, sort_keys=True), flush=True)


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


try:
    owner.write_text(json.dumps(dict(task='throughput-decay-file-only-control', pid=os.getpid(),
        ownedroot=str(a.owned_root), quiet_window=a.quiet_window)))
    a.owned_root.mkdir(parents=True, exist_ok=False)
    fds = [os.open(a.owned_root/f'wal-{w}', os.O_CREAT|os.O_EXCL|os.O_RDWR|os.O_CLOEXEC, 0o600) for w in range(6)]
    begin = time.monotonic()
    end = begin+150
    emit(event='identity', command=sys.argv, driver_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
         monotonic=begin, unix=time.time(), threads=6, bytes_per_record=1024,
         reserve_bytes=CHUNK, cap_bytes_per_file=CAP, seconds=150)
    threads = [threading.Thread(target=worker,args=(w,),daemon=True) for w in range(6)]
    for t in threads:
        t.start()
    last = begin
    prev = 0
    while time.monotonic() < end and not stop.is_set():
        stop.wait(min(10, max(0, end-time.monotonic())))
        now = time.monotonic()
        with mu:
            current = [dict(r) for r in rows]
        count = sum(r['ok'] for r in current)
        emit(event='window', start_s=last-begin, end_s=now-begin, elapsed_s=now-last,
             ops_s=(count-prev)/(now-last), writers=current)
        last, prev = now, count
    stop.set()
    for t in threads:
        t.join(timeout=max(0, begin+180-time.monotonic()))
    if any(t.is_alive() for t in threads):
        raise TimeoutError('file worker did not drain by 180s')
    emit(event='complete', writers=rows, result='FAIL' if any(r['errors'] for r in rows)
         else 'CENSORED-CAP' if any(r['capped'] for r in rows) else 'PASS-control-only')
finally:
    stop.set()
    if not any(t.is_alive() for t in threads):
        for fd in fds:
            os.close(fd)
        owner.unlink(missing_ok=True)
        gate.rmdir()
    # On an unresponsive worker, retain owner marker; outer process-group bound applies.
