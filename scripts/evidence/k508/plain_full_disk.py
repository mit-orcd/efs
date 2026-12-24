#!/usr/bin/env python3
"""K508, plain build, real events only: the unmount discard with one member's disk full and another stopped.

Three private members; n2's store is on a small disk of its own. A file f of mount A ends 600 bytes into chunk 1;
mount W writes the whole chunk 1 and fsync()s. A member that leads no group is stopped with SIGSTOP, A writes chunk 1
('1'; its upload then waits for that member), 200 bytes of a lower-numbered file x, and 200 bytes more of chunk 1
('2'). One ballast file inside n2's store fills its disk down to the write floor. A gets SIGTERM; DELAY seconds later
the stopped member gets SIGCONT. A fresh mount reads f: zero bytes in chunk 1 are wrong.

State reached (fixed before the run of Dec 23 on ecda824293): the older upload of f chunk 1 is out when A logs
force-discard of it, no put-record of the chunk follows for it (the next such line, if any, is keep-putfail), and A logs
0 put tickets outstanding at unmount. A try that does not meet this is NOTRUN, not a pass. Right file: chunk 0 as A
fsync()ed it, chunk 1 the accepted '1' bytes below the cut and B's from the cut on (1*B*), no zeros.
Each DELAY is one try. The last line counts tries, reached and
wrong. A try whose write() fails before the SIGTERM (no quorum) is not counted as reached: neither pass nor fail,
though zeros in it still count as wrong. Exit 1 when any try is wrong, 77 (NOTRUN) when none reached the state or a wait timed out, 0 otherwise. K508_ROOM=stop|delete|before; K508_AFTER=s: with delete, the ballast goes s after the line. usage: plain_full_disk.py BUILD RUN HOST DELAY...   (no EFS_FAULT_* in the environment)
Creates /data1/efs/{runs,mounts}/RUN and /data2/efs/k443/RUN; removes only the ballast."""
import errno
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

build, run, host, delays = Path(sys.argv[1]), sys.argv[2], sys.argv[3], [float(d) for d in sys.argv[4:]]
assert not [k for k in os.environ if k.startswith('EFS_FAULT')]
assert ' T efs_fault_write_hold' not in subprocess.check_output(['nm', str(build / 'efs-fuse')], text=True)  # plain: only the weak reference
CS, GiB = 128 * 1024, 1 << 30
assert os.path.ismount('/data1') and os.path.ismount('/data2')
top, full = Path('/data1/efs/runs') / run, Path('/data2/efs/k443') / run
mounts = Path('/data1/efs/mounts') / run
for d in (top, full, mounts, top / 'tmp'):
    d.mkdir()
eps = [f'{host}:{p}' for p in (18441, 18442, 18443)]
stores = [top / 'n1', full / 'n2', top / 'n3']
env = dict(os.environ, EFS_TRANSPORT='tcp', TMPDIR=str(top / 'tmp'))
members, procs = [], []


def step(what):
    """Controller steps with the logs' clock (UTC)."""
    t = time.time()
    print('   ', time.strftime('%H:%M:%S', time.gmtime(t)) + f'.{int(t % 1 * 1000):03d}', what, flush=True)


def spawn(argv, log, **e):
    p = subprocess.Popen(argv, stdout=open(top / log, 'w'), stderr=subprocess.STDOUT, env=dict(env, **e))
    procs.append(p)
    return p


def until(pred, seconds, what):
    end = time.time() + seconds
    while time.time() < end:
        if pred():
            return
        time.sleep(0.1)
    print(f'NOTRUN timed out: {what}', flush=True)
    sys.exit(77)


def raft(ep):
    return subprocess.run([str(build / 'efs-mgmt'), 'raft-status', ep], capture_output=True, text=True, timeout=10).stdout


def mount(tag):
    m = mounts / tag
    m.mkdir()
    p = spawn([str(build / 'efs-fuse'), eps[0], str(m), '-f', '-ofsname=none,subtype=efs-fuse'], f'{tag}.log',
              EFS_DCACHE_TRACE='1')
    until(lambda: os.path.ismount(m), 60, f'mount {tag}')
    return p, m


def unmount(p, m):
    subprocess.run(['fusermount3', '-u', str(m)])
    p.wait(timeout=120)


reached = wrong = uncounted = 0
try:
    for i, (ep, st) in enumerate(zip(eps, stores)):
        st.mkdir()
        join = [ep, str(st)] if i == 0 else ['--join', eps[0], '--listen', ep, str(st)]
        if i == 0 and b'--init-cluster' in (build / 'efsd').read_bytes():  # K498: the one-time first start
            subprocess.run([str(build / 'efsd'), '--init-cluster', *join, '--quota', '256M', '--writers', '2',
                            '--discovery-port', '0'], env=env, check=True, timeout=120, stdout=open(top / 'init.log', 'w'),
                           stderr=subprocess.STDOUT)
        members.append(spawn([str(build / 'efsd'), *join, '--quota', '256M', '--writers', '2',
                              '--discovery-port', '0'], f'n{i + 1}.log'))
    until(lambda: 'voters=0x7' in raft(eps[0]) and all(sum(f'group {g} hosted=1 role=LEADER' in raft(ep) for ep in eps) == 1
                                                    for g in (0, 2)), 120, 'voter set and leaders')
    print(raft(eps[0]), flush=True)
    for t, delay in enumerate(delays):
        a, am = mount(f'a{t}')
        x = os.open(am / f'x{t}', os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        f = os.open(am / f'f{t}', os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        ino, xino = os.fstat(f).st_ino, os.fstat(x).st_ino
        assert xino < ino
        first = os.pwrite(f, b'o' * (CS + 600), 0)
        os.fsync(f)
        w, wm = mount(f'w{t}')
        with open(wm / f'f{t}', 'r+b', buffering=0) as wf:
            bn = os.pwrite(wf.fileno(), b'B' * CS, CS)
            os.fsync(wf.fileno())
        unmount(w, wm)
        # stop a member that leads nothing and is not the full one
        leaders = {i for i, ep in enumerate(eps) if 'role=LEADER' in raft(ep)}
        s = next((i for i in (2, 0) if i not in leaders), 2)
        members[s].send_signal(signal.SIGSTOP)
        step(f'try {t}: B fsync done before, SIGSTOP n{s + 1}')
        try:
            v = os.statvfs(full)  # fill first: the full member refuses the older upload too
            ballast = full / 'n2' / 'k508-ballast'
            fd = os.open(ballast, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            os.posix_fallocate(fd, 0, v.f_bavail * v.f_frsize - GiB - (100 << 20))
            os.close(fd)
            time.sleep(3)  # the member samples statvfs(); a stale sample accepts the older upload
            step('disk full (ballast written 3 s ago)')
            r1 = r2 = r3 = None
            try:  # both conditions precede these: with no quorum for one, the try is not the cell's state
                r1 = os.pwrite(f, b'1' * CS, CS)
                r2 = os.pwrite(x, b'x' * 200, 0)
                r3 = os.pwrite(f, b'2' * 200, CS + 600)
            except OSError as e:
                step(f'try {t}: NOT COUNTED, no quorum at the write: {e.strerror}')
            time.sleep(0.3)
            t0 = time.time()
            a.send_signal(signal.SIGTERM)
            if os.environ.get('K508_ROOM') == 'before':  # the ballast deleted before the discard line, then SIGCONT
                time.sleep(delay)
                ballast.unlink()
                step('ballast deleted before SIGCONT')
            step(f'pwrite A1={r1} x={r2} A2={r3}; SIGTERM A')
            time.sleep(delay)
            if os.environ.get('K508_ROOM') in ('stop', 'delete', '1'):  # after the discard: free the disk (stop|delete)
                members[s].send_signal(signal.SIGCONT)
                step(f'SIGCONT n{s + 1}')
                alog = open(top / f'a{t}.log', errors='replace')
                seen, end = '', time.time() + 60
                while f'force-discard ino={ino} ci=1 ' not in seen and time.time() < end and a.poll() is None:
                    seen = seen[-200:] + alog.read()
                    time.sleep(0.001)
                if os.environ['K508_ROOM'] == 'delete':  # the ballast deleted and nothing else
                    time.sleep(float(os.environ.get('K508_AFTER', 0)))
                    step(f'discard line seen={f"force-discard ino={ino} ci=1 " in seen} A exited={a.poll() is not None}')
                    ballast.unlink()
                    step('ballast deleted')
                else:
                    members[s].send_signal(signal.SIGSTOP)
                    step(f'SIGSTOP n{s + 1} (second)')
                    ballast.unlink()
                    step('ballast deleted')
                    time.sleep(3)
        finally:
            members[s].send_signal(signal.SIGCONT)
            step(f'SIGCONT n{s + 1}')
        rc = a.wait(timeout=240)
        took = time.time() - t0
        closed = []  # close() of x, then f: 0 or the errno name (A has exited: the mount is gone)
        for h in (x, f):
            try:
                os.close(h)
                closed.append(0)
            except OSError as e:
                closed.append(errno.errorcode.get(e.errno, e.errno))
        ballast.unlink(missing_ok=True)
        log = (top / f'a{t}.log').read_text(errors='replace')
        lines = log.splitlines()
        disc = next((i for i, ln in enumerate(lines) if f'force-discard ino={ino} ci=1 ' in ln), None)
        failed = (f'ino={ino} ci=1 keep-putfail', f'ino={ino} ci=1 stop-refused')
        state = False
        if disc is not None:
            n = lambda what: sum(f'ino={ino} ci=1 {what}' in ln for ln in lines[:disc])
            out = n('snap-copy') - n('put-record') - n('keep-putfail')
            after = next((ln for ln in lines[disc:] if f'ino={ino} ci=1 put-record' in ln
                          or f'ino={ino} ci=1 keep-putfail' in ln), '')
            tickets = any('put tickets outstanding at unmount: 0 ' in ln for ln in lines[disc:])
            state = out > 0 and 'put-record' not in after and tickets
        for ln in lines:
            if any(k in ln for k in (*failed, 'force-discard ino=', 'put-full-verdict')):
                print('  ', ln[:170], flush=True)
        r, rm = mount(f'r{t}')
        data = (rm / f'f{t}').read_bytes()
        unmount(r, rm)
        part = data[CS:2 * CS]
        got = {chr(c) if c else '0': part.count(c) for c in set(part)}
        print(f'try={t} delay={delay} stopped=n{s + 1} leaders={sorted(i + 1 for i in leaders)} '
              f'pwrite={first},{bn},{r1},{r2},{r3} close={closed} exit={rc} took_s={took:.1f} discarded={disc is not None} '
              f'state={state} size={len(data)} got={got}', flush=True)
        counted = r3 is not None
        uncounted += not counted
        state = state and counted
        reached += state
        if len(data) != 2 * CS or data[:CS] != b'o' * CS or not re.fullmatch(rb'1*B*', part):
            wrong += 1
            print(f'WRONG try={t}; store kept', flush=True)
finally:
    for m in mounts.glob('*'):
        if os.path.ismount(m):
            subprocess.run(['fusermount3', '-uz', str(m)])
    for p in procs:
        if p.poll() is None:
            p.send_signal(signal.SIGCONT)
            p.terminate()
    for p in procs:
        try:
            p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            p.kill()
    b = full / 'n2' / 'k508-ballast'
    if b.exists():
        b.unlink()
print(f'K508 plain: tries={len(delays)} reached={reached} wrong={wrong} not_counted={uncounted}', flush=True)
sys.exit(1 if wrong else 77 if not reached else 0)
