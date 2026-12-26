#!/usr/bin/env python3
"""K457 cells b to e. b and c: members with four store roots each; after a restart, one root of one member (b) or of two members
(c) answers access(), open() and mkdir() with EIO (tests/k457_eio_shim.c, armed once the member is up and has stored
some files, so its start-up inventory reads every root). FILES new files are written and fsynced through a mount on member 1.
  every write()/fsync() returns 0, every file reads back, the mount marks no member down, and each member with a bad root
  holds a new fragment of every file on its three healthy roots.
  d and e: overwrites while the old fragment's root answers EIO (run_overwrite).
Run: python3 tests/test_k457_eio_mounted.py [b|c|d|e]   (NOTRUN 77 without FUSE, a compiler or as root)"""
import re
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


REWRITE_S = 30


def degraded_chunks(c):
    """The degraded-mark count `efs-mgmt status` shows, or None while the group leaders have not reported."""
    m = re.search(r'Degraded chunks: (\d+)', k.mgmt(c.env, 'status', c.ep(1))[1])
    return int(m.group(1)) if m else None


def run_overwrite(cell, work, shim):
    """d: the root holding a file's old fragment on member 2 answers EIO while the file is overwritten and fsynced.
    e: every fragment root of members 2 and 3 does, so the overwrite's fsync() fails.
    Then, with member 3 stopped (2+1: every read needs member 2's fragment), each file is read through a fresh mount,
    and again after member 2 restarted."""
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, f'k457{cell}', (1, 2, 3), env)
    roots = {i: [c.dir / f'n{i}' / f'r{r}' for r in range(ROOTS)] for i in (1, 2, 3)}
    for i in (1, 2, 3):
        for r in roots[i]:
            r.mkdir(parents=True)
    bad_members = (2,) if cell == 'd' else (2, 3)
    arm = {i: c.dir / f'eio{i}' for i in bad_members}
    bad = []

    def start(i, join=None):
        spec = ','.join(map(str, roots[i]))
        Path(spec).mkdir(parents=True, exist_ok=True)
        c.start(i, join=join, store=spec,
                extra_env=dict(LD_PRELOAD=str(shim), EFS_EIO_ARM=str(arm[i])) if i in bad_members else None)

    def put(m, name, data):
        try:
            with open(m.path / name, 'r+b' if (m.path / name).exists() else 'wb', buffering=0) as f:
                f.write(data)
                os.fsync(f.fileno())
        except OSError as e:
            return e.strerror
        return None

    def read_round(label, old, new, errs):
        c.stop(3)
        m = k.Mount(c, 1, label)
        got = {}
        for name in old:
            try:
                b = (m.path / name).read_bytes()
                got[name] = 'new' if b == new[name] else 'old' if b == old[name] else 'other'
            except OSError as e:
                got[name] = e.strerror
        m.close()
        start(3)
        c.wait_members((1, 2, 3), 3, timeout=120)
        count = {v: list(got.values()).count(v) for v in set(got.values())}
        print(f'REC {cell}: {label} with member 3 stopped: {count}', flush=True)
        wrong = [n for n, v in got.items() if (v != 'new' if not errs.get(n) else v not in ('old', 'new'))]
        if wrong:
            bad.append(f'{label}: {len(wrong)} files wrong, first {wrong[0]}={got[wrong[0]]} fsync={errs.get(wrong[0])}')

    try:
        for i in (1, 2, 3):
            start(i, join=None if i == 1 else 1)
        c.wait_members((1, 2, 3), 3, timeout=120)
        for i in bad_members:   # a restarted member does the lookup on every write (see run())
            c.stop(i)
            start(i)
            c.wait_members((1, 2, 3), 3, timeout=120)
        m = k.Mount(c, 1, 'a')
        old, new, where = {}, {}, {}
        # d: the two files after the first ten are overwritten with the FIRST drive failing, wherever they lie.
        forced = ('f10', 'f11') if cell == 'd' else ()
        for n in range(10 + len(forced)):
            name = f'f{n}'
            old[name], new[name] = os.urandom(128 * 1024), os.urandom(128 * 1024)
            before = [frags(r) for r in roots[2]]
            assert not put(m, name, old[name]), name
            where[name] = [x for x, r in enumerate(roots[2]) if frags(r) > before[x]]
        errs, moved, first = {}, 0, {}   # first: name -> ino of the files whose overwrite met the first drive
        for name in old:
            if cell == 'd':
                assert len(where[name]) == 1, (name, where[name])
                drive = 0 if name in forced else where[name][0]
                arm[2].write_text(str(roots[2][drive]))
                if drive == 0:
                    first[name] = os.stat(m.path / name).st_ino
            else:
                for i in bad_members:
                    arm[i].write_text(''.join(f'{r / "data" / "exports"}\n' for r in roots[i]))
            before = [frags(r) for r in roots[2]]
            errs[name] = put(m, name, new[name])
            if name not in first:
                moved += any(frags(r) > before[x] and [x] != where[name] for x, r in enumerate(roots[2]))
            for f in arm.values():
                f.unlink(missing_ok=True)
        log = m.logp.read_text(errors='replace')
        m.close()
        failed = [e for e in errs.values() if e]
        hits = sum((c.dir / f'n{i}.log').read_text(errors='replace').count('k457-shim: EIO') for i in bad_members)
        if not hits:
            bad.append('no probe met the failing root, the cell drove nothing')
        print(f'REC {cell}: overwrite+fsync errors={len(failed)}/{len(errs)} {failed[:2]}; injected EIOs={hits}; '
              f'member 2 stored the new fragment on another root for {moved}', flush=True)
        if cell == 'd':
            if failed or moved != len(old) - len(first):
                bad.append(f'{len(failed)} errors, {moved} of {len(old) - len(first)} moved off the bad drive')
            # K504: put-session lives on the first drive only, so that member refuses the PUT: two of three stored.
            silent = [n for n, ino in first.items()
                      if not re.search(rf'put_fragments ino={ino} .*degraded acknowledgement', log)]
            print(f'REC {cell}: first drive failing for {sorted(first)}: degraded acknowledgement for '
                  f'{len(first) - len(silent)}', flush=True)
            if silent:
                bad.append(f'no degraded acknowledgement for {silent} with the first drive failing')
        if cell == 'e' and not failed:
            bad.append('no fsync() failed, the error case was not driven')
        # Member 3 is stopped only once the missing fragments are written again (seconds after the drives answer;
        # the bound keeps the cell inside its budget row). Marks that stay, or a status never readable, fail it.
        # e too: the flush at unmount can store two of three, and a stop before the rebuild reads EIO.
        end = time.time() + REWRITE_S
        while (marks := degraded_chunks(c)) != 0 and time.time() < end:
            time.sleep(1)
        if marks != 0:
            bad.append(f'the missing fragments were not written again: {marks} degraded marks after {REWRITE_S} s '
                       f'(first-drive files {sorted(first)}, K504)')
        read_round('b', old, new, errs)
        c.stop(2)
        start(2)
        c.wait_members((1, 2, 3), 3, timeout=120)
        read_round('c', old, new, errs)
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
    for cell in ('d', 'e'):
        if len(sys.argv) < 2 or cell in sys.argv[1:]:
            rc |= run_overwrite(cell, Path(d), shim)
    if not rc:
        shutil.rmtree(d, ignore_errors=True)
    return rc


if __name__ == '__main__':
    sys.exit(main())
