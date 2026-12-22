#!/usr/bin/env python3
"""K249 real mount: the slot flush's upload of chunk N of file F fails while fsync(F) has listed F's dirty chunks.

The slot flush is reached by the inline help of a write() to another file (G) past twice the soft target
(EFS_DCACHE_BYTES 1 MiB, its minimum). Order comes from holds the case releases (EFS_FAULT_U1_HOLD), never from time:
  1. hold `take N` of F; dirty N (1 byte into the published chunk: have_base=1, partial) and M (1 byte into a fresh
     chunk of F: have_base=0, so neither the reclaim walk nor the slot flush takes it, only fsync).
  2. 1-byte writes into fresh chunks of G (have_base=0) past the soft target: a reclaim thread claims N and parks in
     the take hold. The others skip N (reclaim_claimed).
  3. hold `slot-put N`; more writes into G past twice the target: the inline help walks slots from 0 (a fresh mount;
     N's chunk index is chosen so that its slot is below 8), steals N and parks after storing the fragments.
  4. release the take: the reclaim thread finds N in the window and lets it go.
  5. hold `take M`; fsync(F) in a thread: its first pass lists M (N is in the window) and parks on M.
  6. 'L' to the slot-put hold: the upload fails, the window closes, N is marked again (trace `slot-putfail`).
     Then release M; fsync's return code, then N's byte read through a second mount.
fsync() 0 with N's old byte on the second mount is the false 0 (devel plus the hook); with the fix fsync stores N.
Requires an EFS_FAULTS=1 build (make EFS_FAULTS=1 all tests/faults/efsd), Linux FUSE. Exit 77 = NOTRUN,
1 = a false 0 seen, 0 = every reached iteration honest. Usage: --work --out [--iterations K] [--call fsync|close] [--build-root]
--call close: the standalone close(2) path runs the same parked flush (K249 row: close path and all upload paths).
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading

import k33_daemons as k
from test_u1_flush_direct_mounted import Events

ROOT = Path(__file__).resolve().parents[1]
CS = 128 * 1024
M64 = (1 << 64) - 1


def lock_slot(x, slots):
    """efs_ino_lock_slot (include/efs/common.h)."""
    x ^= x >> 33
    x = (x * 0xff51afd7ed558ccd) & M64
    x ^= x >> 33
    x = (x * 0xc4ceb9fe1a85ec53) & M64
    x ^= x >> 33
    return x % slots


def dcache_slot(ino, ci):
    """dcache_slot (src/client/write.c)."""
    return lock_slot((ino ^ (ci * 0xBF58476D1CE4E5B9)) & M64, 65536)


def low_slot_ci(ino):
    return next(ci for ci in range(1, 1 << 24) if dcache_slot(ino, ci) < 8)


def iteration(c, i, reader, env, events, fifos, call='fsync'):
    m = k.Mount(c, 1, f'w{i}', env=env)
    hold = Path(env['EFS_FAULT_U1_HOLD'])
    fd = gfd = None
    out = {}
    try:
        f = m.path / f'f{i}'
        fd = os.open(f, os.O_CREAT | os.O_RDWR, 0o600)
        ino = os.fstat(fd).st_ino
        n = low_slot_ci(ino)
        mci = 0
        out.update(ino=ino, n=n, n_slot=dcache_slot(ino, n))
        assert os.pwrite(fd, b'A' * CS, n * CS) == CS
        os.fsync(fd)  # N published: a later 1-byte write keeps have_base=1
        gfd = os.open(m.path / f'g{i}', os.O_CREAT | os.O_RDWR, 0o600)
        f0, f1, f2 = (c.dir / f'i{i}.{x}' for x in (0, 1, 2))
        for p in (f0, f1, f2):
            os.mkfifo(p)
            fifos.append(os.open(p, os.O_RDWR | os.O_NONBLOCK))
        ready = lambda p: Path(str(p) + '.ready').exists()
        hold.write_text(f'take {n} {f0} {ino}\n')
        assert os.pwrite(fd, b'B', n * CS) == 1
        assert os.pwrite(fd, b'M', mci * CS) == 1
        g = 0
        while not ready(f0) and g < 14:  # at most 16 dirty chunks: not past 2 MiB yet
            assert os.pwrite(gfd, b'g', g * CS) == 1
            g += 1
        try:
            events.until(lambda: ready(f0), 6)
        except AssertionError:
            out['outcome'] = 'notreached-take'
            return out
        hold.write_text(f'slot-put {n} {f1} {ino}\n')

        def ballast():  # the write that reaches N parks in the slot-put hold until step 6
            for x in range(g, g + 64):
                if ready(f1):
                    return
                os.pwrite(gfd, b'g', x * CS)
        bt = threading.Thread(target=ballast, daemon=True)
        bt.start()
        try:
            events.until(lambda: ready(f1), 6)
        except AssertionError:
            out['outcome'] = 'notreached-slot'
            return out
        os.write(fifos[-3], b'R')
        events.until(lambda: re.search(r'u1-released phase=take ino=%d ci=%d ' % (ino, n), m.text()), 6)
        hold.write_text(f'take {mci} {f2} {ino}\n')
        res = {}

        def do_fsync():   # --call close: the same flush through close(2) (the standalone close path)
            try:
                if call == 'close':
                    os.close(fd)
                else:
                    os.fsync(fd)
                res['rc'] = 0
            except OSError as e:
                res['rc'] = -e.errno
        ft = threading.Thread(target=do_fsync, daemon=True)
        ft.start()
        try:
            events.until(lambda: ready(f2), 6)
        except AssertionError:
            out['outcome'] = 'notreached-fsync'
            return out
        os.write(fifos[-2], b'L')
        events.until(lambda: re.search(r'dcache ino=%d ci=%d slot-putfail ' % (ino, n), m.text()), 6)
        os.write(fifos[-1], b'R')
        ft.join(30)
        assert not ft.is_alive(), 'fsync did not return'
        rfd = os.open(reader.path / f'f{i}', os.O_RDONLY)
        try:
            byte = os.pread(rfd, 1, n * CS)
        finally:
            os.close(rfd)
        out.update(fsync_rc=res['rc'], n_byte=byte.decode('latin-1'))
        if res['rc'] != 0:
            out['outcome'] = 'error'
        else:
            out['outcome'] = 'stored' if byte == b'B' else 'false0'
        bt.join(30)
        return out
    finally:
        if hold.exists():
            hold.unlink()
        for x in fifos:
            os.write(x, b'R')  # a parked hold ends now, not after its 8 s
        for x in (fd, gfd):
            if x is not None:
                try:
                    os.close(x)
                except OSError:    # fd already closed by the close arm
                    pass
        m.close()


def source_id(build, given):
    """The commit the identity record names; refuses rather than record an unknown one."""
    if given:
        return given
    if (build / '.git').exists():
        return subprocess.check_output(['git', '-C', str(build), 'rev-parse', 'HEAD'], text=True).strip()
    got = os.environ.get('EFS_GIT_ID', '')
    if got and got != 'unknown':    # the Makefile's own placeholder is no id
        return got
    sys.exit(f'K249: REFUSED: no commit id: {build} has no .git; set EFS_GIT_ID or pass --source-id')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--work', type=Path, required=True, help='fresh owned efs-K249-* tree directly under TMPDIR')
    ap.add_argument('--out', type=Path, required=True, help='fresh external evidence directory')
    ap.add_argument('--build-root', type=Path, default=ROOT, help='built EFS_FAULTS=1 tree')
    ap.add_argument('--source-id', help='commit of a git-archive build tree (recorded, not checked)')
    ap.add_argument('--iterations', type=int, default=10)
    ap.add_argument('--call', choices=('fsync', 'close'), default='fsync', help='the flush under test: fsync(2) or close(2)')
    a = ap.parse_args()
    build = a.build_root.resolve()
    k.EFSD, k.FUSE, k.MGMT = build / 'tests/faults/efsd', build / 'efs-fuse', build / 'efs-mgmt'
    if not sys.platform.startswith('linux') or not k.fuse_ok():
        print('NOTRUN: Linux FUSE and a fault-enabled client are required')
        return 77
    # The hold hook (src/client/write.c, #if EFS_FAULTS) is absent from a plain efs-fuse: every iteration would wait its 6 s for a
    # hold that never comes and end 'notreached-take'. Say so before the cluster starts.
    if b'EFS_FAULT_U1_HOLD' not in k.FUSE.read_bytes():
        print('NOTRUN: needs EFS_FAULTS build (efs-fuse has no EFS_FAULT_U1_HOLD hook); make fault-gate-bins')
        return 77
    work, out = a.work.resolve(), a.out.resolve()
    if work.parent != Path(tempfile.gettempdir()).resolve() or not work.name.startswith('efs-K249-'):
        ap.error('--work must be a fresh efs-K249-* tree directly under TMPDIR')
    if out == ROOT or ROOT in out.parents or out == work or work in out.parents:
        ap.error('--out must be external to Git and the fixture')
    source = source_id(build, a.source_id)
    work.mkdir(exist_ok=False)
    out.mkdir(parents=True, exist_ok=False)
    identity = {'source': source,
                'argv': sys.argv, 'work': str(work),
                'binaries': {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in (k.EFSD, k.FUSE, k.MGMT)},
                'write_sha256': hashlib.sha256((build / 'src/client/write.c').read_bytes()).hexdigest(),
                'driver_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    (out / 'identity.json').write_text(json.dumps(identity, indent=2) + '\n')
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'cluster', (1, 2, 3), env)
    mountenv = dict(env, EFS_FAULT_U1_HOLD=str(work / 'hold'), EFS_DCACHE_BYTES=str(1 << 20), EFS_DCACHE_TRACE='1')
    results, fifos = [], []
    events = None
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        reader = k.Mount(c, 2, 'reader')
        events = Events(c.dir)
        for i in range(a.iterations):
            r = iteration(c, i, reader, mountenv, events, fifos, a.call)
            for x in fifos:
                os.close(x)
            fifos.clear()
            results.append(r)
            print(f'iteration {i}: {r}', flush=True)
    finally:
        for x in fifos:
            os.close(x)
        c.stop_all()
        if events is not None:
            events.close()
        counts = {}
        for r in results:
            counts[r.get('outcome')] = counts.get(r.get('outcome'), 0) + 1
        reached = sum(v for o, v in counts.items() if o in ('stored', 'false0', 'error'))
        verdict = 'FAIL' if counts.get('false0') else 'PASS' if reached else 'NOTRUN'
        (out / 'result.json').write_text(json.dumps({'verdict': verdict, 'counts': counts, 'iterations': results,
                                                     'cleanup_notes': c.notes, 'retained_fixture': str(work)},
                                                    indent=2) + '\n')
        for p in c.dir.glob('*.log'):
            (out / p.name).write_bytes(p.read_bytes())
        (out / 'SHA256SUMS').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest() + '  ' + p.name + '\n'
                                               for p in sorted(out.iterdir()) if p.is_file() and p.name != 'SHA256SUMS'))
        print(f'K249 slot-put mounted: {verdict} {counts}; fixture {work}; evidence {out}', flush=True)
    return {'FAIL': 1, 'PASS': 0, 'NOTRUN': 77}[verdict]


if __name__ == '__main__':
    sys.exit(main())
