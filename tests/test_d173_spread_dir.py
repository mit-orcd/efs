"""D173: a directory that spreads over shards works (create, readdir, rename, unlink, rmdir), on a metadata-only
cluster and, with --full, on an ordinary three-member one.

Three members of the fault build with EFS_FAULT_DIR_SPREAD_MIN=4, driven by efs-mgmt. No mount.
Past the spread the dentry mutations stamp a directory lane (kind 70) in each group.
Found by the D178 fill: the create past 65,536 entries returned EIO.
"""
import argparse
import os, re, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402
from test_d173_cycle import BINARIES, GROUPS, check_binary, free_endpoints, not_run  # noqa: E402

FILES = 24  # enough names that dentry lanes fall in both Raft groups


def call(c, cmd, *args):
    until = time.monotonic() + 10
    repeats = 0
    while True:
        rc, out = k.mgmt(c.env, cmd, c.ep(1), *map(str, args))
        m = re.search(r'status=(\d+)', out)
        # BUSY asks for the call again; efs-mgmt does not, the client's RPC loop does
        if not m or m.group(1) != '5' or time.monotonic() > until:
            break
        repeats += 1
        time.sleep(0.05)
    if repeats:
        print('D173 %s answered BUSY %d times' % (cmd, repeats), flush=True)
    return (int(m.group(1)) if m else 'rc %d: %s' % (rc, out.strip()[-200:])), out


def prove_spread(c, ino):
    # The directory-lane key holds the inode in bytes 3..10. A plain
    # directory can pass every namespace check without crossing the threshold.
    seen = set()
    for g in GROUPS:
        result = k.kv_digest(c, 1, g, kind=70)
        assert result and not result['more'], result
        for key_hex, _ in result['listed']:
            key = bytes.fromhex(key_hex)
            if len(key) == 20 and key[2] == 70 and int.from_bytes(key[3:11], 'big') == ino:
                seen.add(g)
    assert seen == set(GROUPS), ('kind 70 missing for directory', ino, seen)
    print('D173 spread dir: kind 70 confirmed in groups 0 and 2 for inode', ino, flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--full', action='store_true', help='start ordinary storage members')
    ap.add_argument('--binary', choices=BINARIES, default='tests/faults/efsd')
    ap.add_argument('--base', type=int, help='confine the three listeners to BASE..BASE+2')
    args = ap.parse_args()
    full = args.full
    if not args.binary.startswith('tests/faults/'):
        not_run('spread requires the fault build for EFS_FAULT_DIR_SPREAD_MIN')
    k.EFSD = check_binary(args.binary, full)
    if args.base is not None:
        free_endpoints(args.base)
        # Keep the k33 harness port claims, including while a joiner starts.
        k.LOW, k.HIGH = args.base, args.base + 2
        k.PORTS = iter(range(k.LOW, k.HIGH + 1))
    work = Path(tempfile.mkdtemp(prefix='efs-d173s-', dir=k.store_root()))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_DIR_SPREAD_MIN='4', TMPDIR=str(work))
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    print("retained fixture", work, flush=True)
    try:
        for i in (1, 2, 3):
            meta = {} if full else dict(quota=None, args=('--metadata-only',))
            c.start(i, join=None if i == 1 else 1, **meta)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)   # mkfs needs the group's leader at the node it dials
        rc, out = k.mgmt(c.env, 'mkfs', c.ep(1))
        assert rc == 0, out
        st, out = call(c, 'raft-create', 1, 'd', '040700')
        assert st == 0, out
        d = int(re.search(r' ino=(\d+)', out).group(1))
        bad = []   # (command, name, status)
        def step(cmd, *args):
            st, out = call(c, cmd, *args)
            if st != 0:
                bad.append((cmd, args[3 if cmd == 'raft-rename' else 1 if len(args) > 1 else 0], st))   # a rename: the name it was to make
            return out
        step('raft-create', 1, 'outside', '0100600')
        names = ['f%02d' % j for j in range(FILES)]
        for n in names:
            step('raft-create', d, n, '0100600')
        out = step('raft-create', d, 'sub', '040700')
        # renames within the spread directory, out of it and into it
        step('raft-rename', d, names[-1], d, 'within')
        step('raft-rename', d, names[-2], 1, 'movedout')
        step('raft-rename', 1, 'outside', d, 'movedin')
        kept = names[:-2] + ['within', 'movedin']
        seen, after = set(), ()
        for _ in range(FILES * 4):
            out = step('raft-readdir', d, *after)
            m = re.search(r'count=(\d+) src=(\d+) done=(\d+) cookie=(\S*) names=(.*)', out)
            assert m, out
            page = m[5].split(',') if m[5] else []
            assert len(page) == int(m[1]) == len(set(page)) and not seen.intersection(page), out
            seen.update(page)
            if m.group(3) == '1':
                break
            after = (m.group(2), m.group(4))
        else:
            raise AssertionError('readdir never ended')
        assert not seen.difference(kept + ['sub']), seen
        prove_spread(c, d)
        missing = sorted(set(kept + ['sub']) - seen)
        # a name that was created (status 0) and is not listed is a defect of its own
        failed = {name for _, name, _ in bad}
        unlisted = [n for n in missing if n not in failed]
        print('D173 spread dir: create failed %s; missing from readdir %s; missing although its create or rename '
              'returned 0 %s' % (sorted(n for cmd, n, _ in bad if cmd == 'raft-create'), missing, unlisted), flush=True)
        # POSIX: a name made, removed or renamed in a directory moves its mtime and ctime
        def stamps():
            m = re.search(r' mtime=(\d+) mtime_ns=(\d+) ctime=(\d+) ctime_ns=(\d+)', step('raft-getattr', d))
            return int(m[1]) * 10**9 + int(m[2]), int(m[3]) * 10**9 + int(m[4])
        stale, prev = [], stamps()
        for label, args in (('create', ('raft-create', d, 't1', '0100600')),
                            ('unlink', ('raft-unlink', d, 't1')),
                            ('rename', ('raft-rename', d, 'within', d, 'within2')),
                            ('mkdir', ('raft-create', d, 'sub2', '040700'))):
            step(*args)
            now = stamps()
            print('D173 spread dir: %s: mtime %d -> %d, ctime %d -> %d' % (label, prev[0], now[0], prev[1], now[1]),
                  flush=True)
            if not (now[0] > prev[0] and now[1] > prev[1]):
                stale.append(label)
            prev = now
        print('D173 spread dir: times left still by %s' % stale, flush=True)
        kept[kept.index('within')] = 'within2'
        # the directory's times are reduced over its lanes: a reader that misses them answers the row's, silently
        def mtime():
            return int(re.search(r' mtime=(\d+)', step('raft-getattr', d) or ' mtime=0').group(1))
        times = []
        step('raft-setattr', d, 32, 0, 500)   # EFS_SETATTR_ATIME alone: the one directory change that is not a transaction
        step('raft-setattr', d, 16, 1000)   # EFS_SETATTR_MTIME
        times.append(mtime())
        assert times[0] == 1000, ('K553: mtime rejected after a transaction created a directory lane', bad, times)
        step('raft-create', d, 'late', '0100600')
        times.append(mtime())
        step('raft-setattr', d, 16, 2000)
        times.append(mtime())
        times_ok = times[0] == 1000 and times[1] > 1000 and times[2] == 2000
        print('D173 spread dir: mtime after utimens 1000, then a create, then utimens 2000: %s %s'
              % (times, 'ok' if times_ok else 'WRONG'), flush=True)
        kept.append('late')
        for n in kept:
            step('raft-unlink', d, n)
        step('raft-unlink', 1, 'movedout')
        step('raft-rmdir', d, 'sub')
        step('raft-rmdir', d, 'sub2')
        step('raft-rmdir', 1, 'd')
        refused = sum(len(re.findall(r'rc=-39\b', c.log(i))) for i in (1, 2, 3))
        print('D173 spread dir (%s): %d calls failed %s; %d names missing from readdir; %d METADATA_ONLY log lines'
              % ('full' if full else 'metadata-only', len(bad), bad, len(missing), refused), flush=True)
        assert not unlisted, 'created and not listed: %s' % unlisted
        assert not stale, 'directory times left still by %s' % stale
        assert not bad and not missing and not refused and times_ok
    finally:
        c.stop_all()
    print('D173 spread dir PASS')


if __name__ == '__main__':
    main()
