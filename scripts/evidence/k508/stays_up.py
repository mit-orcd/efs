#!/usr/bin/env python3
"""K508: a record given up on a mount that stays up, then write() into the same chunk, read back from a fresh mount.

usage: stays_up.py BUILD RUN HOST real|fault TRIES (Linux, one host, /data1 mounted). Three private members. Mount A
writes CS+600 bytes of f and fsync()s; eight processes keep write()ing chunk 0 of f through A (the lost byte stays only
while a write() runs). Give-up: fault = EFS_FAULT_GIVE_UP holds 1 (needs an EFS_FAULTS=1 build; not a real event);
real = one member that leads nothing is SIGSTOPped for 45 s while A writes and fsync()s. Then mount W writes the whole
chunk 1 ('B') and fsync()s, A opens f again and writes chunk 1 whole ('2'), a fresh mount reads chunk 1. Zeros are
wrong. K508_NO_INIT=1: a 1.0 build. K508_WAIT=s: wait before A's second write. Creates /data1/efs/{runs,mounts}/RUN."""
import os, signal, subprocess, sys, time
from pathlib import Path

build, run, host, mode, tries = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5])
CS = 128 * 1024
assert os.path.ismount('/data1')
top, mounts = Path('/data1/efs/runs') / run, Path('/data1/efs/mounts') / run
for d in (top, mounts, top / 'tmp'):
    d.mkdir()
eps = [f'{host}:{p}' for p in (18441, 18442, 18443)]
env = dict(os.environ, EFS_TRANSPORT='tcp', TMPDIR=str(top / 'tmp'))
procs, members = [], []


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
    raise SystemExit(f'NOTRUN timed out: {what}')


def raft(ep):
    return subprocess.run([str(build / 'efs-mgmt'), 'raft-status', ep], capture_output=True, text=True, timeout=10).stdout


def mount(tag, **e):
    m = mounts / tag
    m.mkdir()
    p = spawn([str(build / 'efs-fuse'), eps[0], str(m), '-f', '-ofsname=none,subtype=efs-fuse'], f'{tag}.log',
              EFS_DCACHE_TRACE='1', **e)
    until(lambda: os.path.ismount(m), 60, f'mount {tag}')
    return p, m


def unmount(p, m):
    subprocess.run(['fusermount3', '-u', str(m)])
    p.wait(timeout=120)


def call(fn, *a):
    try:
        return fn(*a)
    except OSError as e:
        return f'errno{e.errno}'


KEEP = 'import os,sys\nfd=os.open(sys.argv[1],os.O_WRONLY)\nwhile True:\n    try: os.pwrite(fd,b"k"*%d,0*%d)\n    except OSError: pass\n' % (CS, CS)
try:
    for i, ep in enumerate(eps):
        st = top / f'n{i + 1}'
        st.mkdir()
        join = [ep, str(st)] if i == 0 else ['--join', eps[0], '--listen', ep, str(st)]
        if i == 0 and not os.environ.get('K508_NO_INIT'):  # 1.0 has no --init-cluster
            subprocess.run([str(build / 'efsd'), '--init-cluster', ep, str(st), '--quota', '2G', '--writers', '2', '--discovery-port', '0'],
                           env=env, check=True, capture_output=True, timeout=120)
        members.append(spawn([str(build / 'efsd'), *join, '--quota', '2G', '--writers', '2', '--discovery-port', '0'],
                             f'n{i + 1}.log'))
    until(lambda: 'voters=0x7' in raft(eps[0]) and all(sum(f'group {g} hosted=1 role=LEADER' in raft(ep) for ep in eps) == 1
                                                    for g in (0, 2)), 120, 'voter set and leaders')
    for t in range(tries):
        fault = top / f'give-up{t}'
        a, am = mount(f'a{t}', **({'EFS_FAULT_GIVE_UP': str(fault)} if mode == 'fault' else {}))
        f = os.open(am / f'f{t}', os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        ino = os.fstat(f).st_ino
        os.pwrite(f, b'o' * (CS + 600), 0)
        os.fsync(f)
        keeps = [subprocess.Popen([sys.executable, '-c', KEEP, str(am / f'f{t}')]) for _ in range(8)]
        time.sleep(0.5)
        s = None
        try:
            if mode == 'fault':
                fault.write_text('1\n')
            else:
                leaders = {i for i, ep in enumerate(eps) if 'role=LEADER' in raft(ep)}
                s = next((i for i in (2, 1, 0) if i not in leaders), 2)
                members[s].send_signal(signal.SIGSTOP)
            r1 = call(os.pwrite, f, b'1' * 200, CS + 600)
            if s is not None:
                time.sleep(45)
            r2 = call(os.fsync, f)
            w, wm = mount(f'w{t}')
            with open(wm / f'f{t}', 'r+b', buffering=0) as wf:
                os.pwrite(wf.fileno(), b'B' * CS, CS)
                os.fsync(wf.fileno())
            unmount(w, wm)
            time.sleep(float(os.environ.get('K508_WAIT', 0)))
            call(os.close, f)
            f = os.open(am / f'f{t}', os.O_RDWR)  # a new open: the old one has its error
            r3 = call(os.pwrite, f, b'2' * CS, CS)
            r4 = call(os.fsync, f)
        finally:
            if s is not None:
                members[s].send_signal(signal.SIGCONT)
            for k in keeps:
                k.kill()
            for k in keeps:
                k.wait()
        call(os.close, f)
        unmount(a, am)
        lines = (top / f'a{t}.log').read_text(errors='replace').splitlines()
        given = [ln for ln in lines if 'fault-give-up' in ln or 'report-stuck ' in ln or 'report-span-lost' in ln]
        r, rm = mount(f'r{t}')
        part = (rm / f'f{t}').read_bytes()[CS:2 * CS]
        sz = os.stat(rm / f'f{t}').st_size
        unmount(r, rm)
        got = {chr(c) if c else '0': part.count(c) for c in set(part)}
        print(f'try={t} mode={mode} ino={ino} r={r1},{r2},{r3},{r4} given_up={len(given)} got={got} size={os.stat(rm / f'f{t}').st_size if os.path.ismount(rm) else sz}', flush=True)
        for ln in [x for x in lines if f'ino={ino} ' in x and any(k in x for k in ('give-up', 'report-stuck', 'put-full-verdict', 'lost', 'force-discard'))][:6]:
            print('  ', ln[:180], flush=True)
        if part.count(0):
            print('WRONG', flush=True)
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
