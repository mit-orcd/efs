#!/usr/bin/env python3
"""K126: UNLINK and RENAME name the victim they would destroy; the server compares in the handler.

Three loopback daemons (tests/k33_daemons.py), one mount. The raw requests go through `efs-mgmt raft-unlink|raft-rmdir|raft-rename`
with the tuple given by EFS_MGMT_VICTIM=ino,generation,revision (without it the tool looks the name up first) and, for the repeat
case, EFS_MGMT_OPID_FILE (the second run sends the identity the first run wrote). Checks (each on a file, then where it applies on
the rename destination):
  1 observed tuple, unchanged victim: the request is applied (status 0).
  2 tuple observed, then the file is appended and fsynced through the mount (its revision moves): STALE (status of EFS_ERR_STALE), the
    file is still there with every byte, and no receipt exists (the same request with the fresh tuple is applied, not answered from a receipt).
  3 all-zero tuple ("saw no victim") while a victim exists: STALE, nothing changed.
  4 a different inode behind the name (replaced by another create): STALE on (ino, generation).
  5 repeat of an identity that has a receipt: the second run returns the recorded OK although the tuple is now stale.
  6 identity-only cases: a directory (rmdir; rename of a directory over an empty directory) and a file with two links are compared by
    (ino, generation) only: an appended hard-linked file with its OLD revision is still applied; a wrong generation is refused.
Exit 0 when all hold."""
import os, re, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

root = Path(__file__).resolve().parents[1]
STALE_STATUS = None


def mgmt(c, node, *args, env=None):
    e = dict(c.env)
    e.update(env or {})
    r = subprocess.run([str(root / 'efs-mgmt'), *args], capture_output=True, text=True, env=e, timeout=60)
    return r.stdout + r.stderr


def lookup(c, node, parent, name):
    out = mgmt(c, node, 'raft-lookup', c.ep(node), str(parent), name)
    m = re.search(r'status=(\d+).* ino=(\d+) mode=0(\d+) nlink=(\d+) generation=(\d+) revision=(\d+) size=(\d+)', out)
    assert m, out
    return dict(status=int(m[1]), ino=int(m[2]), nlink=int(m[4]), gen=int(m[5]), rev=int(m[6]), size=int(m[7]))


def status(out):
    m = re.search(r'status=(\d+)', out)
    assert m, out
    return int(m[1])


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k126v-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env['EFS_RAFT_DBG'] = '1'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    ok = True
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'mnt')
        d = m.path / 'd'
        d.mkdir()
        dino = d.stat().st_ino

        def check(name, cond, detail=''):
            nonlocal ok
            print(f'{"PASS" if cond else "FAIL"}: {name} {detail}', flush=True)
            ok = ok and cond

        def mk(n, data=b'A' * 70000):
            (d / n).write_bytes(data)

        def append(n):
            with open(d / n, 'ab') as h:
                h.write(b'Z' * 5000)
                h.flush()
                os.fsync(h.fileno())

        def victim(n):
            t = lookup(c, 3, dino, n)
            return f"{t['ino']},{t['gen']},{t['rev']},{t['size']},{t['nlink']}", t

        node = 3
        # unlink
        mk('u1')
        tup, t = victim('u1')
        o = mgmt(c, node, 'raft-unlink', c.ep(node), str(dino), 'u1', env={'EFS_MGMT_VICTIM': tup})
        check('unlink unchanged victim applied', status(o) == 0 and not (d / 'u1').exists(), o.strip())
        mk('u2')
        tup, t = victim('u2')
        append('u2')
        o = mgmt(c, node, 'raft-unlink', c.ep(node), str(dino), 'u2', env={'EFS_MGMT_VICTIM': tup})
        st_stale = status(o)
        check('unlink moved victim refused (STALE), file intact', st_stale != 0 and (d / 'u2').read_bytes() == b'A' * 70000 + b'Z' * 5000, o.strip())
        tup2, _ = victim('u2')
        o = mgmt(c, node, 'raft-unlink', c.ep(node), str(dino), 'u2', env={'EFS_MGMT_VICTIM': tup2})
        check('same request with the fresh tuple applied (no receipt left by the refusal)', status(o) == 0 and not (d / 'u2').exists(), o.strip())
        # an append completion moves the size and not the revision: a tuple with the file's current revision and its
        # earlier size is refused
        mk('u5')
        _, t0 = victim('u5')
        append('u5')
        _, t1 = victim('u5')
        o = mgmt(c, node, 'raft-unlink', c.ep(node), str(dino), 'u5',
                 env={'EFS_MGMT_VICTIM': f"{t1['ino']},{t1['gen']},{t1['rev']},{t0['size']},{t1['nlink']}"})
        check('unlink: current revision with an earlier size refused, file intact', status(o) != 0 and (d / 'u5').exists(), o.strip())
        mk('u3')
        o = mgmt(c, node, 'raft-unlink', c.ep(node), str(dino), 'u3', env={'EFS_MGMT_VICTIM': '0,0,0,0,0'})
        check('unlink with no victim seen refused while one exists', status(o) == st_stale and (d / 'u3').exists(), o.strip())
        tup, t = victim('u3')
        (d / 'u3').unlink()
        mk('u3', b'B' * 10)
        o = mgmt(c, node, 'raft-unlink', c.ep(node), str(dino), 'u3', env={'EFS_MGMT_VICTIM': tup})
        check('unlink: another inode behind the name refused', status(o) == st_stale and (d / 'u3').read_bytes() == b'B' * 10, o.strip())
        # repeat with receipt
        mk('u4')
        tup, t = victim('u4')
        pin = str(work / 'opid4')
        e1 = {'EFS_MGMT_VICTIM': tup, 'EFS_MGMT_OPID_FILE': pin}
        o1 = mgmt(c, node, 'raft-unlink', c.ep(node), str(dino), 'u4', env=e1)
        o2 = mgmt(c, node, 'raft-unlink', c.ep(node), str(dino), 'u4', env=e1)
        check('unlink repeat of an identity with a receipt returns the recorded answer', status(o1) == 0 and status(o2) == 0, f'{o1.strip()} | {o2.strip()}')
        # identity only: hard-linked file, rev old
        mk('h1')
        os.link(d / 'h1', d / 'h2')
        tup, t = victim('h1')
        append('h1')
        o = mgmt(c, node, 'raft-unlink', c.ep(node), str(dino), 'h1', env={'EFS_MGMT_VICTIM': tup})
        check('unlink of a 2-link file compares (ino, generation) only: applied with an old revision', status(o) == 0 and not (d / 'h1').exists() and (d / 'h2').exists(), o.strip())
        mk('h3')
        os.link(d / 'h3', d / 'h4')
        tup, t = victim('h3')
        bad = f"{t['ino']},{t['gen'] + 1},{t['rev']},{t['size']},{t['nlink']}"
        o = mgmt(c, node, 'raft-unlink', c.ep(node), str(dino), 'h3', env={'EFS_MGMT_VICTIM': bad})
        check('unlink of a 2-link file with a wrong generation refused', status(o) == st_stale and (d / 'h3').exists(), o.strip())
        check('the refusal status is exactly EFS_INODE_RPC_MOVED (16)', st_stale == 16, str(st_stale))
        # link count: the other name of the file went away since the caller looked (S4)
        mk('n1')
        os.link(d / 'n1', d / 'n2')
        tup, t = victim('n1')
        os.unlink(d / 'n2')
        o = mgmt(c, node, 'raft-unlink', c.ep(node), str(dino), 'n1', env={'EFS_MGMT_VICTIM': tup})
        check('unlink: link count 2 seen, other link removed since: refused, last link kept', status(o) == 16 and (d / 'n1').exists(), o.strip())
        # ... and the transaction path (a link added since): compared on the transaction's own reads (S5)
        mk('n3')
        tup, t = victim('n3')
        os.link(d / 'n3', d / 'n4')
        o = mgmt(c, node, 'raft-unlink', c.ep(node), str(dino), 'n3', env={'EFS_MGMT_VICTIM': tup})
        check('unlink: a link added since the tuple (transaction path): refused, both names kept',
              status(o) == 16 and (d / 'n3').exists() and (d / 'n4').exists(), o.strip())
        mk('ns'); mk('nt')
        os.link(d / 'nt', d / 'nt2')
        tup, t = victim('nt')
        os.unlink(d / 'nt2')
        o = mgmt(c, node, 'raft-rename', c.ep(node), str(dino), 'ns', str(dino), 'nt', env={'EFS_MGMT_VICTIM': tup})
        check('rename over a file whose other link went away since: refused, source and destination intact',
              status(o) == 16 and (d / 'ns').exists() and (d / 'nt').read_bytes() == b'A' * 70000, o.strip())
        # overwrite in place: same size, new bytes, published (S6): only the revision moves
        def overwrite(n):
            with open(d / n, 'r+b') as h:
                h.write(b'B' * 70000)
                h.flush()
                os.fsync(h.fileno())
        mk('o1')
        tup, t = victim('o1')
        overwrite('o1')
        t1 = lookup(c, 3, dino, 'o1')
        o = mgmt(c, node, 'raft-unlink', c.ep(node), str(dino), 'o1', env={'EFS_MGMT_VICTIM': tup})
        check('unlink after an overwrite in place (same size, new bytes): refused, new bytes kept',
              status(o) == 16 and (d / 'o1').read_bytes() == b'B' * 70000 and t1['size'] == t['size'] and t1['rev'] != t['rev'], f"{o.strip()} rev {t['rev']}->{t1['rev']}")
        mk('o2')
        mk('so2', b'S')
        tup, t = victim('o2')
        overwrite('o2')
        o = mgmt(c, node, 'raft-rename', c.ep(node), str(dino), 'so2', str(dino), 'o2', env={'EFS_MGMT_VICTIM': tup})
        check('rename over a destination overwritten in place: refused, new bytes kept, source there',
              status(o) == 16 and (d / 'o2').read_bytes() == b'B' * 70000 and (d / 'so2').exists(), o.strip())
        # rmdir
        (d / 'r1').mkdir()
        tup, t = victim('r1')
        o = mgmt(c, node, 'raft-rmdir', c.ep(node), str(dino), 'r1', env={'EFS_MGMT_VICTIM': tup})
        check('rmdir with the observed (ino, generation) applied', status(o) == 0 and not (d / 'r1').exists(), o.strip())
        (d / 'r2').mkdir()
        tup, t = victim('r2')
        (d / 'r2').rmdir()
        (d / 'r2').mkdir()
        o = mgmt(c, node, 'raft-rmdir', c.ep(node), str(dino), 'r2', env={'EFS_MGMT_VICTIM': tup})
        check('rmdir: another directory behind the name refused', status(o) == st_stale and (d / 'r2').exists(), o.strip())
        # rename over an existing file
        mk('s1', b'S')
        mk('t1')
        tup, t = victim('t1')
        append('t1')
        o = mgmt(c, node, 'raft-rename', c.ep(node), str(dino), 's1', str(dino), 't1', env={'EFS_MGMT_VICTIM': tup})
        check('rename over a destination that moved refused, destination intact, source still there',
              status(o) == st_stale and (d / 't1').read_bytes() == b'A' * 70000 + b'Z' * 5000 and (d / 's1').exists(), o.strip())
        tup2, _ = victim('t1')
        o = mgmt(c, node, 'raft-rename', c.ep(node), str(dino), 's1', str(dino), 't1', env={'EFS_MGMT_VICTIM': tup2})
        check('rename with the fresh tuple applied', status(o) == 0 and (d / 't1').read_bytes() == b'S' and not (d / 's1').exists(), o.strip())
        mk('s2', b'S2')
        mk('t2')
        o = mgmt(c, node, 'raft-rename', c.ep(node), str(dino), 's2', str(dino), 't2', env={'EFS_MGMT_VICTIM': '0,0,0,0,0'})
        check('rename onto an existing name with no victim seen refused', status(o) == st_stale and (d / 't2').read_bytes() == b'A' * 70000, o.strip())
        tup, t = victim('t2')
        o = mgmt(c, node, 'raft-rename', c.ep(node), str(dino), 's2', str(dino), 'free2', env={'EFS_MGMT_VICTIM': tup})
        check('rename onto a free name while the caller saw a victim refused', status(o) == st_stale and (d / 's2').exists(), o.strip())
        o = mgmt(c, node, 'raft-rename', c.ep(node), str(dino), 's2', str(dino), 'free2', env={'EFS_MGMT_VICTIM': '0,0,0,0,0'})
        check('rename onto a free name with no victim seen applied', status(o) == 0 and (d / 'free2').exists(), o.strip())
        mk('s3', b'S3')
        mk('t3')
        tup, t = victim('t3')
        pin = str(work / 'opid5')
        e1 = {'EFS_MGMT_VICTIM': tup, 'EFS_MGMT_OPID_FILE': pin}
        o1 = mgmt(c, node, 'raft-rename', c.ep(node), str(dino), 's3', str(dino), 't3', env=e1)
        o2 = mgmt(c, node, 'raft-rename', c.ep(node), str(dino), 's3', str(dino), 't3', env=e1)
        check('rename repeat of an identity with a receipt returns the recorded answer', status(o1) == 0 and status(o2) == 0, f'{o1.strip()} | {o2.strip()}')
        # directory over an empty directory: identity only
        (d / 'ds').mkdir()
        (d / 'dt').mkdir()
        tup, t = victim('dt')
        o = mgmt(c, node, 'raft-rename', c.ep(node), str(dino), 'ds', str(dino), 'dt', env={'EFS_MGMT_VICTIM': tup})
        check('rename of a directory over an empty directory with its (ino, generation) applied', status(o) == 0 and (d / 'dt').is_dir() and not (d / 'ds').exists(), o.strip())
        (d / 'ds').mkdir()
        tup, t = victim('dt')
        bad = f"{t['ino']},{t['gen'] + 1},0,0,0"
        o = mgmt(c, node, 'raft-rename', c.ep(node), str(dino), 'ds', str(dino), 'dt', env={'EFS_MGMT_VICTIM': bad})
        check('rename of a directory over an empty directory with a wrong generation refused', status(o) == st_stale and (d / 'ds').exists(), o.strip())
    finally:
        c.stop_all()
        if ok:
            subprocess.run(['rm', '-rf', str(work)])
        else:
            print(f'kept {work}', flush=True)
    print('K126 victim: ' + ('ALL PASS' if ok else 'FAILED'), flush=True)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
