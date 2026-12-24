#!/usr/bin/env python3
"""Fable's cell: what a second mount's chmod, chown, utimensat and truncate return for a file the first mount holds.

Mount A opens the file and writes it for the whole round, in its own process, so it holds the exclusive delegation.
Mount B runs chmod, chown, utimensat and truncate on the same path in a loop for the round. Per call: the return, the
errno, whether the attribute changed, and whether an immediate retry succeeded. Ten rounds with A writing; then ten
rounds with A idle and the file still open. A's log lines about recalls and delegations are counted per round.

Lock arm: one process holds an exclusive lock on the file on mount A; 0, 1 and then 10 processes wait for it on mount B
(fcntl F_SETLKW), each window 10 s. Per window: the three members' CPU, and the raft-status and io-stats text before and
after (the read-index rounds and follower messages are counted from those counters by the reader).

Run on a mount host from a built tree (its tests/k33_daemons.py drives the members and mounts):
  EFS_STORE_ROOT=/data1/NN/<run>/store TMPDIR=/tmp/efs/mounts/<run> EFS_EVIDENCE_PORTS=21000-21999 \
      python3 scripts/evidence/setattr-stale/cell.py <run>
"""
import errno
import os
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as k  # noqa: E402

ROUNDS = 10
ROUND_SECONDS = 2.0
CPU_SECONDS = 10
TICKS = os.sysconf('SC_CLK_TCK')

HOLDER = r'''
import os, sys, time
fd = os.open(sys.argv[1], os.O_RDWR)
ctl = sys.argv[2]
buf = b"y" * 4096
print("ready", flush=True)
i = 0
while True:
    try:
        mode = open(ctl).read().strip()
    except OSError:
        mode = "idle"
    if mode == "write":
        os.pwrite(fd, buf, (i % 16) * 4096)
        i += 1
    else:
        time.sleep(0.02)
'''

LOCKER = r'''
import fcntl, os, sys, time
fd = os.open(sys.argv[1], os.O_RDWR)
fcntl.lockf(fd, fcntl.LOCK_EX)
print("ready", flush=True)
time.sleep(float(sys.argv[2]))
'''

WAITER = r'''
import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_RDWR)
print("ready", flush=True)
fcntl.lockf(fd, fcntl.LOCK_EX)
print("granted", flush=True)
'''


def start_members(work):
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    return c


def name(e):
    return errno.errorcode.get(e, str(e)) if e else 'OK'


def call_once(fn):
    try:
        fn()
        return 0
    except OSError as x:
        return x.errno


def b_calls(path_b, k_idx):
    """The four calls, each with the target it aims for (for the 'attribute changed' check)."""
    mode = 0o600 if k_idx % 2 else 0o640
    size = 4096 * (1 + k_idx % 4)
    mt = 1600000000 + k_idx
    return [
        ('chmod', lambda: os.chmod(path_b, mode), lambda st: (st.st_mode & 0o7777) == mode),
        ('chown', lambda: os.chown(path_b, -1, os.getgid()), lambda st: True),
        ('utimensat', lambda: os.utime(path_b, (mt, mt)), lambda st: int(st.st_mtime) == mt),
        ('truncate', lambda: os.truncate(path_b, size), lambda st: st.st_size == size),
    ]


def a_log_hits(a):
    text = a.logp.read_text(errors='replace') if a.logp.exists() else ''
    return [ln for ln in text.splitlines() if 'recall' in ln.lower() or 'deleg' in ln.lower() or 'exclusive' in ln.lower()]


def write_phase(c, path_b, a, ctl, label, mode_value, ino):
    ctl.write_text(mode_value)
    hits_before = len(a_log_hits(a))
    stats = {op: Counter() for op in ('chmod', 'chown', 'utimensat', 'truncate')}
    for r in range(ROUNDS):
        ctl.write_text(mode_value)
        end = time.time() + ROUND_SECONDS
        k_idx = 0
        while time.time() < end:
            for op, fn, effect in b_calls(path_b, k_idx):
                t0 = time.time()
                e = call_once(fn)
                st = os.stat(path_b)
                ok_effect = effect(st)
                retry = None
                if e:
                    retry = call_once(fn)
                dt = time.time() - t0
                s = stats[op]
                s['calls'] += 1
                s[f'errno {name(e)}'] += 1
                s['effect ok' if ok_effect else 'effect not seen'] += 1
                if e:
                    s[f'retry {name(retry)}'] += 1
                s['max s'] = max(s['max s'], round(dt, 2))
            k_idx += 1
        for i in (1, 2, 3):
            print(f'{label} round {r:2d} rights holder via member {i}: {member_ino(c, i, ino)}', flush=True)
        hits = a_log_hits(a)
        new = hits[hits_before:]
        hits_before = len(hits)
        print(f'{label} round {r:2d}: A log lines new={len(new)}' + (f' first: {new[0][:150]}' if new else ''), flush=True)
    for op in stats:
        print(f'{label} summary {op}: ' + ', '.join(f'{k2}={v}' for k2, v in sorted(stats[op].items())), flush=True)


def member_ino(c, i, ino):
    r = subprocess.run([str(k.MGMT), 'raft-rights-holder', c.ep(i), str(ino)], capture_output=True, text=True)
    return ' '.join((r.stdout + r.stderr).split())[:200]


def member_text(c, i, cmd):
    r = subprocess.run([str(k.MGMT), cmd, c.ep(i)], capture_output=True, text=True)
    return ' '.join((r.stdout + r.stderr).split())


def cpu_ticks(c, i):
    pid = c.procs[i].pid
    f = open(f'/proc/{pid}/stat').read().rsplit(')', 1)[1].split()
    return int(f[11]) + int(f[12])


def lock_window(c, label, procs_fn):
    procs = procs_fn()
    time.sleep(1.0)
    before = {i: cpu_ticks(c, i) for i in (1, 2, 3)}
    st_before = {i: member_text(c, i, 'io-stats') for i in (1, 2, 3)}
    rs_before = {i: member_text(c, i, 'raft-status') for i in (1, 2, 3)}
    time.sleep(CPU_SECONDS)
    after = {i: cpu_ticks(c, i) for i in (1, 2, 3)}
    st_after = {i: member_text(c, i, 'io-stats') for i in (1, 2, 3)}
    rs_after = {i: member_text(c, i, 'raft-status') for i in (1, 2, 3)}
    per = ', '.join(f'member {i} {(after[i] - before[i]) / TICKS:.2f} s' for i in (1, 2, 3))
    print(f'LOCK {label}: CPU in {CPU_SECONDS} s: {per}; total {sum(after[i] - before[i] for i in (1, 2, 3)) / TICKS:.2f} s', flush=True)
    for i in (1, 2, 3):
        print(f'LOCK {label} member {i} io-stats before: {st_before[i][:600]}', flush=True)
        print(f'LOCK {label} member {i} io-stats after:  {st_after[i][:600]}', flush=True)
        print(f'LOCK {label} member {i} raft-status before: {rs_before[i][:1500]}', flush=True)
        print(f'LOCK {label} member {i} raft-status after:  {rs_after[i][:1500]}', flush=True)
    for p in procs:
        p.kill()
        p.wait()


def main(run):
    store = Path(os.environ['EFS_STORE_ROOT'])
    mounts_root = Path(os.environ['TMPDIR'])
    if not os.access(store.parent, os.W_OK):
        sys.exit(f'{store.parent} is not writable: stop and report the path')
    store.mkdir(parents=True, exist_ok=True)
    mounts_root.mkdir(parents=True, exist_ok=True)
    work = Path('/tmp/efs/runs') / run
    work.mkdir(parents=True, exist_ok=True)
    c = start_members(work)
    a = b = None
    holders = []
    try:
        a = k.Mount(c, 1, 'a')
        b = k.Mount(c, 2, 'b')
        path_a, path_b = a.path / 'f', b.path / 'f'
        path_a.write_bytes(b'x' * 65536)
        ctl = mounts_root / f'{run}.mode'
        holder = subprocess.Popen([sys.executable, '-c', HOLDER, str(path_a), str(ctl)], stdout=subprocess.PIPE, text=True)
        holders.append(holder)
        assert holder.stdout.readline().strip() == 'ready'
        ino = path_a.stat().st_ino
        write_phase(c, path_b, a, ctl, 'A-writing', 'write', ino)
        write_phase(c, path_b, a, ctl, 'A-idle', 'idle', ino)
        holder.kill()
        holder.wait()
        holders.remove(holder)

        locker = subprocess.Popen([sys.executable, '-c', LOCKER, str(path_a), '600'], stdout=subprocess.PIPE, text=True)
        holders.append(locker)
        assert locker.stdout.readline().strip() == 'ready'
        lock_window(c, '0 waiters', lambda: [])

        def one():
            p = subprocess.Popen([sys.executable, '-c', WAITER, str(path_b)], stdout=subprocess.PIPE, text=True)
            p.stdout.readline()
            return [p]
        lock_window(c, '1 waiter', one)

        def ten():
            ps = []
            for _ in range(10):
                p = subprocess.Popen([sys.executable, '-c', WAITER, str(path_b)], stdout=subprocess.PIPE, text=True)
                p.stdout.readline()
                ps.append(p)
            return ps
        lock_window(c, '10 waiters', ten)
        locker.kill()
        locker.wait()
        holders.remove(locker)
    finally:
        for p in holders:
            p.kill()
            p.wait()
        for m in (b, a):
            if m is not None:
                m.close()
        c.stop_all()


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'setattr-cell')
