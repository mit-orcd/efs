#!/usr/bin/env python3
"""K538 kernel-inference arms (fable's set-up). Two mounts: A creates and writes D/f and keeps it open; A's efs-fuse is
SIGKILLed while it holds f's rights. B is the probing mount.

  arm1  two processes on B stat D/f at the same moment. B runs with --strace (efs-fuse's own `strace -tt` of the
        daemon), so each FUSE request's arrival (read on /dev/fuse) and reply (writev on /dev/fuse) is timed and keyed
        by the caller's pid (fuse_in_header.pid) and unique id. Table: process, call issued, request arrived, reply,
        errno.
  arm2  one stat of D/f waits 30 s; meanwhile B creates a NEW name in D once a second for 60 s (open O_CREAT|O_EXCL,
        close; each from its own process), the same creates in another directory E of the same mount (control); one
        unlink of D/x and one rename of D/y during the wait. One outstanding call per kind; a skipped second is counted.

  EFS_STORE_ROOT=/data1/NN/<run>/store TMPDIR=/tmp/efs/mounts/<run> EFS_EVIDENCE_PORTS=21000-21999 \
      python3 kernel_arms.py arm1|arm2 <run>
"""
import errno
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as k  # noqa: E402

HOLDER = r'''
import os, sys, time
fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o644)
os.write(fd, b"x" * 65536)
print("written", flush=True)
time.sleep(100000)
'''

STAT = r'''
import os, sys, time
t = time.time()
try:
    os.stat(sys.argv[1]); rc = 0
except OSError as x:
    rc = x.errno
print(f"{os.getpid()} {t:.6f} {time.time():.6f} {rc}", flush=True)
'''

CREATE = r'''
import os, sys, time
t = time.time()
try:
    fd = os.open(sys.argv[1], os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o644); os.close(fd); rc = 0
except OSError as x:
    rc = x.errno
print(f"{os.getpid()} {t:.6f} {time.time():.6f} {rc}", flush=True)
'''

ONE = r'''
import os, sys, time
t = time.time()
try:
    if sys.argv[2] == "unlink":
        os.unlink(sys.argv[1])
    else:
        os.rename(sys.argv[1], sys.argv[3])
    rc = 0
except OSError as x:
    rc = x.errno
print(f"{os.getpid()} {t:.6f} {time.time():.6f} {rc}", flush=True)
'''

OPS = {1: 'LOOKUP', 3: 'GETATTR', 4: 'SETATTR', 10: 'UNLINK', 12: 'RENAME', 35: 'CREATE', 45: 'RENAME2'}


def name(e):
    return errno.errorcode.get(e, str(e)) if e else 'OK'


def tod(epoch):
    lt = time.localtime(epoch)
    return lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec + (epoch % 1)


def decode(buf):
    """strace's escaped buffer (first bytes only): \\xNN, octal \\NNN, \\n and friends, or a plain character."""
    out = bytearray()
    for tok in re.findall(r'\\x[0-9a-fA-F]{2}|\\[0-7]{1,3}|\\.|.', buf, re.S):
        if tok.startswith('\\x'):
            out.append(int(tok[2:], 16))
        elif len(tok) > 1 and tok[1] in '01234567':
            out.append(int(tok[1:], 8) & 0xff)
        elif tok.startswith('\\'):
            out.append({'n': 10, 't': 9, '"': 34, '\\': 92}.get(tok[1], ord(tok[1])))
        else:
            out.append(ord(tok))
    return bytes(out)


def parse_strace(path):
    """Requests by unique id: (time of day at arrival, opcode). Replies by unique id: (time of day, errno).

    strace attached after the mount, so the /dev/fuse fds are not in it: a read or write is a FUSE message when its
    header length (first 4 bytes) equals the syscall's return value. strace keeps 32 bytes of a buffer, so the caller
    pid is not in the file; requests are matched to the driver's processes by arrival time."""
    reqs, reps = {}, {}
    line_re = re.compile(r'(\d+)\s+(\d+):(\d+):(\d+\.\d+)\s+(.*)')
    for line in open(path, errors='replace').read().split('\n'):
        m = line_re.match(line)
        if not m:
            continue
        h, mi, sec, rest = m.group(2), m.group(3), m.group(4), m.group(5)
        ts = int(h) * 3600 + int(mi) * 60 + float(sec)
        ret = re.search(r'\) = (\d+)', rest)
        r = re.match(r'read\(\d+, "((?:[^"\\]|\\.)*)"', rest) or \
            re.match(r'<\.\.\. read resumed>\s*"((?:[^"\\]|\\.)*)"', rest)
        if r and ret:
            b = decode(r.group(1))
            if len(b) >= 32 and int.from_bytes(b[0:4], 'little') == int(ret.group(1)):
                reqs.setdefault(int.from_bytes(b[8:16], 'little'), (ts, int.from_bytes(b[4:8], 'little')))
            continue
        if rest.startswith('writev(') and ret:
            mm = re.search(r'iov_base="((?:[^"\\]|\\.)*)"', rest)
            if mm:
                b = decode(mm.group(1))
                if len(b) >= 16 and int.from_bytes(b[0:4], 'little') == int(ret.group(1)):
                    reps.setdefault(int.from_bytes(b[8:16], 'little'), (ts, int.from_bytes(b[4:8], 'little', signed=True)))
    return reqs, reps


def start_members(c):
    pass


def setup(run):
    store = Path(os.environ['EFS_STORE_ROOT'])
    mounts_root = Path(os.environ['TMPDIR'])
    if not os.access(store.parent, os.W_OK):
        sys.exit(f'{store.parent} is not writable: stop and report the path')
    store.mkdir(parents=True, exist_ok=True)
    mounts_root.mkdir(parents=True, exist_ok=True)
    work = Path('/tmp/efs/runs') / run
    work.mkdir(parents=True, exist_ok=True)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    return c


def main(arm, run):
    sink = lambda s: print(s, flush=True)  # noqa: E731
    c = setup(run)
    a = b = None
    procs = []
    try:
        a = k.Mount(c, 1, 'a')
        strace_path = c.dir / 'b-strace.txt'
        envb = dict(c.env)
        envb['EFS_STRACE_PATH'] = str(strace_path)
        b = k.Mount(c, 2, 'b', env=envb, extra_args=('--strace',))
        cm = k.Mount(c, 3, 'c')  # third live mount: creates in d while B's stat is parked
        d_a = a.path / 'd'
        d_a.mkdir()
        (d_a / 'x').write_bytes(b'1')
        (d_a / 'y').write_bytes(b'2')
        (a.path / 'e').mkdir()
        f_a = d_a / 'f'
        holder = subprocess.Popen([sys.executable, '-c', HOLDER, str(f_a)], stdout=subprocess.PIPE, text=True)
        procs.append(holder)
        assert holder.stdout.readline().strip() == 'written'
        sink('A (mount 1) wrote d/f and keeps it open: it holds f\'s rights')
        a.closing = True
        a.p.send_signal(signal.SIGKILL)
        a.p.wait()
        sink(f'A efs-fuse SIGKILLed (pid {a.p.pid}): f\'s holder is dead, never fenced')
        time.sleep(1.0)
        d_b = b.path / 'd'
        f_b = d_b / 'f'
        if arm == 'arm1':
            t0 = time.time()
            ps = [subprocess.Popen([sys.executable, '-c', STAT, str(f_b)], stdout=subprocess.PIPE, text=True)
                  for _ in range(2)]
            outs = [p.communicate(timeout=120)[0].split() for p in ps]
            sink('arm1 processes (pid, issued, returned, errno):')
            rows = []
            for o in outs:
                pid, t_issue, t_done, rc = int(o[0]), float(o[1]), float(o[2]), int(o[3])
                rows.append((pid, t_issue, t_done, rc))
                sink(f'  pid {pid}: issued {t_issue - t0:.3f}s returned {t_done - t0:.3f}s {name(rc)}')
            time.sleep(1.0)
            reqs, reps = parse_strace(strace_path)
            sink('arm1 FUSE requests from those pids (arrival at the daemon, reply, errno), seconds from the first issue:')
            for pid, t_issue, t_done, rc in rows:
                for u, (ts, op, caller) in sorted(reqs.items(), key=lambda kv: kv[1][0]):
                    if caller != pid:
                        continue
                    rep = reps.get(u)
                    arrive = ts - tod(t0) if rep or ts else None
                    done = (rep[0] - tod(t0)) if rep else None
                    sink(f'  pid {pid} {OPS.get(op, op)} unique={u} arrived {arrive:.3f}s replied '
                         f'{done if done is None else round(done, 3)}s errno {name(-rep[1]) if rep and rep[1] else "OK"}')
            sink(f'  (all requests on /dev/fuse in the window: {len(reqs)}; strace file {strace_path})')
        else:
            # arm2: one stat of d/f waits 30 s; meanwhile creates of new names in d (the dead file's directory) and in
            # e (control, same mount), one a second each, one outstanding per directory; one unlink of d/x and one
            # rename of d/y during the wait.
            t0 = time.time()
            procs2 = []
            wait_p = subprocess.Popen([sys.executable, '-c', STAT, str(f_b)], stdout=subprocess.PIPE, text=True)
            sink(f'arm2: stat of d/f issued at t=0.00s (waits 30 s)')
            e_b = b.path / 'e'
            d_c = cm.path / 'd'
            outstanding = {'d': None, 'e': None, 'c': None}
            skipped = {'d': 0, 'e': 0, 'c': 0}
            results = []
            ops_at = {5: ('unlink', str(d_b / 'x'), None), 10: ('rename', str(d_b / 'y'), str(d_b / 'y2'))}

            def finish(tag):
                iss, p = outstanding[tag]
                pid, ts_, td_, rc_ = p.communicate(timeout=120)[0].split()
                results.append({'dir': tag, 'issued': iss, 'pid': int(pid), 'start': float(ts_) - t0,
                                'done': float(td_) - t0, 'rc': int(rc_)})

            for sec in range(1, 61):
                while time.time() < t0 + sec:
                    time.sleep(0.01)
                dirs = [('d', d_b), ('e', e_b)] + ([('c', d_c)] if sec <= 40 else [])
                for tag, dirp in dirs:
                    if outstanding[tag] is not None:
                        if outstanding[tag][1].poll() is None:
                            skipped[tag] += 1
                            continue
                        finish(tag)
                    p = subprocess.Popen([sys.executable, '-c', CREATE, str(dirp / f'{tag}new{sec}')],
                                         stdout=subprocess.PIPE, text=True)
                    outstanding[tag] = (sec, p)
                if sec in ops_at:
                    kind, p1, p2 = ops_at[sec]
                    args = [sys.executable, '-c', ONE, p1, kind] + ([p2] if p2 else [])
                    procs2.append((kind, subprocess.Popen(args, stdout=subprocess.PIPE, text=True), sec))
            for tag in ('d', 'e', 'c'):
                if outstanding[tag] is not None:
                    finish(tag)
            o = wait_p.communicate(timeout=120)[0].split()
            sink(f'arm2 stat of d/f: returned {float(o[2]) - t0:.3f}s, {name(int(o[3]))}')
            sink('arm2 creates (dir, issued s, start s, returned s, took s, errno):')
            for r in results:
                sink(f"  {r['dir']}  {r['issued']:3d}  {r['start']:8.3f}  {r['done']:8.3f}  "
                     f"{r['done'] - r['start']:8.3f}  {name(r['rc'])}")
            sink(f'arm2 skipped seconds (a create still outstanding in that directory): d={skipped["d"]} e={skipped["e"]}')
            for kind, p, sec in procs2:
                o = p.communicate(timeout=120)[0].split()
                sink(f"arm2 {kind} issued {sec}.000s returned {float(o[2]) - t0:.3f}s {name(int(o[3]))}")
        sink('arms done')
    finally:
        for p in procs:
            try:
                p.kill(); p.wait()
            except Exception:
                pass
        for m in (cm, b, a):
            if m is not None:
                try:
                    m.close()
                except Exception as x:
                    sink(f'close of {m.path} raised {x!r}')
        c.stop_all()
    sink('done')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else 'kernel-arm')
