#!/usr/bin/env python3
"""K457 cells b and c: members with four store roots each; after a restart, one root of one member (b) or of two members
(c) answers access(), open() and mkdir() with EIO (tests/k457_eio_shim.c, armed once the member is up and has stored
some files, so its start-up inventory reads every root). FILES new files are written and fsynced through a mount on member 1.
  every write()/fsync() returns 0, every file reads back, the mount marks no member down, and each member with a bad root
  holds a new fragment of every file on its three healthy roots.
Run: python3 tests/test_k457_eio_mounted.py [b|c]   (NOTRUN 77 without FUSE, a compiler or as root)"""
import os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
import k33_daemons as k

FILES = 100
ROOTS = 4


def frags(root):
    return sum(len(f) for _, _, f in os.walk(Path(root) / 'data' / 'exports'))


def run(cell, bad_members, work, shim):
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, f'k457{cell}', (1, 2, 3), env)
    roots = {i: [c.dir / f'n{i}' / f'r{r}' for r in range(ROOTS)] for i in (1, 2, 3)}
    for i in (1, 2, 3):
        for r in roots[i]:
            r.mkdir(parents=True)
    arm = {i: c.dir / f'eio{i}' for i in bad_members}
    badroot = {}
    bad = []

    def eio(i):
        return dict(LD_PRELOAD=str(shim), EFS_EIO_ARM=str(arm[i]))

    try:
        def start(i, join=None):
            spec = ','.join(map(str, roots[i]))   # efsd takes several roots comma-separated
            Path(spec).mkdir(parents=True, exist_ok=True)   # start() mkdirs the argument as one path
            c.start(i, join=join, store=spec, extra_env=eio(i) if i in bad_members else None)

        for i in (1, 2, 3):
            start(i, join=None if i == 1 else 1)
        c.wait_members((1, 2, 3), 3, timeout=120)
        m = k.Mount(c, 1, 'a')
        for n in range(20):
            (m.path / f'old{n}').write_bytes(os.urandom(128 * 1024))
        os.sync()
        m.close()
        # Restart the members that will get a bad root: on roots that were all new at its start a member skips the lookup
        # for a stream's first write (store_nvme.c), and the cell is about the lookup.
        for i in bad_members:
            c.stop(i)
            start(i)
            c.wait_members((1, 2, 3), 3, timeout=120)
        m = k.Mount(c, 1, 'b')
        # Fail the root this member's new fragments go to: the one that took most of the files above. The pick is a
        # hash, so a fixed choice could miss it and pass on a build that has the defect.
        for i in bad_members:
            badroot[i] = max(range(ROOTS), key=lambda x: frags(roots[i][x]))
            arm[i].write_text(str(roots[i][badroot[i]]))
        print(f'REC {cell}: failing root per member {badroot}', flush=True)
        before = {i: [frags(r) for r in roots[i]] for i in (1, 2, 3)}
        errors, data = [], {}
        for n in range(FILES):
            data[n] = os.urandom(128 * 1024)
            try:
                with open(m.path / f'new{n}', 'wb', buffering=0) as f:
                    f.write(data[n])
                    os.fsync(f.fileno())
            except OSError as e:
                errors.append(f'new{n}: {e.strerror}')
        gained = {i: [frags(r) - before[i][x] for x, r in enumerate(roots[i])] for i in (1, 2, 3)}
        down = [l for l in m.logp.read_text(errors='replace').splitlines() if 'marked down' in l]
        for n, d in data.items():
            try:
                if (m.path / f'new{n}').read_bytes() != d:
                    errors.append(f'new{n}: wrong bytes')
            except OSError as e:
                errors.append(f'new{n} read: {e.strerror}')
        print(f'REC {cell}: errors={len(errors)} {errors[:3]} marked-down={len(down)} fragments gained per root={gained}',
              flush=True)
        if errors:
            bad.append(f'{len(errors)} write/fsync/read errors, first {errors[0]}')
        if down:
            bad.append('the mount marked a member down')
        for i in bad_members:
            if sum(gained[i][x] for x in range(ROOTS) if x != badroot[i]) < FILES:
                bad.append(f'member {i}: {sum(gained[i])} of {FILES} new fragments on its healthy roots')
        for f in arm.values():
            f.unlink()
        m.close()
    finally:
        c.stop_all()
    for b in bad:
        print(f'FAIL {cell}: {b}', flush=True)
    print(f'{"FAIL" if bad else "PASS"} k457 {cell}', flush=True)
    return bool(bad)


def main():
    if sys.platform != 'linux' or os.getuid() == 0 or not k.fuse_ok():
        print('NOTRUN: needs Linux FUSE and a non-root user')
        return 77
    rc = 0
    d = tempfile.mkdtemp(prefix='k457-')   # kept on failure: its logs are the evidence
    print(f'REC work {d}', flush=True)
    shim = Path(d) / 'k457_eio_shim.so'
    subprocess.check_call([os.environ.get('CC', 'cc'), '-shared', '-fPIC', '-O1', '-o', str(shim),
                           str(Path(__file__).resolve().parent / 'k457_eio_shim.c'), '-ldl'])
    for cell, bad_members in (('b', (2,)), ('c', (1, 2))):
        if len(sys.argv) < 2 or cell in sys.argv[1:]:
            rc |= run(cell, bad_members, Path(d), shim)
    if not rc:
        shutil.rmtree(d, ignore_errors=True)
    return rc


if __name__ == '__main__':
    sys.exit(main())
