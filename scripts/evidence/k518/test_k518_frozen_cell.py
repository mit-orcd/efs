#!/usr/bin/env python3
"""K518 frozen member cell: setattr and record-lock calls beside a SIGSTOPped member. Per-call counts.

Three loopback daemons, both Raft groups led by node 3, one efs-fuse mount on node 1. Four threads each loop create,
256 KiB write, fsync, close on their own files; then, per iteration, truncate, fallocate, utimensat, setxattr, chmod, chown
(to the own user), F_SETLK and F_UNLCK (lockf on a free lock, then the unlock). After K106_BASE s (5) node 3 is stopped
(SIGSTOP); the load runs K106_HOLD s (20) more; node 3 is resumed (SIGCONT); the load ends after K106_TAIL s (5).

Counts, per call name: started while the member is frozen, failures (errno), longest duration, and how many calls waited
longer than 1 s and then succeeded (the pair reached the state: a wait past the private second). The client log's
"opid-admission: BUSY" lines are counted too: without them a zero says nothing.

Verdict: FAIL on any failure of create, write, fsync, close, chmod, chown, setxattr, utimensat, F_SETLK, F_UNLCK, or on a
call longer than HOLD + the node-waiter verdict. truncate and fallocate are reported apart and do not decide the verdict.
Usage: test_k518_frozen_cell.py (Linux host with FUSE; run by the cell driver, not by make test).
"""
import fcntl, json, os, re, signal, subprocess, sys, tempfile, threading, time
from collections import defaultdict
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]  # the repository root: scripts/evidence/k518/<this file>
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as k  # noqa: E402

for b in (k.EFSD, k.MGMT):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
if not k.fuse_ok():
    print('K518 frozen cell: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)

BASE, HOLD, TAIL = (float(os.environ.get(n, d)) for n, d in (('K106_BASE', 5), ('K106_HOLD', 20), ('K106_TAIL', 5)))
THREADS = int(os.environ.get('K106_THREADS', 4))
SIZE = int(os.environ.get('K106_SIZE', 256 * 1024))
STOP = int(os.environ.get('K106_STOP', 3))
MOUNT_NODE = 1 if STOP != 1 else 2
MODE = os.environ.get('K518_MODE', 'frozen')  # frozen | stalled (a longer hold) | killed (a SIGKILL'd waiting caller)
_nc = (ROOT / 'src/client/node_cache.c').read_text()
VERDICT = sum(int(re.search(r'#define\s+%s\s+(\d+)' % n, _nc).group(1)) for n in ('EFS_NODE_PROBE_MS', 'EFS_NODE_ADMISSION_MS')) / 1000
STRICT = ('create', 'write', 'fsync', 'close', 'chmod', 'chown', 'setxattr', 'utimensat', 'F_SETLK', 'F_UNLCK')
ALL_OPS = ('truncate', 'fallocate') + STRICT


CHILD = 'import os,sys,time\np=sys.argv[1]\nt=time.time()\ntry:\n    os.chmod(p,0o600)\n    print("ok",round(time.time()-t,3),flush=True)\nexcept OSError as e:\n    print("err",e.errno,round(time.time()-t,3),flush=True)\n'


CHILD_MANY = ('import os,sys,time\np,lg=sys.argv[1],sys.argv[2]\nf=open(lg,"a",buffering=1)\n'
              'while True:\n    f.write("begin %r\\n" % time.time())\n    try:\n        os.chmod(p,0o600); e=0\n'
              '    except OSError as x:\n        e=x.errno\n    f.write("end %r %d\\n" % (time.time(), e))\n')


def load(root, end, ops, lock):
    data = os.urandom(SIZE)

    def rec(t, op, t0, e, lock_):
        with lock_:
            ops.append((t, op, t0, round(time.time() - t0, 4), e))

    def call(t, op, fn, lock_):
        t0 = time.time()
        e = 0
        try:
            fn()
        except OSError as x:
            e = x.errno
        rec(t, op, t0, e, lock_)

    def run(t):
        d = root / f't{t}'
        d.mkdir()
        def per_file(n):
            p = d / f'f{n}'
            def falloc():
                fd2 = os.open(p, os.O_WRONLY)
                try:
                    os.posix_fallocate(fd2, 0, 2 * SIZE)
                finally:
                    os.close(fd2)
            def dirty_utime():
                fd3 = os.open(p, os.O_WRONLY)
                try:
                    os.write(fd3, data[:4096])
                finally:
                    os.close(fd3)
                os.utime(p)
            ts = [0]
            for op, fn in (('truncate', lambda: os.truncate(p, SIZE // 2)), ('fallocate', falloc),
                           ('utimensat', dirty_utime), ('setxattr', lambda: os.setxattr(p, 'user.k518', b'v')),
                           ('chmod', lambda: os.chmod(p, 0o644)), ('chown', lambda: os.chown(p, os.getuid(), os.getgid()))):
                call(t, op, fn, lock)
            ts[0] = time.time()
            e = 0
            fd4 = os.open(p, os.O_RDWR)
            try:
                try:
                    fcntl.lockf(fd4, fcntl.LOCK_EX | fcntl.LOCK_NB, 0, 0)
                except OSError as x:
                    e = x.errno
                rec(t, 'F_SETLK', ts[0], e, lock)
                if not e:
                    ts[0] = time.time()
                    e2 = 0
                    try:
                        fcntl.lockf(fd4, fcntl.LOCK_UN, 0, 0)
                    except OSError as x:
                        e2 = x.errno
                    rec(t, 'F_UNLCK', ts[0], e2, lock)
            finally:
                os.close(fd4)

        n = 0
        while time.time() < end:
            n += 1
            fd = -1
            for op, fn in (('create', lambda: os.open(d / f'f{n}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)),
                           ('write', lambda: os.write(fd, data)), ('fsync', lambda: os.fsync(fd)),
                           ('close', lambda: os.close(fd))):
                t0 = time.time()
                e = 0
                try:
                    r = fn()
                    if op == 'create':
                        fd = r
                except OSError as x:
                    e = x.errno
                rec(t, op, t0, e, lock)
                if e and op != 'close':
                    break
            else:
                per_file(n)
                continue
            if fd >= 0 and op != 'close':
                try:
                    os.close(fd)
                except OSError:
                    pass
    ts_ = [threading.Thread(target=run, args=(i,)) for i in range(THREADS)]
    [x.start() for x in ts_]
    [x.join() for x in ts_]


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k518-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = os.environ.get('K106_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    ok = False
    ops, lock = [], threading.Lock()
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota=os.environ.get('K106_QUOTA', '16G'))
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, STOP, groups=(0, 2), timeout=15)
        m = k.Mount(c, MOUNT_NODE, 'mnt')
        root = m.path / 'k518'
        root.mkdir()
        end = time.time() + BASE + HOLD + TAIL
        th = threading.Thread(target=load, args=(root, end, ops, lock))
        th.start()
        time.sleep(BASE)
        t_stop = time.time()
        c.procs[STOP].send_signal(signal.SIGSTOP)
        if os.environ.get('K518_KILL_MANY'):
            # N processes each loop chmod() on their own file; all SIGKILLed 3 s into the freeze.
            n = int(os.environ['K518_KILL_MANY'])
            (m.path / 'k518-many').mkdir()
            kids = []
            for i in range(n):
                tgt = m.path / 'k518-many' / f'f{i}'
                tgt.write_bytes(b'x')
                kids.append(subprocess.Popen([sys.executable, '-c', CHILD_MANY, str(tgt), str(work / f'kill{i}.log')]))
            time.sleep(3)
            t_kill = time.time()
            for kd in kids:
                kd.send_signal(signal.SIGKILL)
            exit_t = {}
            while len(exit_t) < n:
                for i, kd in enumerate(kids):
                    if i not in exit_t and kd.poll() is not None:
                        exit_t[i] = time.time()
                time.sleep(0.001)
            over1 = 0
            for i in range(n):
                lines = (work / f'kill{i}.log').read_text().split('\n')
                pairs, pend = [], None
                for ln in lines:
                    if ln.startswith('begin '):
                        pend = float(ln.split()[1])
                    elif ln.startswith('end ') and pend is not None:
                        pairs.append((pend, float(ln.split()[1])))
                        pend = None
                slow = sum(1 for b, e in pairs if e - b > 1)
                in_chmod = pend is not None
                waited = (t_kill - pend) if in_chmod else 0.0
                if waited > 1 or slow:
                    over1 += 1
                print(f'KILL p{i} in_chmod={in_chmod} wait_at_kill={waited:.3f} s exit={exit_t[i] - t_kill:.3f} s '
                      f'completed_over_1s={slow}', flush=True)
            print(f'KILL SUMMARY procs={n} waited_over_1s={over1}', flush=True)
        try:
            time.sleep(HOLD)
        finally:
            c.procs[STOP].send_signal(signal.SIGCONT)
        t_resume = time.time()
        th.join(timeout=120 * k.SLOW)
        assert not th.is_alive(), 'load did not finish'
        (work / 'ops.jsonl').write_text(''.join(json.dumps(o) + '\n' for o in ops))
        log = m.text()
        busy_lines = log.count('opid-admission: BUSY')
        frozen = [o for o in ops if t_stop <= o[2] < t_resume]
        per = defaultdict(lambda: [0, 0, 0.0, 0, 0])  # frozen starts, failures, longest, waited >1s and succeeded, all
        for o in ops:
            p = per[o[1]]
            p[4] += 1
            if t_stop <= o[2] < t_resume:
                p[0] += 1
            if o[4]:
                p[1] += 1
            p[2] = max(p[2], o[3])
            if o[3] > 1.0 and not o[4]:
                p[3] += 1
        print(f'K518 frozen cell [{MODE}]: {len(ops)} calls, {len(frozen)} started while node {STOP} was frozen, '
              f'{time.time() - t_stop:.1f} s from the stop', flush=True)
        for name in ALL_OPS:
            p = per.get(name, [0, 0, 0.0, 0, 0])
            tag = ' (reported apart)' if name in ('truncate', 'fallocate') else ''
            print(f'  {name:10s} frozen-starts {p[0]:5d}  failures {p[1]:4d}  longest {p[2]:7.3f} s  '
                  f'waited >1 s and succeeded {p[3]:4d}  total {p[4]:6d}{tag}', flush=True)
        print(f'  client log: opid-admission BUSY lines {busy_lines}', flush=True)
        bad = [o for o in ops if o[1] in STRICT and o[4]]
        slow = max(ops, key=lambda o: o[3])
        print(f'  longest call {slow[1]} {slow[3]} s (bound {HOLD + VERDICT} s)', flush=True)
        for o in bad[:10]:
            print(f'  strict failure thread={o[0]} op={o[1]} errno={o[4]} dur={o[3]}s')
        assert not bad, f'{len(bad)} strict calls failed'
        assert slow[3] <= HOLD + VERDICT, f'longest call {slow[1]} took {slow[3]} s'
        ok = True
    finally:
        for p in c.procs.values():
            if p.poll() is None:
                p.send_signal(signal.SIGCONT)
        c.stop_all()
        if ok and not os.environ.get('K106_KEEP'):
            subprocess.run(['rm', '-rf', str(work)])
        else:
            print(f'kept {work}', file=sys.stderr)


main()
