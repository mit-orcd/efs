#!/usr/bin/env python3
"""fsync() of a small file B while another thread fsync()s a 64-chunk file A. Evidence, not a gate test.

Question (clientflush piece 3): close()/fsync() hold the append lock append_mu(ino), one of 64
efs_qlocks picked by efs_ino_lock_slot(ino, 64), across the file's PUTs and REPORT. How much
longer does fsync(B) take when B's inode falls in A's slot (same) than when it does not (diff)?
same - diff is all a per-inode append lock could save, and only for colliding pairs (1 in 64).

Three members (./efsd of this tree, TCP), both Raft groups led by node 1, one mount on node 1.
FILES files are created; st_ino is the EFS inode, and the slot is computed here exactly as
include/efs/common.h efs_ino_lock_slot does. A, B_same (A's slot) and B_diff (another slot) are
picked, SETS times from distinct slots. Each round, per set, cases same and diff (order
alternates per round):
  B is rewritten with B_CHUNKS whole chunks, A with A_CHUNKS whole chunks (pwrite, no fsync);
  a thread calls fsync(A); once its fsync() has started (DELAY_MS after the thread's start
  stamp) the main thread calls fsync(B). Kept: fsync(B) time, fsync(A) time, whether A's fsync
  was still running when B's started and ended.
  and alone_same, alone_diff: the same B rewritten and fsync()ed with no A, the floor.
Prints the median/min/max of fsync(B) per case and set over ROUNDS rounds and the gaps.
fsync() holds the append lock for the flush and REPORT only; its COMMIT
(efs_client_data_commit) runs after the release, so A may return after B.

Usage: TMPDIR=<run dir> python3 scripts/evidence/clientflush/fsync_slot_pair.py [ROUNDS]
       [--a-chunks=N] [--sets=N] [--keep]   (defaults 20, 64, 1; --keep keeps the mount log)
"""
import json
import os
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as k  # noqa: E402

CS = 128 * 1024
ARG = dict(a.split('=', 1) for a in sys.argv[1:] if '=' in a)
A_CHUNKS = int(ARG.get('--a-chunks', 64))
SETS = int(ARG.get('--sets', 1))
B_CHUNKS = 3
FILES = 400
DELAY_MS = 20
ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 20
KEEP = '--keep' in sys.argv
M64 = (1 << 64) - 1


def slot(ino, slots=64):
    """include/efs/common.h efs_ino_lock_slot."""
    ino ^= ino >> 33
    ino = (ino * 0xff51afd7ed558ccd) & M64
    ino ^= ino >> 33
    ino = (ino * 0xc4ceb9fe1a85ec53) & M64
    ino ^= ino >> 33
    return ino % slots


# values printed by the C efs_ino_lock_slot (cc -Iinclude) on Dec 4
assert [slot(v) for v in (1, 4097, 4098, 123456789, (1 << 40) + 7)] == [44, 40, 62, 6, 62]

k.EFSD = ROOT / 'efsd'
env = {key: v for key, v in os.environ.items() if not key.startswith('EFS_')}
env['EFS_TRANSPORT'] = 'tcp'
work = Path(tempfile.mkdtemp(prefix='efs-cf-fsp-', dir=os.environ.get('TMPDIR')))
c = k.Cluster(work, 'c', [1, 2, 3], env)
ok = False
t_start = time.monotonic()


def alarm(signum, frame):
    raise TimeoutError('run did not end in time')


def phase(what):
    print('phase %s t=%.1f' % (what, time.monotonic() - t_start), flush=True)


signal.signal(signal.SIGALRM, alarm)
signal.alarm(120 + ROUNDS * 60)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='4G')
    c.wait_voters((1, 2, 3), lambda n, v: k.voters_ok(n, v, 3))
    k.place_leaders(c, 1, groups=(0, 2), timeout=30)
    m = k.Mount(c, 1, 'load')
    phase('mounted')
    d = m.path / 'd'
    d.mkdir()
    inos = {}
    for n in range(FILES):
        p = d / ('f%d' % n)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        inos[p] = os.fstat(fd).st_ino
        os.close(fd)
    by_slot = {}
    for p, ino in inos.items():
        by_slot.setdefault(slot(ino), []).append(p)
    pair_slots = [s for s, ps in sorted(by_slot.items()) if len(ps) >= 2]
    sets, used = [], set()
    for sa in pair_slots[:SETS]:
        a, b_same = by_slot[sa][:2]
        b_diff = next(p for p in inos if slot(inos[p]) not in pair_slots[:SETS] and p not in used)
        used.add(b_diff)
        sets.append({'a': a, 'same': b_same, 'diff': b_diff})
    assert len(sets) == SETS, 'fewer colliding slots than --sets'
    picks = [{k2: (inos[p], slot(inos[p])) for k2, p in st.items()} for st in sets]
    print('picks %s slots_used=%d' % (json.dumps(picks), len(by_slot)), flush=True)
    phase('created')
    a_data = os.urandom(A_CHUNKS * CS)
    b_data = os.urandom(B_CHUNKS * CS)
    fds = [{k2: os.open(p, os.O_WRONLY) for k2, p in st.items()} for st in sets]
    rows = []

    def one(si, case, r):
        bfd = fds[si]['same' if case.endswith('same') else 'diff']
        afd = fds[si]['a']
        os.pwrite(bfd, b_data, 0)
        if case.startswith('alone'):
            b0 = time.monotonic()
            os.fsync(bfd)
            rows.append({'set': si, 'round': r, 'case': case, 'b_ms': round((time.monotonic() - b0) * 1000, 2)})
            print('row %s' % json.dumps(rows[-1]), flush=True)
            return
        os.pwrite(afd, a_data, 0)
        ta = {}

        def fa():
            ta['t0'] = time.monotonic()
            os.fsync(afd)
            ta['t1'] = time.monotonic()

        th = threading.Thread(target=fa)
        th.start()
        while 't0' not in ta:
            time.sleep(0.001)
        while time.monotonic() < ta['t0'] + DELAY_MS / 1000.0:
            time.sleep(0.001)
        b0 = time.monotonic()
        os.fsync(bfd)
        b1 = time.monotonic()
        th.join()
        rows.append({'set': si, 'round': r, 'case': case, 'b_ms': round((b1 - b0) * 1000, 2),
                     'a_ms': round((ta['t1'] - ta['t0']) * 1000, 2),
                     'a_running_at_b_start': ta['t1'] > b0, 'a_ended_before_b': ta['t1'] <= b1})
        print('row %s' % json.dumps(rows[-1]), flush=True)

    CASES = ('same', 'diff', 'alone_same', 'alone_diff')
    for r in range(ROUNDS):
        for si in range(SETS):
            for case in (CASES if r % 2 == 0 else CASES[::-1]):
                one(si, case, r)
    for f in fds:
        for fd in f.values():
            os.close(fd)
    phase('rounds')
    signal.alarm(0)
    res = {'rounds': ROUNDS, 'sets': SETS, 'a_chunks': A_CHUNKS, 'b_chunks': B_CHUNKS, 'delay_ms': DELAY_MS,
           'picks': picks}

    def summary(sel):
        out = {}
        for case in CASES:
            got = [x for x in rows if x['case'] == case and sel(x)]
            b = [x['b_ms'] for x in got]
            out[case] = {'b_median_ms': round(statistics.median(b), 2), 'b_min_ms': min(b), 'b_max_ms': max(b)}
            if not case.startswith('alone'):
                out[case]['a_median_ms'] = round(statistics.median(x['a_ms'] for x in got), 2)
                out[case]['a_ended_before_b'] = sum(x['a_ended_before_b'] for x in got)
        out['gap_median_ms'] = round(out['same']['b_median_ms'] - out['diff']['b_median_ms'], 2)
        return out
    res['per_set'] = [summary(lambda x, si=si: x['set'] == si) for si in range(SETS)]
    res['all'] = summary(lambda x: True)
    print('result %s' % json.dumps(res), flush=True)
    (work / 'result.json').write_text(json.dumps({'res': res, 'rows': rows}, indent=1))
    ok = True
finally:
    c.stop_all()
    if ok and not KEEP:
        subprocess.run([str(Path.home() / 'bin/edelete'), '--force', '--delete', str(work)], capture_output=True)
    else:
        print('kept %s' % work, file=sys.stderr)
sys.exit(0 if ok else 1)
