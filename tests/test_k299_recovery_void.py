#!/usr/bin/env python3
"""K299: recovery keeps a root's barrier history when the only fragments it misses belong to files deleted meanwhile.

Three fault-build members and one mount. Node 3 is SIGKILLed and restarted with the K297 shim holding its
metadata-phase proof inside pread(); files whose fragments are in that inventory page are unlink()ed and reclaimed,
then the proof is released. Recovery then misses those fragments and the leader answers NOT_FOUND (superseded).
Asserted: the metadata phase saw superseded fragments, and node 3 never logs "barrier history forgotten".
Red on devel: rv_mark voids before it asks. Also printed (POSIX view): a file written and closed without fsync()
before the crash is fsync()ed after recovery; its return and the client's DATA_PROVE lines.
NOTRUN (77) without FUSE, as root, or without tests/faults/efsd."""
import os, re, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def frags(c, i):
    out = set()
    for d, _, names in os.walk(c.dir / f'n{i}' / 'data' / 'exports'):
        out |= {os.path.join(d, n) for n in names if re.match(r'^\d+\.\d+\.\d+$', n)}
    return out


def wait(what, cond, timeout=180):
    end = time.time() + timeout * k.SLOW
    while time.time() < end:
        v = cond()
        if v:
            return v
        time.sleep(0.1)
    raise AssertionError(f'timed out: {what}')


def put(m, name, size, sync=True):
    with open(m.path / name, 'wb') as f:
        f.write(k.payload(name, size))
        f.flush()
        if sync:
            os.fsync(f.fileno())


def main():
    if os.getuid() == 0 or not k.fuse_ok() or not (ROOT / 'tests/faults/efsd').exists():
        print('NOTRUN: needs FUSE as non-root and tests/faults/efsd')
        return 77
    work = Path(tempfile.mkdtemp(prefix='k299-', dir=os.environ.get('TMPDIR')))
    shim = work / 'shim'
    shim.mkdir()
    so = work / 'shim.so'
    subprocess.run(['gcc', '-O2', '-Wall', '-shared', '-fPIC', '-o', str(so), str(ROOT / 'scripts/evidence/k297/shim.c'),
                    '-ldl', '-pthread'], check=True)
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    held = lambda: (shim / 'read-held').exists() and (shim / 'read-held').read_text().strip()
    bad = []
    m = None
    try:
        c.start(1)
        c.start(2, join=1)
        c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        m = k.Mount(c, 1, 'm')
        names = [f'f{n}' for n in range(8)]
        owner = {}
        for n in names:
            before = frags(c, 3)
            put(m, n, 300000)
            for p in frags(c, 3) - before:
                owner[p] = n
        put(m, 'pending', 300000, sync=False)   # written and closed, not fsync()ed
        total = len(frags(c, 3))
        c.stop(3, sig=signal.SIGKILL)
        # The local scan reads each file once; the next read is the metadata phase.
        (shim / 'read-match').write_text(f'{total} /data/exports/\n')
        c.restart(3, extra_env=dict(LD_PRELOAD=str(so), K297_DIR=str(shim)))
        target = wait('metadata proof held', held)
        assert 'recovery: phase metadata' in c.last_run(3)
        keep = {owner.get(target)} - {None}
        dead = [n for n in names if n not in keep]
        for n in dead:
            os.unlink(m.path / n)
        deadset = {p for p, n in owner.items() if n in dead}
        wait('node 3 reclaimed the deleted files', lambda: not (deadset & frags(c, 3)))
        (shim / 'read-release').touch()
        c.wait_log(3, r'recovery: verified in \d+ ms|recovery: FAILED', timeout=120)
        run = c.last_run(3)
        lines = [l for l in run.splitlines() if 'recovery: ' in l and 'phase' not in l or 'barrier history' in l]
        for l in lines:
            print('REC node3', l[:260], flush=True)
        sup = [int(x) for x in re.findall(r'superseded=(\d+)', run)]
        if not sup or max(sup) == 0:
            bad.append('the case was not reached: no superseded fragment in the metadata phase')
        if 'barrier history forgotten' in run:
            bad.append('node 3 forgot its barrier history for fragments of deleted files')
        fd = os.open(m.path / 'pending', os.O_RDONLY)
        try:
            os.fsync(fd)
            err = 0
        except OSError as e:
            err = e.errno
        os.close(fd)
        print(f'REC fsync() of the unsynced file after recovery: errno {err}; read-back ok '
              f'{(m.path / "pending").read_bytes() == k.payload("pending", 300000)}', flush=True)
        for l in m.text().splitlines():
            if 'DATA_PROVE' in l or 'proven by their barrier history' in l or 'lost' in l.lower() or 'degraded' in l:
                print('REC mount', l[:240], flush=True)
    finally:
        (shim / 'read-release').touch()
        if m:
            m.close()
        c.stop_all()
    for msg in bad:
        print('FAIL', msg)
    print('PASS' if not bad else 'FAIL')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
