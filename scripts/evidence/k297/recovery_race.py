#!/usr/bin/env python3
"""K297 effect on real daemons: reclaim against a held recovery proof.

Three fault-build members and one mount; node 3 is SIGKILLed and restarted
with shim.c preloaded, which holds one recovery proof inside its pread().
  chunk      unlink() a file whose fragment that proof is reading
  segment    unlink() small packed files, kill node 3 before it removes the
             segment, and race the replayed journal against the proof
  inventory  hold the metadata phase, unlink() the other files of the page

Run from a built tree: make EFS_FUSE_PREFIX= all tests/faults/efsd, then
  EFS_STORE_ROOT=/data1/efs/runs/<run> TMPDIR=/tmp/<dir> \
  python3 scripts/evidence/k297/recovery_race.py [chunk segment inventory]
Prints observations; it asserts only that the cluster answers correctly.
"""
import os, re, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
from k33_daemons import Cluster, Mount, mgmt, payload  # noqa: E402


def files_in(c, i, sub, pat):
    out = set()
    for d, _, names in os.walk(c.dir / f'n{i}' / 'data' / sub):
        out |= {os.path.join(d, n) for n in names if re.match(pat, n)}
    return out


def frags(c, i):
    return files_in(c, i, 'exports', r'^\d+\.\d+\.\d+$')


def segs(c, i):
    return files_in(c, i, 'segments', r'^[0-9a-f]{16}\.[0-9a-f]+\.\d$')


def wait(what, cond, timeout=180):
    end = time.time() + timeout
    while time.time() < end:
        v = cond()
        if v:
            return v
        time.sleep(0.1)
    raise AssertionError(f'timed out: {what}')


def put(m, name, size):
    with open(m.path / name, 'wb') as f:
        f.write(payload(name, size))
        f.flush()
        os.fsync(f.fileno())


def check(m, names, sizes):
    for n in names:
        assert (m.path / n).read_bytes() == payload(n, sizes[n]), n


def report(c, m, label, keep, sizes, shim):
    c.wait_log(3, r'recovery: verified in \d+ ms|recovery: FAILED', timeout=120)
    run = c.last_run(3)
    for line in run.splitlines():
        if re.search(r'recovery: |barrier history|reclaim: |I25 ', line) and 'phase' not in line:
            print('  node3:', line[:260])
    ev = shim / 'events'
    for line in (ev.read_text().splitlines() if ev.exists() else []):
        print('  shim:', line.replace(str(c.dir), '<store>'))
    rc, out = mgmt(c.env, 'sync-status', c.ep(3))
    for line in out.splitlines():
        if re.search(r'recovery|segments|reason', line):
            print('  status:', line.strip()[:260])
    check(m, keep, sizes)
    with open(m.path / f'after-{label}', 'wb') as f:
        f.write(payload('after', 70001))
        f.flush()
        os.fsync(f.fileno())
    assert (m.path / f'after-{label}').read_bytes() == payload('after', 70001)
    rc, out = mgmt(c.env, 'data-commit', c.ep(3))
    print(f'  {len(keep)} kept files read exact; new write+fsync+read ok; data-commit node 3 rc={rc}')


def run(scenario, work, so):
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env.update(EFS_FAULT_PACK_MIN_AGE_MS='500', EFS_FAULT_PACK_INTERVAL_MS='200',
               EFS_FAULT_PACK_COMPACT_IDLE_S='1000000')
    c = Cluster(work, scenario, [1, 2, 3], env)
    shim = work / f'shim-{scenario}'
    shim.mkdir()
    hooked = dict(LD_PRELOAD=str(so), K297_DIR=str(shim))
    held = lambda name: (shim / name).exists() and (shim / name).read_text().strip()
    m = None
    try:
        c.start(1)
        c.start(2, join=1)
        c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        m = Mount(c, 1, f'mnt-{scenario}')
        sizes = {'keep': 2 * 1024 * 1024 + 11}
        put(m, 'keep', sizes['keep'])
        print(f'== {scenario}')

        if scenario == 'chunk':
            before = frags(c, 3)
            sizes['victim'] = 1024 * 1024 + 3
            put(m, 'victim', sizes['victim'])
            mine = sorted(frags(c, 3) - before)
            assert mine
            target = mine[0]
            peers = {i: len(frags(c, i)) for i in (1, 2)}
            c.stop(3, sig=signal.SIGKILL)
            (shim / 'read-match').write_text(f'0 {target}\n')
            c.restart(3, extra_env=hooked)
            wait('proof held', lambda: held('read-held'))
            os.unlink(m.path / 'victim')
            wait('peers reclaimed', lambda: all(len(frags(c, i)) < peers[i] for i in (1, 2)))
            gone = False
            try:
                gone = wait('node 3 unlink during proof', lambda: not os.path.exists(target), 15)
            except AssertionError:
                pass
            print(f'  while node 3 held the proof: its fragment file {"REMOVED" if gone else "still present"}')
            (shim / 'read-release').touch()
            wait('node 3 reclaimed', lambda: not (set(mine) & frags(c, 3)))
            keep = ['keep']

        elif scenario == 'segment':
            c.stop(3)
            c.restart(3, extra_env=hooked)
            c.wait_log(3, r'raft-host: up ')
            small = [f's{k}' for k in range(24)]
            for k, n in enumerate(small):
                sizes[n] = 900 + 700 * k
                put(m, n, sizes[n])
            wait('segments on node 3', lambda: segs(c, 3))
            time.sleep(3)  # let the packer switch every small file
            (shim / 'unlink-match').write_text('/data/segments/\n')
            for n in small:
                os.unlink(m.path / n)
            target = wait('node 3 about to remove a segment', lambda: held('unlink-held'))
            c.stop(3, sig=signal.SIGKILL)
            assert os.path.exists(target)
            (shim / 'unlink-held').unlink()
            (shim / 'unlink-match').write_text(target + '\n')
            (shim / 'read-match').write_text(f'0 {target}\n')
            c.restart(3, extra_env=hooked)
            got = wait('proof held, or recovery finished',
                       lambda: held('read-held') or
                       re.search(r'recovery: verified', c.last_run(3)))
            if held('read-held'):
                gone = False
                try:
                    gone = wait('unlink during proof', lambda: not os.path.exists(target), 15)
                except AssertionError:
                    pass
                print(f'  while node 3 held the proof: its segment file {"REMOVED" if gone else "still present"}')
                (shim / 'read-release').touch()
            else:
                print('  the journal worker took the guard first: the proof never opened the file')
            wait('segment removed', lambda: not os.path.exists(target))
            keep = ['keep']

        else:
            names = [f'f{k}' for k in range(8)]
            owner = {}
            for n in names:
                before = frags(c, 3)
                sizes[n] = 300000
                put(m, n, sizes[n])
                for p in frags(c, 3) - before:
                    owner[p] = n
            total = len(frags(c, 3))
            c.stop(3, sig=signal.SIGKILL)
            # The local scan reads each file once; the next read is the metadata phase.
            (shim / 'read-match').write_text(f'{total} /data/exports/\n')
            c.restart(3, extra_env=hooked)
            target = wait('metadata proof held', lambda: held('read-held'))
            assert 'recovery: phase metadata' in c.last_run(3)
            keep = ['keep'] + ([owner[target]] if target in owner else [])
            dead = [n for n in names if n not in keep]
            for n in dead:
                os.unlink(m.path / n)
            deadset = {p for p, n in owner.items() if n in dead}
            wait('node 3 reclaimed the deleted files', lambda: not (deadset & frags(c, 3)))
            print(f'  held in the metadata phase; {len(dead)} files unlinked and reclaimed on node 3')
            (shim / 'read-release').touch()

        report(c, m, scenario, keep, sizes, shim)
    finally:
        (shim / 'read-release').touch()
        (shim / 'unlink-release').touch()
        if m:
            m.close()
        c.stop_all()


work = Path(tempfile.mkdtemp(prefix='k297-race-', dir=os.environ.get('TMPDIR')))
so = work / 'shim.so'
subprocess.run(['gcc', '-O2', '-Wall', '-shared', '-fPIC', '-o', str(so),
                str(Path(__file__).with_name('shim.c')), '-ldl', '-pthread'], check=True)
for name in sys.argv[1:] or ['chunk', 'segment', 'inventory']:
    run(name, work, so)
shutil.rmtree(work, ignore_errors=True)
