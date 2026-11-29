#!/usr/bin/env python3
"""dead_appender.py [--runs 3] [--cells NAME,...]

An O_APPEND writer dies with reservations open (K129). 3 members; per run a fresh mount A (member 1) opens a new file
O_APPEND, write()s 8 records of 128 KiB, fsync()s, write()s 8 more and efs-fuse A is SIGKILLed. Mount B (member 2) then
does the cell's calls, a fresh mount (member 3) stat()s and read()s, the operator runs `efs-mgmt raft-session fence`
with the holder that `raft-append-holders` names, and another fresh mount reads again. Every range B fsync()ed with
return 0 must read back at its offset; A's 8 fsync()ed records too.
  far       pwrite 128 KiB ending at 3 MiB (past A's reserved end, 2 MiB), fsync
  just      pwrite 128 KiB at 2 MiB (right at the reserved end), fsync
  below     pwrite 4 KiB at 64 KiB (over A's published bytes), fsync
  inside    pwrite 4 KiB at 10 * 128 KiB + 4096 (inside A's unpublished range), fsync
  straddle  pwrite 256 KiB from 7.5 records (published into unpublished), fsync
  append    write() of 4 KiB on an O_APPEND descriptor, fsync
  extend    far, then ftruncate(4 MiB)
  shrink    ftruncate(256 KiB)
  nosync    as `far`, but A fsync()ed nothing (all 16 records unpublished)
  killb-X   cell X (far, inside, straddle) on a mount B of its own, which is SIGKILLed after its fsync() returned,
            before the fence: what reads back then was stored without B's help
`B_pread_own` = [length pread() returned, those bytes equal what B wrote there]; `under` likewise for a fresh mount.
Prints one `FACTS appender {json}` line per run and one `FACTS appender-cell` line per cell. Calls are listed as
[call, result, seconds].
"""
import argparse, collections, hashlib, json, os, re, subprocess, time

import lib
from k33_daemons import MGMT, Mount  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('--runs', type=int, default=3)
ap.add_argument('--cells', default='far,just,below,inside,straddle,append,extend,shrink,nosync')
a = ap.parse_args()
R = lib.CHUNK
MB = lib.MIB


def mgmt(c, *args):
    p = subprocess.run([str(MGMT), *args], env=c.env, capture_output=True, text=True, timeout=120)
    return p.returncode, (p.stdout + p.stderr).strip()


def blob(seed, n):
    return hashlib.shake_256(seed.encode()).digest(n).translate(bytes([1] + list(range(1, 256))))


def zero_runs(data):
    out = []
    for m in re.finditer(rb'\x00{512,}', data):
        out.append(list(m.span()))
    return out[:12]


with lib.cluster('appender', mounts=('b',)) as (work, c, m):
    B = m['b']
    seen_mounts = [0]

    def observe(name, ranges):
        """stat and read on a mount made now; ranges = [(label, offset, bytes)]"""
        seen_mounts[0] += 1
        C = Mount(c, 3, 'c%d' % seen_mounts[0])
        try:
            st, rc, s = lib.call(os.stat, C.path / name)
            if rc != 'OK':
                return dict(stat=rc, seconds=s)
            fd, rc, s = lib.call(os.open, C.path / name, os.O_RDONLY)
            if rc != 'OK':
                return dict(size=st.st_size, open=rc, seconds=s)
            data, err, t = bytearray(), None, time.monotonic()
            while True:
                b, rc, _ = lib.call(os.pread, fd, MB, len(data))
                if rc != 'OK':
                    err = rc
                    break
                if not b:
                    break
                data += b
            os.close(fd)
            out = dict(size=st.st_size, read_len=len(data), read_s=round(time.monotonic() - t, 3))
            if err:
                out['read_error'] = err
            out['present'] = {label: bytes(data[o:o + len(v)]) == v for label, o, v in ranges}
            # how much of each range lies under the size, and whether that part reads as written
            out['under'] = {label: [len(data[o:o + len(v)]), data[o:o + len(v)] == v[:len(data[o:o + len(v)])]]
                            for label, o, v in ranges}
            out['zero_runs'] = zero_runs(bytes(data))
            return out
        finally:
            C.close()

    for cell in a.cells.split(','):
        total = collections.Counter()
        for run in range(a.runs):
            name = '%s-%d' % (cell, run)
            A = Mount(c, 1, 'a-' + name)
            uuid = re.search(r'session uuid=([0-9a-f]{32})', A.text()).group(1)
            fda = os.open(A.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND, 0o644)
            adata = blob(name + 'A', 16 * R)
            for k in range(16):
                assert os.write(fda, adata[k * R:(k + 1) * R]) == R
                if k == 7 and cell != 'nosync':
                    os.fsync(fda)
            ino = os.fstat(fda).st_ino
            A.closing = True
            A.p.kill()
            A.p.wait()
            lib.call(os.close, fda)
            rec = dict(cell=cell, run=run, holders=mgmt(c, 'raft-append-holders', c.ep(1), str(ino))[1][-300:])
            calls = []
            synced = [] if cell == 'nosync' else [('A-synced', 0, adata[:8 * R])]

            def do(label, fn, *args):
                got, rc, s = lib.call(fn, *args)
                calls.append([label, rc if not isinstance(got, int) or rc != 'OK' else 'OK %d' % got, s])
                return got, rc

            shape = cell.replace('killb-', '')
            Bm = Mount(c, 2, 'b-' + name) if cell != shape else B
            bfd, rc, s = lib.call(os.open, Bm.path / name, os.O_RDWR | (os.O_APPEND if cell == 'append' else 0))
            calls.append(['B open', rc, s])
            bdata = blob(name + 'B', 2 * R)
            plan = dict(far=(3 * MB - R, R), nosync=(3 * MB - R, R), extend=(3 * MB - R, R), just=(2 * MB, R),
                        below=(R // 2, 4096), inside=(10 * R + 4096, 4096), straddle=(7 * R + R // 2, 2 * R),
                        append=(None, 4096)).get(shape)
            bwrote = None
            if plan:
                off, n = plan
                if off is None:
                    got, wrc = do('B write(O_APPEND) %d' % n, os.write, bfd, bdata[:n])
                else:
                    got, wrc = do('B pwrite %d@%d' % (n, off), os.pwrite, bfd, bdata[:n], off)
                _, src = do('B fsync', os.fsync, bfd)
                if wrc == 'OK' and src == 'OK':
                    bwrote = (off, bdata[:n])
                    got, _ = do('B fstat size', lambda: os.fstat(bfd).st_size)
                    if off is not None:
                        def own():
                            b = os.pread(bfd, n, off)
                            rec['B_pread_own'] = [len(b), b == bdata[:len(b)]]
                            return int(b == bdata[:n])
                        got, _ = do('B pread own', own)
            if bwrote and bwrote[0] is not None:
                off = bwrote[0]
                synced.append(('B-synced', off, bwrote[1]))
                # A's synced bytes under B's overwrite are B's now
                synced = [('A-synced-rest', 0, adata[:min(off, 8 * R)])] + synced[1:] \
                    if shape in ('below', 'straddle') else synced
            if cell == 'extend':
                do('B ftruncate(4 MiB)', os.ftruncate, bfd, 4 * MB)
            if cell == 'shrink':
                do('B ftruncate(256 KiB)', os.ftruncate, bfd, 2 * R)
            if Bm is B:
                do('B close', os.close, bfd)
            else:
                Bm.closing = True
                Bm.p.kill()
                Bm.p.wait()
                lib.call(os.close, bfd)
                Bm.close()
            rec['before_fence_calls'] = calls
            rec['C_before_fence'] = observe(name, synced)
            q = mgmt(c, 'raft-append-holders', c.ep(1), str(ino))[1]
            held = re.search(r'holder uuid=([0-9a-f]{32})', q)
            rec['holder_is_A'] = bool(held) and held.group(1) == uuid
            f_rc, f_out = mgmt(c, 'raft-session', c.ep(1), 'fence', held.group(1) if held else uuid)
            rec['fence'] = [f_rc, f_out[-200:]]
            rec['C_after_fence'] = observe(name, synced)
            after = []
            if cell in ('extend', 'shrink'):
                bfd = os.open(B.path / name, os.O_RDWR)
                size = 4 * MB if cell == 'extend' else 2 * R
                _, rc, s = lib.call(os.ftruncate, bfd, size)
                after.append(['B ftruncate(%d)' % size, rc, s])
                lib.call(os.close, bfd)
                if cell == 'shrink' and rc == 'OK':
                    synced = [('A-synced-below-cut', 0, adata[:2 * R])]
                rec['C_after_retry'] = observe(name, synced)
            rec['after_fence_calls'] = after
            final = rec.get('C_after_retry', rec['C_after_fence'])
            total['runs'] += 1
            for k, v in final.get('present', {}).items():
                total['%s_%s' % (k, 'present' if v else 'MISSING')] += 1
            if bwrote and bwrote[0] is None:
                total['B_append_acked'] += 1
            for label, rc, _ in calls:
                total['%s -> %s' % (re.sub(r' \d+(@\d+)?$', '', label), rc)] += 1
            total['final_size_%s' % final.get('size')] += 1
            A.close()
            print('FACTS appender ' + json.dumps(rec), flush=True)
        print('FACTS appender-cell ' + json.dumps(dict(cell=cell, **total)), flush=True)
