#!/usr/bin/env python3
"""Mounted data and directory paths. Usage: paths_io.py TREE RUNDIR --transport tcp|rdma
rdma: EFS_RDMA_DEV and EFS_TEST_HOST name the device and this host's address on it (as the other RDMA rows).

Three members, one mount. O_DIRECT and plain write() and read() in 64 KiB, 1 MiB and 4 MiB aligned requests, one file of
64 MiB, fsync(); every byte compared before an unmount and again by a new mount reading plainly and another reading with
O_DIRECT. A tree of 300 files in nested directories, part unlinked and renamed, a directory renamed: readdir, stat and
the directory totals (.efs/.query stats) against the expected values before and after a remount; st_nlink of every
directory against its subdirectories, and st_nlink, st_mtime and st_ctime equal on both sides of the remount. Over rdma the members'
io-stats RDMA data bytes must grow by at least the payload written and read, else NOTRUN.
O_DIRECT and plain reads take the same path in the client (every regular open gets FOPEN_DIRECT_IO); O_DIRECT adds the
kernel flag and the 4 KiB alignment rule.
Not shown: segmented RDMA messages. A send is split when it exceeds the frame (src/common/rdma.c; physical=86016 in the
mount log); a data fragment of a 128 KiB chunk is 64 KiB. tests/test_rdma_segmented.c covers segmentation."""
import errno, json, mmap, os, re, stat, sys, tempfile, time
from pathlib import Path

import cell

NAME = 'paths_io'
assert sys.argv[3] == '--transport' and sys.argv[4] in ('tcp', 'rdma'), __doc__
TRANSPORT = sys.argv[4]
NAME += '-' + TRANSPORT
tree, run = cell.setup(NAME, sys.argv[1], sys.argv[2], 600)
import k33_daemons as k  # noqa: E402
from query_rpc import read_query  # noqa: E402

MIB = 1 << 20
FILES = [('%s-%d' % (mode, size), mode == 'direct', size, 8 * MIB)
         for mode in ('direct', 'plain') for size in (64 << 10, MIB, 4 * MIB)] + [('big', True, 4 * MIB, 64 * MIB)]
TOTAL = sum(f[3] for f in FILES)


def transfer(path, direct, req, total, data=None):
    """write() data (then fsync) or read() total bytes, in req-sized requests; O_DIRECT takes an aligned mmap buffer."""
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL) if data is not None else os.O_RDONLY
    fd = os.open(path, flags | (os.O_DIRECT if direct else 0), 0o644)
    got = bytearray()
    buf = mmap.mmap(-1, req)
    try:
        for off in range(0, total, req):
            if data is not None:
                buf[:] = data[off:off + req]
                assert os.pwritev(fd, [buf], off) == req, 'short write at %d of %s' % (off, path)
            else:
                n = os.preadv(fd, [buf], off)
                assert n == req, 'short read %d at %d of %s' % (n, off, path)
                got += buf[:n]
        if data is not None:
            os.fsync(fd)
        else:
            assert os.fstat(fd).st_size == total, 'st_size of %s' % path
    finally:
        os.close(fd)
        buf.close()
    return bytes(got)


def build_tree(top):
    """-> {relative path: size, or None for a directory} after the unlinks and renames."""
    model = {'': None}
    os.mkdir(top)
    for d in range(5):
        os.mkdir(top / ('d%d' % d))
        model['d%d' % d] = None
        for s in range(4):
            sub = 'd%d/s%d' % (d, s)
            os.mkdir(top / sub)
            model[sub] = None
            for f in range(15):
                rel, size = '%s/f%02d' % (sub, f), 100 + 137 * (d * 60 + s * 15 + f)
                (top / rel).write_bytes(b'x' * size)
                model[rel] = size
    files = sorted(r for r, v in model.items() if v is not None)
    for rel in files[::3]:
        os.unlink(top / rel)
        del model[rel]
    for n, rel in enumerate(sorted(r for r, v in model.items() if v is not None)[::4]):
        new = rel + '.r' if n % 2 else 'd%d/s%d/moved%03d' % (n % 5, n % 4, n)
        os.rename(top / rel, top / new)
        model[new] = model.pop(rel)
    os.rename(top / 'd0/s0', top / 'd1/was-d0-s0')
    for rel in [r for r in model if r == 'd0/s0' or r.startswith('d0/s0/')]:
        model['d1/was-d0-s0' + rel[5:]] = model.pop(rel)
    return model


def totals(model, d):
    """The six counters the stats view reports for directory d, from the model."""
    pre = d + '/' if d else ''
    below = [(r[len(pre):], v) for r, v in model.items() if r and r.startswith(pre)]
    here = [(r, v) for r, v in below if '/' not in r]
    out = {}
    for kind, rows in (('imm', here), ('tree', below)):
        out[kind + '_files'] = sum(v is not None for _, v in rows)
        out[kind + '_dirs'] = sum(v is None for _, v in rows)
        out[kind + '_bytes'] = sum(v or 0 for _, v in rows)
    return out


def check_tree(top, model, when):
    seen = {'': None}
    for base, dirs, names in os.walk(top, onerror=lambda e: (_ for _ in ()).throw(e)):
        for n in dirs + names:
            p = Path(base) / n
            st = os.lstat(p)
            assert stat.S_ISDIR(st.st_mode) == (n in dirs) and (n in dirs or stat.S_ISREG(st.st_mode)), 'type of %s' % p
            seen[str(p.relative_to(top))] = None if n in dirs else st.st_size
    diff = sorted(set(seen.items()) ^ set(model.items()), key=str)
    assert not diff, '%s: readdir/stat differ from expected: %s' % (when, diff[:8])
    want = {d: totals(model, d) for d, v in model.items() if v is None}
    deadline = time.monotonic() + 60
    while True:
        bad = {}
        for d, w in want.items():
            try:
                got = json.loads(read_query(str(top / d), 'stats'))['stats']
            except OSError as e:
                if e.errno not in (errno.ENODATA, errno.EAGAIN, errno.EBUSY, errno.ESTALE):
                    raise
                got = errno.errorcode[e.errno]
            if not isinstance(got, dict) or any(got[x] != v for x, v in w.items()):
                bad[d] = (w, got if not isinstance(got, dict) else {x: got[x] for x in w})
        if not bad:
            break
        assert time.monotonic() < deadline, '%s: directory totals (want, got) after 60 s: %s' % (when, list(bad.items())[:3])
        time.sleep(1)
    print('%s: %d files, %d directories: readdir, stat and totals as expected (tree %s)' %
          (when, want['']['tree_files'], len(want), want['']), flush=True)


def dir_stats(top, model, when):
    """stat() of every directory; st_nlink is 2 and one more per subdirectory."""
    out = {d: os.stat(top / d) for d, v in model.items() if v is None}
    bad = {d: (2 + totals(model, d)['imm_dirs'], st.st_nlink) for d, st in out.items()
           if st.st_nlink != 2 + totals(model, d)['imm_dirs']}
    assert not bad, '%s: directory st_nlink (want, got): %s' % (when, list(bad.items())[:5])
    return {d: (st.st_nlink, st.st_mtime_ns, st.st_ctime_ns) for d, st in out.items()}


def rdma_totals(c):
    """Sum over members of efs-mgmt io-stats' RDMA counters."""
    out = dict.fromkeys(('data_tx_bytes', 'data_tx_frames', 'data_rx_bytes', 'data_rx_frames'), 0)
    for i in (1, 2, 3):
        rc, text = k.mgmt(c.env, 'io-stats', c.ep(i))
        assert rc == 0, 'io-stats of member %d: %s' % (i, text[-500:])
        for x in out:
            out[x] += int(re.search(r'\b%s=(\d+)' % x, text).group(1))
    return out


def main():
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_') and not x.startswith('EFS_TEST_')}
    env['EFS_TRANSPORT'] = TRANSPORT
    os.environ['EFS_TRANSPORT'] = TRANSPORT   # the harness fails a run that asks for rdma and is not shown it
    if TRANSPORT == 'rdma':
        k.HOST = os.environ.get('EFS_TEST_HOST') or k.HOST
    work = Path(tempfile.mkdtemp(prefix='efs-paths-', dir=os.environ['TMPDIR']))
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    short, deltas = [], {}

    def proof(what, before, key, need):
        d = {x: v - before[x] for x, v in rdma_totals(c).items()}
        deltas[what] = d
        print('RDMA %s: members %s grew by %d bytes in %d frames, payload %d' %
              (what, key, d[key], d[key.replace('bytes', 'frames')], need), flush=True)
        if d[key] < need:
            short.append('%s: %d of %d bytes' % (what, d[key], need))
    try:
        for i in (1, 2, 3):
            c.start(i, join=1 if i > 1 else None, quota='8G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        m = k.Mount(c, 1, 'w', env=env)
        data = {name: os.urandom(total) for name, _, _, total in FILES}
        before = rdma_totals(c) if TRANSPORT == 'rdma' else None
        for name, direct, req, total in FILES:
            transfer(m.path / name, direct, req, total, data[name])
        if before:
            proof('write', before, 'data_rx_bytes', TOTAL)
        for name, direct, req, total in FILES:
            assert transfer(m.path / name, direct, req, total) == data[name], 'bytes differ on the writing mount: ' + name
        print('writing mount: %d files, %d bytes, equal' % (len(FILES), TOTAL), flush=True)
        model = build_tree(m.path / 'tree')
        check_tree(m.path / 'tree', model, 'writing mount')
        dirs = dir_stats(m.path / 'tree', model, 'writing mount')
        m.close()
        for direct in (False, True):
            how = 'O_DIRECT' if direct else 'plain'
            r = k.Mount(c, 1, 'r-' + how, env=env)
            before = rdma_totals(c) if TRANSPORT == 'rdma' else None
            for name, _, req, total in FILES:
                got = transfer(r.path / name, direct, req, total)
                assert got == data[name], 'bytes differ after remount, %s read: %s' % (how, name)
            print('new mount, %s read: %d bytes equal' % (how, TOTAL), flush=True)
            if before:
                proof(how + ' read', before, 'data_tx_bytes', TOTAL)
            got = dir_stats(r.path / 'tree', model, 'new mount (%s)' % how)   # before anything else reads the directories
            diff = [(d, dirs[d], got[d]) for d in dirs if got[d] != dirs[d]]
            assert not diff, 'directory (st_nlink, st_mtime_ns, st_ctime_ns) before and after remount differ: %s' % diff[:5]
            print('new mount (%s): st_nlink, st_mtime, st_ctime of %d directories as before the remount (d0: %s)' %
                  (how, len(dirs), got['d0']), flush=True)
            check_tree(r.path / 'tree', model, 'new mount (%s)' % how)
            for line in sorted(set(re.findall(r'RDMA transport up (segmented\S* on \S+).*?(physical=\d+ logical=\d+)', r.text()))):
                print('mount log: RDMA transport up %s %s' % line, flush=True)
            r.close()
    finally:
        c.stop_all()
    if short:
        return 'NOTRUN', 'RDMA data not shown: ' + '; '.join(short)
    return 'PASS', 'bytes, readdir, stat and directory totals as expected before and after remount'


if __name__ == '__main__':
    if not k.fuse_ok():
        cell.end(NAME, 'NOTRUN', 'no FUSE')
    if TRANSPORT == 'rdma' and not (os.environ.get('EFS_RDMA_DEV') and os.environ.get('EFS_TEST_HOST')):
        cell.end(NAME, 'NOTRUN', 'rdma needs EFS_RDMA_DEV and EFS_TEST_HOST')
    try:
        verdict = main()
    except Exception as e:
        verdict = 'FAIL', repr(e)[:1500]
    cell.end(NAME, *verdict)
