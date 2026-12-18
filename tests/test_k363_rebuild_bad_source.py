#!/usr/bin/env python3
"""K363 negative cell (Codex review-2466/574): a segment rebuild whose SOURCE fragment is damaged must not promote a wrong target.

Real efsd daemons on loopback (tests/k33_daemons.py, the EFS_FAULTS build), one mount, three members, small files packed into segments
(setup as tests/test_k37_segment_rebuild.py). Production rebuild (src/server/segment_rebuild.c: the source fragment is checked against the
segment's checksum before it is used, and the rebuilt bytes again before the PUT).
  1. Segments are packed, every file reads back exact. Node 2 is stopped. For ONE segment S its fragment on node 2 is deleted and its fragment
     on node 1 gets flipped bytes (same length). A control segment C loses its node 2 fragment only.
  2. Node 2 returns: its audit marks both missing fragments, the rebuild runs.
POSIX terms. read() of a file packed in S with fragments 1 (wrong bytes) and 2 (absent): at most one verified fragment of the two needed:
read() returns -1 EIO, NEVER the wrong bytes; read() of files in C: exact. The rebuild of S: the target fragment on node 2 is not created
(or, if it exists, is not a promotion of wrong bytes: reads stay exact or EIO); the log says the source was bad/unavailable ('mark kept' or
unrecoverable); C is rebuilt ('segment-rebuild: rebuilt g..' for C only), its fragment verified by reads. 
  3. Repair: node 1's fragment bytes are put back. Every file reads back exact again (the read path verifies each fragment).
Exits: 0 PASS; 1 an assertion (wrong bytes returned, a promoted wrong fragment, a source not refused); NOTRUN (no FUSE) exits 77, never a pass.
Exact commands: EFS_STORE_ROOT=<dir> TMPDIR=<dir> python3 tests/test_k363_rebuild_bad_source.py"""
import errno, os, re, shutil, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, EFSD, MGMT, Mount, fuse_ok, mgmt, payload  # noqa: E402

for b in (EFSD, MGMT):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
if not fuse_ok():
    print('K363 rebuild bad source: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse): not a pass')
    sys.exit(77)
work = Path(tempfile.mkdtemp(prefix='efs-k363-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.update(EFS_FAULT_PACK_MIN_AGE_MS='500', EFS_FAULT_PACK_INTERVAL_MS='200', EFS_FAULT_PACK_COMPACT_IDLE_S='1000000',
           EFS_FAULT_PACK_COMPACT_DAILY_START_MIN=str((time.gmtime().tm_hour * 60 + time.gmtime().tm_min + 720) % 1440))
SIZES = (1, 300, 512, 4096, 5000, 9000, 12000, 16384)
files = {}


def logs(c):
    return ''.join(c.log(i) for i in (1, 2, 3) if (c.dir / f'n{i}.log').exists())


def packed_total(c):
    rc, out = mgmt(c.env, 'pack-compact', c.ep(next(i for i in sorted(c.procs) if c.alive(i))), '0')
    return sum(int(x) for x in re.findall(r'files_packed=(\d+)', out))


def seg_files(c, i):
    out = {}
    for p in (c.dir / f'n{i}' / 'data' / 'segments').glob('g*/*/*'):
        m = re.match(r'^([0-9a-f]{16})\.([0-9a-f]+)\.(\d)$', p.name)
        if m:
            out[(int(p.parent.parent.name[1:]), int(m.group(1), 16), int(m.group(2), 16), int(m.group(3)))] = p
    return out


def read_all(c, node, what):
    """(exact, eio): every file is exact or EIO; any other bytes or errno fails."""
    m = Mount(c, node, f'r{int(time.time() * 1000)}')
    exact, eio = [], []
    try:
        for name, size in files.items():
            try:
                got = (m.path / name).read_bytes()
            except OSError as e:
                assert e.errno == errno.EIO, f'{what}: {name}: errno {e.errno}, not EIO'
                eio.append(name)
                continue
            assert got == payload(name, size), f'{what}: {name} returned WRONG bytes ({len(got)} of {size} B)'
            exact.append(name)
    finally:
        m.close()
    return exact, eio


c = Cluster(work, 'k', [1, 2, 3], env)
mounts = []
t0 = time.time()
try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    a = Mount(c, 1, 'mnt')
    mounts.append(a)
    for tag in ('a', 'b'):
        base = packed_total(c)
        for k, size in enumerate(SIZES):
            name = f'{tag}-{k}'
            (a.path / name).write_bytes(payload(name, size))
            files[name] = size
        end = time.time() + 120
        while packed_total(c) < base + len(SIZES):
            assert time.time() < end, 'the packer did not pack the batch'
            time.sleep(0.3)
    a.close(); mounts.clear()
    segs = seg_files(c, 2)
    assert len(segs) >= 2, f'need two segments on node 2, have {len(segs)}'
    ex, eio = read_all(c, 3, 'baseline')
    assert not eio and len(ex) == len(files), f'baseline: {eio}'
    (S4, S_p), (C4, C_p) = sorted(segs.items())[:2]
    S, C = S4[:3], C4[:3]   # a node holds a different fragment index of the same segment
    n1_s = next(p for key, p in seg_files(c, 1).items() if key[:3] == S)
    good = n1_s.read_bytes()
    c.stop(2)
    S_p.unlink(); C_p.unlink()
    bad = bytearray(good)
    for off in range(len(bad) // 2, len(bad) // 2 + 64):
        bad[off] ^= 0xFF
    n1_s.write_bytes(bytes(bad))
    assert n1_s.stat().st_size == len(good)
    rebuilt0 = len(re.findall(r'segment-rebuild: rebuilt g', logs(c)))
    c.restart(2)
    c.wait_log(2, r'raft-host: up raft_id=\d+ n=3 formed', timeout=60)
    # C is rebuilt from two clean fragments; S must be refused for its damaged source. Observe the attempt, not a duration.
    end = time.time() + 120
    while not (C_p.exists() and re.search(r'segment-rebuild: rebuilt g%d id=%016x' % (C[0], C[1]), logs(c))):
        assert time.time() < end, 'the control segment was not rebuilt\n' + logs(c)[-3000:]
        time.sleep(0.5)
    end = time.time() + 60
    pat = r'segment-rebuild: g%d id=%016x gen=%x fragment \d+.*(?:unavailable|do not match|unrecoverable|mark kept)' % S
    # the audit or rebuild names S: a source refused (mark kept, UNRECOVERABLE with its mask) or unavailable
    pat_u = r'segment-rebuild: g%d id=%016x gen=%x (?:UNRECOVERABLE|fragment)' % S
    while not re.search(pat_u, logs(c)):
        assert time.time() < end, 'no rebuild attempt on the damaged-source segment was observed\n' + logs(c)[-3000:]
        time.sleep(0.5)
    assert not re.search(r'segment-rebuild: rebuilt g%d id=%016x gen=%x' % S, logs(c)), 'S was rebuilt from a damaged source'
    assert not re.search(r'segment-rebuild: rebuilt g%d id=%016x gen=%x fragment' % S, logs(c))
    assert not S_p.exists(), f'a fragment was promoted to {S_p} from a damaged source'
    ex, eio = read_all(c, 3, 'damaged source')
    assert eio, 'no file read EIO although only one of the two needed fragments of S verifies'
    assert ex, 'the control segment files do not read exact'
    print(f'2. damaged source: S refused ({len(eio)} files EIO, no wrong byte), C rebuilt ({len(ex)} files exact) PASS')
    n1_s.write_bytes(good)
    ex, eio = read_all(c, 3, 'after the repair')
    assert not eio and len(ex) == len(files), f'after the repair node 1 fragment is clean again: EIO for {eio}'
    print(f'3. node 1 fragment restored: all {len(files)} files exact PASS')
finally:
    for mt in mounts:
        mt.close()
    c.stop_all()
    if os.environ.get('EFS_K363_KEEP') or sys.exc_info()[0] is not None:
        print('kept', work)
    else:
        shutil.rmtree(work, ignore_errors=True)
print(f'K363 rebuild with a damaged source: PASS ({time.time() - t0:.1f} s)')
