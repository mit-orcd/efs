#!/usr/bin/env python3
"""1.0.1 stores, all three daemons killed, all three started with 1.0.2 at once. No mount; efs-bench is the client.

argv: RUNDIR SETS [rekill|clean|cleancut]; EFSD_NEW names another 1.0.2 efsd      RUNDIR holds old/ (24adeffd6e5c) and new/ (the take-over), both built.
NOTRUN (exit 77) when the kill left a clean record, or (rekill) node 2 had already finished its first start.
Every wait has a limit.
"""
import os, re, signal, struct, subprocess, sys, tempfile, time
from pathlib import Path

R, SIZE, REKILL = Path(sys.argv[1]), sys.argv[2], 'rekill' in sys.argv[3:]
OLD, NEW = R / 'old', R / 'new'
CUT = 'cleancut' in sys.argv[3:]  # clean stop, then every member is killed in its first start before it serves
CLEAN = CUT or 'clean' in sys.argv[3:]  # 1.0.1 is stopped cleanly instead
NEWD = Path(os.environ.get('EFSD_NEW', NEW / 'efsd'))
sys.path.insert(0, str(OLD / 'tests'))
import k33_daemons as k  # 1.0.1's own harness forms 1.0.1's cluster

env = {a: b for a, b in os.environ.items() if not a.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
work = Path(tempfile.mkdtemp(prefix='t101-', dir=R / 'tmp')).resolve()
print('work', work, flush=True)


def bench(tree, ep, *args, timeout=900):
    r = subprocess.run([str(tree / 'efs-bench'), ep, *args], env=env, capture_output=True, text=True, timeout=timeout)
    line = [l for l in r.stdout.splitlines() if l.startswith('BENCH_')]
    if r.returncode:
        print('\n'.join(r.stderr.splitlines()[-14:]), flush=True)
    return r.returncode, (line[-1] if line else (r.stdout + r.stderr)[-600:])


def record(i):
    """(magic, clean) of node i's durability record."""
    b = (c.dir / f'n{i}' / '.efs-durable-epoch').read_bytes()
    return b[:8].decode(), struct.unpack('>Q', b[16:24])[0]


c = k.Cluster(work, 'c', [1, 2, 3], env)
procs = {}
try:
    c.start(1, quota='40G')
    for i in (2, 3):
        c.start(i, join=1, quota='40G')
    c.wait_log(1, r'raft-host: formed: 3 members', timeout=120)
    for i in (2, 3):
        c.wait_log(i, r'raft-host: up ', timeout=120)
    sets = int(SIZE)  # 128 MiB each, every one acknowledged (efs-bench ends with fsync)
    for n in range(sets):
        rc, line = bench(OLD, c.ep(1), '--size', '128M', '--workers', '8', '--id', str(n + 1))
        print('1.0.1 write:', rc, line, flush=True)
        assert rc == 0, 'the 1.0.1 write was not acknowledged'
    busy = subprocess.Popen([str(OLD / 'efs-bench'), c.ep(1), '--size', '128M', '--workers', '8', '--id', '1000'],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.6)  # the kill is meant to land while 1.0.1 is writing; printed either way
    running = busy.poll() is None
    for i in (1, 2, 3):
        c.expect_exit(i)
    for i in (1, 2, 3):
        c.procs[i].send_signal(signal.SIGTERM if CLEAN else signal.SIGKILL)
    for i in (1, 2, 3):
        c.procs.pop(i).wait(60)
    busy.kill()
    busy.wait(60)
    before = {i: record(i) for i in (1, 2, 3)}
    print('killed while writing:', running, 'records:', before, flush=True)
    if any(m != 'EFSDUR03' or bool(cl) != CLEAN for m, cl in before.values()):
        print('NOTRUN: the stop did not leave the three 1.0.1 records asked for')
        sys.exit(77)
    frags = {i: sum(len(f) for _, _, f in os.walk(c.dir / f'n{i}' / 'data')) for i in (1, 2, 3)}
    print('fragment files:', frags, flush=True)

    def start(i):
        log = open(c.dir / f'new{i}.log', 'a')
        procs[i] = subprocess.Popen([str(NEWD), c.ep(i), str(c.dir / f'n{i}'), '--quota', '40G', '--writers', '2',
                                     '--discovery-port', '0'], env=env, stdout=log, stderr=subprocess.STDOUT)

    def said(i):
        return (c.dir / f'new{i}.log').read_text(errors='replace')

    def wait(what, pred, limit):
        end = time.monotonic() + limit
        while not pred():
            for i, p in procs.items():
                assert p.poll() is None, f'node {i} exited {p.returncode}: {said(i)[-1500:]}'
            assert time.monotonic() < end, what + ''.join(f'\n--- node {i}\n{said(i)[-1500:]}' for i in procs)
            time.sleep(0.02)

    if CUT:
        rec = {}
        for i in (1, 2, 3):
            path, end = c.dir / f'n{i}' / '.efs-durable-epoch', time.monotonic() + 60
            start(i)
            while path.read_bytes()[:8] != b'EFSDUR04':  # no sleep: the window up to serving is short
                assert time.monotonic() < end and procs[i].poll() is None, said(i)[-1500:]
            procs[i].send_signal(signal.SIGKILL)
            procs[i].wait(60)
            rec[i] = record(i)
            if 'raft-host: up' in said(i):  # started after the serving call
                print('NOTRUN: the kill came after node', i, 'was serving')
                sys.exit(77)
        print('records after the cut in the first start:', rec, flush=True)
    t0 = time.monotonic()
    for i in (1, 2, 3):
        start(i)
    if REKILL:
        wait('node 2 never began its first start', lambda: 'first start on a 1.0.1 store' in said(2), 120)
        procs[2].send_signal(signal.SIGKILL)
        procs[2].wait(60)
        done = 'recovery: verified' in said(2)
        print('node 2 killed in its first start; it had verified already:', done, 'record:', record(2), flush=True)
        if done:
            print('NOTRUN: the second kill came after the first start had ended')
            sys.exit(77)
        start(2)
    verified = {}

    def all_verified():
        for i in (1, 2, 3):
            if i not in verified and 'recovery: verified' in said(i):
                verified[i] = round(time.monotonic() - t0, 2)
        return len(verified) == 3
    if CLEAN:
        wait('not every member finished judging its drives',
             lambda: all('reclaim: recovery complete' in said(i) for i in (1, 2, 3)), 900)
        fenced = [i for i in (1, 2, 3) if 'recovery uncertain' in said(i)]
        assert not fenced, f'clean stores were fenced: {fenced}'
    else:
        wait('not every member verified', all_verified, 900)
    print('seconds from start to verified:', verified, flush=True)
    for i in (1, 2, 3):
        for l in said(i).splitlines():
            if re.search(r'first start|reclaim: recovery|recovery: (started|verified|rebuild)|missing or damaged|'
                         r'UNRECOVERABLE|recovery uncertain', l):
                print(f'  n{i}: {l[:260]}')
    out = None

    def commit():
        global out
        out = subprocess.run([str(NEW / 'efs-mgmt'), 'data-commit', *[c.ep(i) for i in (1, 2, 3)]], env=env,
                             capture_output=True, text=True, timeout=120)
        return out.returncode == 0
    wait('DATA_COMMIT never answered 0 on all three', commit, 120)
    print(out.stdout.strip(), flush=True)
    for n in range(sets):
        rc, line = bench(NEW, c.ep(1), '--read', '--size', '128M', '--workers', '8', '--id', str(n + 1))
        print('1.0.2 read of acknowledged set:', rc, line, flush=True)
        assert rc == 0, 'an acknowledged byte did not read back'
    for mode in ([], ['--read']):
        rc, line = bench(NEW, c.ep(1), *mode, '--size', '128M', '--workers', '8', '--id', '2000')
        print('1.0.2 write and read after the take-over:', rc, line, flush=True)
        assert rc == 0, 'the taken-over cluster did not accept or return a new write'
    print('records after:', {i: record(i) for i in (1, 2, 3)})
    if CLEAN:
        for p in procs.values():
            p.send_signal(signal.SIGTERM)
        for p in procs.values():
            p.wait(120)
        print('records after a clean stop:', {i: record(i) for i in (1, 2, 3)})
    print('tsan warnings:', sum(said(i).count('WARNING: ThreadSanitizer') for i in (1, 2, 3)))
    print('CELL PASS', flush=True)
finally:
    for p in list(procs.values()) + list(c.procs.values()):
        p.kill()
    for p in list(procs.values()) + list(c.procs.values()):
        p.wait(60)
