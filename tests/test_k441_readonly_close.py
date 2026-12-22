#!/usr/bin/env python3
"""K441 mounted cell: close() of a descriptor not open for writing must not wait for another descriptor's REPORT.

Three members, loopback, two mounts (A on member 1, B on member 3). Per round a fresh file: pwrite() of the whole chunk +
fsync(), pwrite() of 4 KiB + fsync(), then the rewrite: pwrite() of the whole chunk and fsync() in a thread. The fault-build
client (tests/faults/fullwait-client, EFS_FAULT_U1_HOLD phase `reply`) holds the rewrite's first REPORT after its answer. The
test releases the hold itself 2 s after it is held (the hook's own limit is 8 s). While the REPORT is held:
  helper   a helper process, started before any mount or open (it holds no descriptor of the file), opens the file
           O_RDONLY on mount A (the writer's mount) and on mount B, and closes it; each close() is timed.
  both     this process (it holds the writable descriptor) closes a second, read-only descriptor of the file, opened before
           the hold: that close() must return at once. It then closes the writable descriptor: that close() waits for the
           REPORT as before (the file's publication) and returns 0.
PASS: every read-only close() under 100 ms and returning 0; the writable close() returns 0 after the hold (at least 1 s);
fsync() returns 0 and the file read through mount B is what was written.
POSIX: a descriptor not open for writing has nothing to flush and no write-back error to receive (Linux NFS flush returns 0
for it: nfs_file_flush, FMODE_WRITE test); one stuck REPORT must not hang unrelated readers.
K441_ROUNDS (default 1) rounds per variant. K441_HOLD_S (default 2.0): seconds the REPORT is held. NOTRUN without FUSE.
"""
import atexit, errno, json, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
import k33_daemons
from k33_daemons import Cluster, Mount, fuse_ok, payload, place_leaders

if not fuse_ok():
    print('K441 read-only close during a held REPORT: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
CS, SMALL = 128 * 1024, 4096
ROUNDS = int(os.environ.get('K441_ROUNDS', '1'))
HOLD_S = float(os.environ.get('K441_HOLD_S', '2.0'))
LIMIT = 0.1
# Started before any mount is open: a process that holds a descriptor of the held file flushes it at every exec, which waits.
_RO = ('import json,os,sys,time\n'
       'for l in sys.stdin:\n'
       '    t0=time.monotonic(); fd=os.open(l.strip(),os.O_RDONLY); t1=time.monotonic(); ce=0\n'
       '    try: os.close(fd)\n'
       '    except OSError as e: ce=e.errno\n'
       '    print(json.dumps([t1-t0,time.monotonic()-t1,ce]),flush=True)\n')
ro_helper = subprocess.Popen([sys.executable, '-c', _RO], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, close_fds=True)
atexit.register(ro_helper.stdin.close)
work = Path(tempfile.mkdtemp(prefix='efs-k441-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
c = Cluster(work, 'k441', [1, 2, 3], env)
bad = []


def err(e):
    return '0' if not e else errno.errorcode[e]


def round_(a, b, variant, k):
    name = f'{variant}-{k}'
    fd = os.open(a.path / name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    fd_ro = -1
    try:
        for _ in range(3):  # the mount keeps writes back only once it asked to, at its third use (K236)
            os.pread(fd, 1, 0)
        assert os.pwrite(fd, payload(name + '-0', CS), 0) == CS
        os.fsync(fd)
        assert os.pwrite(fd, payload(name + '-1', SMALL), 0) == SMALL
        os.fsync(fd)  # a span of the chunk is published
        ino = os.fstat(fd).st_ino
        last = payload(name + '-2', CS)
        fifo = work / f'{name}.release'
        os.mkfifo(fifo)
        rel = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
        if variant == 'both':
            fd_ro = os.open(a.path / name, os.O_RDONLY)
        (work / 'hold').write_text(f'reply 0 {fifo} {ino}\n')
        assert os.pwrite(fd, last, 0) == CS
        res = {}

        def sync():
            try:
                os.fsync(fd)
                res['fsync'] = 0
            except OSError as e:
                res['fsync'] = e.errno
        t = threading.Thread(target=sync)
        t.start()
        ready = Path(f'{fifo}.ready')
        end = time.monotonic() + 5
        while not ready.exists():
            assert time.monotonic() < end, (name, 'the rewrite REPORT was not held', a.text()[-3000:])
            time.sleep(0.01)
        timer = threading.Timer(HOLD_S, os.write, (rel, b'R'))
        timer.start()
        t_held = time.monotonic()
        if os.environ.get('K441_STACKS'):  # diagnostics: where mount A's threads wait while the close() is held
            def stacks():
                for who, pid_ in (('helper', ro_helper.pid), ('this process', os.getpid())):
                    for f_ in ('wchan', 'syscall', 'stack'):
                        try:
                            print(f'K441 {name}: {who} /proc/{pid_}/{f_}: {open(f"/proc/{pid_}/{f_}").read().strip()[:300]}', flush=True)
                        except OSError as e:
                            print(f'K441 {name}: {who} /proc/{pid_}/{f_}: {e}', flush=True)
                p = subprocess.run(['gdb', '-batch', '-p', str(a.p.pid), '-ex', 'thread apply all bt 12'], capture_output=True, text=True, timeout=60)
                print(f'K441 {name}: mount A stacks at 1 s:\n{p.stdout}', flush=True)
            threading.Timer(1.0, stacks).start()
        closes = {}  # what is checked: (seconds, errno)
        if variant == 'helper':
            for where, mnt in (('same mount', a), ('other mount', b)):
                ro_helper.stdin.write(f'{mnt.path / name}\n')
                ro_helper.stdin.flush()
                o, cl, ce = json.loads(ro_helper.stdout.readline())
                print(f'K441 {name}: read-only open on the {where}: {o * 1000:.1f} ms, close {cl * 1000:.1f} ms, close() returned {err(ce)}', flush=True)
                closes[where] = (cl, ce)
        else:
            t1 = time.monotonic()
            try:
                os.close(fd_ro)
                ce = 0
            except OSError as e:
                ce = e.errno
            fd_ro = -1
            closes['read-only fd, same process'] = (time.monotonic() - t1, ce)
            print(f'K441 {name}: read-only close() {closes["read-only fd, same process"][0] * 1000:.1f} ms returned {err(ce)} while the REPORT is held', flush=True)
            t1 = time.monotonic()
            try:
                os.close(fd)
                wce = 0
            except OSError as e:
                wce = e.errno
            fd = -1
            res['wclose'] = (time.monotonic() - t1, wce)
            print(f'K441 {name}: writable close() {res["wclose"][0]:.2f} s returned {err(wce)} (hold {time.monotonic() - t_held:.2f} s after it was held)', flush=True)
        t.join()
        timer.join()
        got = (b.path / name).read_bytes()
        slow = {w: v for w, v in closes.items() if v[0] >= LIMIT or v[1]}
        ok = not slow and res['fsync'] == 0 and got == last
        if variant == 'both':  # the writer's close waited for the publication, as before, and reported nothing wrong
            ok = ok and res['wclose'][1] == 0 and res['wclose'][0] >= HOLD_S / 2
        print(f'K441 {name}: fsync {err(res["fsync"])}, read-back through B {"exact" if got == last else "DIFFERS (%d bytes)" % len(got)}'
              f'{"; read-only close() NOT under 100 ms or not 0: %s" % slow if slow else ""}', flush=True)
        if not ok:
            bad.append(name)
    finally:
        for f_ in (fd, fd_ro):
            if f_ >= 0:
                os.close(f_)


t0 = time.time()
try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    place_leaders(c, 2)
    normal = k33_daemons.FUSE
    k33_daemons.FUSE = k33_daemons.root / 'tests/faults/fullwait-client'
    try:
        a = Mount(c, 1, 'mnta', env=dict(env, EFS_FAULT_U1_HOLD=str(work / 'hold')))
    finally:
        k33_daemons.FUSE = normal
    b = Mount(c, 3, 'mntb')
    for variant in ('helper', 'both'):
        for k in range(ROUNDS):
            round_(a, b, variant, k)
    assert not bad, f'K441 read-only close: RED in {bad}'
    print(f'K441 read-only close during a held REPORT, {ROUNDS} rounds of two variants: PASS ({time.time() - t0:.1f} s)')
finally:
    c.stop_all()
    if sys.exc_info()[0] is not None:
        print('kept', work)
    else:
        import shutil
        shutil.rmtree(work, ignore_errors=True)
