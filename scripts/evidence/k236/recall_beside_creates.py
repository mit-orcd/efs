#!/usr/bin/env python3
"""K236 give-back, lead's point 1: does another mount's recall wait behind the looks after close()?
recall_beside_creates.py ROOT [PROBES=20] [QUOTA_GIB=4] [FAULT_CLIENT=1]
Fresh members (TCP). Mounts m0..m3 on members 1, 2, 3, 1 are fault builds (they print the peak length of their worker
list at unmount); mount b is on member 2. A probe: m0 creates a file, writes 3 x 4 KiB and keeps it open, not stored;
b's stat() of it must return 12288 (m0 is asked to store and give its rights back); the same with b's open() + close().
A third probe, closed: m0 creates a file and closes it unwritten, b's stat() of it must return 0.
PROBES probes with no load, then PROBES while every m mount creates and closes unwritten files from 8 threads
(a kind of call stops after its first error or 60 s). FAULT_CLIENT=0 uses efs-fuse (a tree without the peak line).
TRACE_M0=1 in the environment: m0 traces, and for each probe over 1 s the mount's trace lines of that file are printed
(first six, last four; `delegation event ino=N known= listed=` is another mount's request arriving at m0).
Prints ms per call (median, highest), the load's files per second and files per mount, the leaders, and per
creating mount what its worker list held at most, how many entries workers took, how many unmount found left, and the
seconds unmount took (the mounts are unmounted right after the load stops)."""
import os, re, shutil, statistics, sys, tempfile, threading, time
from pathlib import Path
root = Path(sys.argv[1]); N = int(sys.argv[2]) if len(sys.argv) > 2 else 20; Q = sys.argv[3] if len(sys.argv) > 3 else '4'
FAULT = len(sys.argv) < 5 or sys.argv[4] != '0'
TRACE = os.environ.get('TRACE_M0')   # m0 traces; the trace lines of each slow probe's file are printed
sys.path.insert(0, str(root / 'tests')); os.chdir(root)
import k33_daemons as k
work = Path(tempfile.mkdtemp(prefix='efs-k236-beside-'))
env = {a: b for a, b in os.environ.items() if not a.startswith('EFS_FAULT_')}; env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)
NEW = os.O_WRONLY | os.O_CREAT | os.O_EXCL
try:
    for n in (1, 2, 3): c.start(n, join=None if n == 1 else 1, quota=f'{Q}G')
    c.wait_members([1, 2, 3], 3)
    normal = k.FUSE
    if FAULT: k.FUSE = root / 'tests/faults/fullwait-client'
    try:
        mounts = [k.Mount(c, 1 + i % 3, f'm{i}', env=dict(env, EFS_DCACHE_TRACE='1') if TRACE and not i else None) for i in range(4)]
    finally:
        k.FUSE = normal
    b = k.Mount(c, 2, 'b')
    os.mkdir(mounts[0].path / 'held')
    dirs = []
    for m, mt in enumerate(mounts):
        for t in range(8):
            d = mt.path / f'd-{m}-{t}'; os.mkdir(d); dirs.append(d)
    time.sleep(1)
    serial = [0]
    def probe(call):
        serial[0] += 1
        name = f'h{serial[0]}'
        fd = os.open(mounts[0].path / 'held' / name, NEW, 0o644)
        ino = os.fstat(fd).st_ino
        if call is closed:
            os.close(fd); fd = os.open('/dev/null', os.O_RDONLY)
        else:
            for i in range(3): os.pwrite(fd, b'd' * 4096, i * 4096)
        start, error = time.monotonic(), None
        try:
            call(b.path / 'held' / name)
        except OSError as e:
            error = e.errno
        took = (time.monotonic() - start) * 1000
        os.close(fd)
        if TRACE and took > 1000:
            lines = re.findall(rf'.*ino={ino} .*', mounts[0].text())
            print('slow', name, round(took), 'ms, trace lines', len(lines), lines[:6], lines[-4:], flush=True)
        return took, error
    def stat(p):
        assert os.stat(p).st_size == 12288, 'stat() did not see the unstored bytes'
    def closed(p):
        assert os.stat(p).st_size == 0
    def opened(p):
        os.close(os.open(p, os.O_RDONLY))
    def row(tag):
        out = {}
        for name, call in (('stat', stat), ('open', opened), ('closed', closed)):
            ms, errors, end = [], [], time.monotonic() + 60
            while len(ms) < N and not errors and time.monotonic() < end:
                took, error = probe(call)
                ms.append(took)
                if error: errors.append(error)
            out[name] = (len(ms), round(statistics.median(ms), 2), round(max(ms), 2), errors)
        print(tag, 'calls, ms median, ms highest, errno:', out, flush=True)
    row('no load')
    stop, made = threading.Event(), [0] * len(dirs)
    def load(i):
        n = 0
        while not stop.is_set():
            try:
                os.close(os.open(dirs[i] / f'f{n}', NEW, 0o644)); n += 1
            except OSError:
                break
        made[i] = n
    ts = [threading.Thread(target=load, args=(i,)) for i in range(len(dirs))]
    start = time.monotonic(); [t.start() for t in ts]
    time.sleep(0.5)
    row('beside 4 mounts x 8 threads creating')
    stop.set(); [t.join() for t in ts]
    print('load files_per_s', round(sum(made) / (time.monotonic() - start)), 'files per mount',
          [sum(made[m * 8:m * 8 + 8]) for m in range(4)], 'leaders',
          re.findall(r'leaders (group0=node[0-9]+ group2=node[0-9]+)', k.mgmt(c.env, 'raft-status', c.ep(1))[1]), flush=True)
    peaks = []
    for mt in mounts:
        start = time.monotonic(); mt.close()
        peaks += [re.findall(r'delegation worker list (peak=.*)', mt.text())[:1], round(time.monotonic() - start, 1)]
    print('worker list and unmount seconds per creating mount', peaks, flush=True)
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
