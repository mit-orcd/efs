#!/usr/bin/env python3
"""R6 K379 cell: after ftruncate() the dropped data's space returns to statfs() within a measured time, also when the
inode group's leader is a member that does not host both metadata groups (4 and 6 members).

Loopback members (tests/k33_daemons.py, the EFS_FAULTS build), one mount A through node 1. POSIX terms and steps:
  1. The leaders are placed and read back: arm `bad` puts the group 0 leader on node 1 and the group 2 leader on node 4
     (each hosts only one of the two groups); arm `control` puts both leaders on node 2 (hosts both). Identity asserts:
     the placement read from `efs-mgmt status` equals the one asked for, on the same run before and after the truncate.
  2. A 16 MiB file is written and fsync()ed. Its st_ino is recorded (the inode whose group the truncate pass serves).
  3. statvfs() f_bfree is read after the fsync (free_written). ftruncate(fd, 0) and fsync() return, and the time is
     taken from the ftruncate() return.
  4. statvfs() is polled (no fixed sleep) until f_bfree has grown by at least 90 % of the file size. The measured seconds
     are printed. A timeout of TRUNC_WAIT_S (multiplied by the host's slowness factor) is FAIL.
  5. The file reads back as size 0 through A, and the inode number and the placement are unchanged.
Verdict: PASS when space returns within TRUNC_WAIT_S in the arm and the identity asserts hold; FAIL otherwise, naming the
step. Exit 0 pass, 1 fail, 77 NOTRUN (no FUSE, or the placement could not be set).
Run: EFS_STORE_ROOT=<run dir> python3 tests/test_r6_k379_space_returns.py --members 4 --arm bad
The bound TRUNC_WAIT_S is a stated limit chosen for this cell (not measured): it is printed next to each measurement so a
reader can judge it against the control arm."""
import argparse, hashlib, os, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

FILE_BYTES = 16 * 1024 * 1024
TRUNC_WAIT_S = 120 * k.SLOW        # stated limit, not a measurement (see docstring)


def payload(size):
    chunks, n, total = [], 0, 0
    while total < size:
        d = hashlib.sha256(f'r6-k379:{n}'.encode()).digest()
        chunks.append(d); total += len(d); n += 1
    return b''.join(chunks)[:size]


def free_bytes(path):
    st = os.statvfs(path)
    return st.f_bfree * st.f_frsize


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--members', type=int, choices=(4, 6), required=True)
    ap.add_argument('--arm', choices=('bad', 'control'), required=True)
    ap.add_argument('--wait-s', type=float, default=TRUNC_WAIT_S,
                    help='stated limit in seconds for step 4 (default: TRUNC_WAIT_S)')
    args = ap.parse_args()
    wait_s = args.wait_s * k.SLOW
    tag = f'K379 {args.members} members, arm {args.arm}'
    if not k.fuse_ok():
        print(f'{tag}: NOTRUN (no FUSE)'); return 77
    work = Path(tempfile.mkdtemp(prefix='efs-r6-k379-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_') and not x.startswith('EFS_TEST_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    ids = tuple(range(1, args.members + 1))
    c = k.Cluster(work, 'c', ids, env)
    bad, notes, mounts = [], [], []
    try:
        c.start(1)
        for i in ids[1:]:
            c.start(i, join=1)
        for i in ids:
            c.wait_log(i, rf'raft-host: formed: {args.members} members')
        a = k.Mount(c, 1, 'a'); mounts.append(a)

        # 1. leaders placed, and read back
        want = {0: 1, 2: 4} if args.arm == 'bad' else {0: 2, 2: 2}
        if args.arm == 'bad':
            k.place_leaders(c, 1, groups=(0,))
            k.place_leaders(c, 4, groups=(2,))
        else:
            k.place_leaders(c, 2, groups=(0, 2))
        got = c.leader_placement(1)
        if got.get(0) != c.node_id(want[0]) or got.get(2) != c.node_id(want[2]):
            bad.append(f'1. leaders not placed as asked: wanted {want}, read {got}')
        print(f'1. leaders (group: node id): {got}', flush=True)

        # 2. write and fsync
        data = payload(FILE_BYTES)
        path = a.path / 'r6-k379.dat'
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_TRUNC, 0o644)
        try:
            os.write(fd, data)
            os.fsync(fd)
            ino = os.fstat(fd).st_ino
            free_written = free_bytes(a.path)
        finally:
            os.close(fd)
        print(f'2. wrote {FILE_BYTES} bytes, st_ino={ino} (parity {"odd" if ino % 2 else "even"}), '
              f'free after write {free_written}', flush=True)

        # 3. truncate; the time starts at the ftruncate() return
        fd = os.open(path, os.O_RDWR)
        try:
            os.ftruncate(fd, 0)
            t0 = time.monotonic()
            os.fsync(fd)
        finally:
            os.close(fd)
        # 4. poll statvfs (no fixed sleep) until the dropped data's space is back
        target = free_written + int(0.9 * FILE_BYTES)
        seen = free_bytes(a.path)
        end = t0 + wait_s
        while seen < target and time.monotonic() < end:
            time.sleep(0.2)
            seen = free_bytes(a.path)
        took = time.monotonic() - t0
        if seen < target:
            bad.append(f'4. space did not return within {wait_s:.0f} s: free {seen}, wanted >= {target}')
        print(f'4. statvfs f_bfree back to {seen} after {took:.2f} s (stated limit {wait_s:.0f} s, {args.arm} arm)',
              flush=True)

        # 5. identity: the same inode, size 0 through A, placement unchanged
        if os.stat(path).st_ino != ino:
            bad.append('5. inode number changed across the truncate')
        if os.stat(path).st_size != 0 or path.read_bytes() != b'':
            bad.append('5. file does not read back as size 0 through A')
        after = c.leader_placement(1)
        if after != got:
            bad.append(f'5. placement changed during the run: {got} -> {after}; arm invalid')
    finally:
        for m in mounts:
            m.close()
        c.stop_all()
    for n in notes:
        print('note: ' + n, flush=True)
    if bad:
        print(f'{tag}: FAIL: ' + '; '.join(bad), flush=True)
        return 1
    print(f'{tag}: PASS', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
