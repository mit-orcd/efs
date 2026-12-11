#!/usr/bin/env python3
"""K335 mounted: the leader ends between a truncate's decision and its RESOLVE, so the lane locks stay behind.

Three members on loopback, TCP, member 3 leading both metadata groups; mounts A (writes), B (truncates), C (reads).
No RESOLVE hold. B's one ftruncate() must return 0 (never EBUSY) and, after B extends the file again, C reads A's bytes
below the cut and zeros above it.
  decided    member 3 refuses B's first attempt (EFS_FAULT_TRUNCATE_BEFORE_FILE), records ABORT and ends before the
             RESOLVE: the next attempt finds locks that have a verdict.
  undecided  member 3 ends with the locks taken and nothing decided; the others run with EFS_FAULT_TRUNC_NO_OWN, so a
             repeat cannot end them as its own and only the recovery pass can.

Run from the root of a built tree (make, make tests/faults/efsd):
  EFS_STORE_ROOT=<dir> TMPDIR=<dir under /data1/efs/mounts> python3 scripts/evidence/k335/leader_stop.py decided|undecided
"""
import errno, os, re, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons as k  # noqa: E402

MODE = sys.argv[1]
assert MODE in ('decided', 'undecided'), MODE
SIZE, CUT = 8 << 20, 1000000

work = Path(tempfile.mkdtemp(prefix='k335-'))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
gate = work / 'refuse'
if MODE == 'decided':
    dies = {'EFS_FAULT_MEMBER_EXIT': 'truncate-decided', 'EFS_FAULT_TRUNCATE_BEFORE_FILE': str(gate)}
    stays = {}
else:
    dies, stays = {'EFS_FAULT_MEMBER_EXIT': 'truncate-pinned'}, {'EFS_FAULT_TRUNC_NO_OWN': '1'}
c = k.Cluster(work, 'c', (1, 2, 3), env)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, extra_env=dies if i == 3 else stays)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    placed = k.place_leaders(c, 3, (0, 2))
    a, b, third = k.Mount(c, 1, 'a'), k.Mount(c, 2, 'b'), k.Mount(c, 1, 'c')
    old = os.urandom(SIZE)  # 64 chunks: lanes in both groups
    (a.path / 'f').write_bytes(old)
    fd = os.open(b.path / 'f', os.O_RDWR)
    gate.write_text('')
    c.expect_exit(3)
    t0 = time.monotonic()
    try:
        os.ftruncate(fd, CUT)
        got = '0'
    except OSError as e:
        got = errno.errorcode[e.errno]
    took = time.monotonic() - t0
    rc = c.procs[3].wait(timeout=30)
    c.procs.pop(3)
    status = k.mgmt(c.env, 'status', c.ep(1))[1]
    after = {int(g): int(n) for n, rest in re.findall(r'^\s+node (\d+): leads (.*)$', status, re.M)
             for g in re.findall(r'group (\d+) \(term', rest)}
    logs = c.last_run(1) + c.last_run(2)
    by = {n: len(re.findall(p, logs)) for n, p in (('lock-finish', r'truncate-lock-finish '),
                                                   ('recover', r'txn-recover shard=\d+ coord'),
                                                   ('sweep', r'txn-sweep '))}
    print(f'{MODE}: leaders before {placed} after {after}, member 3 ended with status {rc}; ftruncate() -> {got} after {took:.2f} s; '
          f'survivors\' log lines {by}', flush=True)
    if got != '0':  # which request gave up, and what the survivors answered
        print(f'  size on B after the failure: {os.fstat(fd).st_size} (was {SIZE}, cut {CUT})')
        for ln in [x for x in b.text().splitlines() if 'inode-rpc:' in x or 'delegation' in x][-12:]:
            print('  B ' + ln)
        for ln in [x for x in logs.splitlines() if re.search(r'truncate |txn-recover|txn-sweep', x)][-12:]:
            print('  member ' + ln)
    assert rc == 86, f'member 3 did not end at the stop point: {rc}'
    assert got == '0', f'ftruncate() -> {got}'
    assert os.fstat(fd).st_size == CUT, os.fstat(fd).st_size
    os.ftruncate(fd, SIZE)
    os.close(fd)
    seen = (third.path / 'f').read_bytes()
    assert len(seen) == SIZE, len(seen)
    assert seen[:CUT] == old[:CUT], 'below the cut C reads other bytes'
    assert seen[CUT:] == bytes(SIZE - CUT), 'beyond the cut C reads nonzero bytes'
    print(f'ok {MODE}: C reads the old bytes below the cut and zeros above it', flush=True)
finally:
    c.stop_all()
