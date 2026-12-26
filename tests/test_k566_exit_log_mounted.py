#!/usr/bin/env python3
"""K566: an unmount stores what write() and close() accepted, and efs-fuse ends, when a libfuse worker is cancelled
inside its "reading device" line.

POSIX terms: a program writes a file of 8 KiB and one of 8 MiB, close() returns 0 (no fsync()), the mount is taken away.
libfuse's worker prints with perror() when a read of /dev/fuse fails and is cancelled inside it; glibc's perror() then
keeps stderr's lock, and efs-fuse waited for it for ever before the unmount's flush and its session's end (open() of the
small file gave EIO on every other mount). k566_log_shim.c makes every unmount take that path. Wanted: the process ends
within 30 s with 0, or 153 (the loop's -ECONNABORTED), and a fresh mount reads both files whole.
Arms, ROUNDS each: umount (fusermount3 -u) and lazy (fusermount3 -uz with the files open, then close()).

Run: python3 tests/test_k566_exit_log_mounted.py   (NOTRUN 77 without FUSE, a compiler or as root)"""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
import k33_daemons as k

SIZES = {'small': 8192, 'big': 8 << 20}
ROUNDS = 3


def content(c, name, want):
    """What a second mount reads now, per file: 'all', the errno text, or the size and the first wrong byte."""
    m = k.Mount(c, 1, name)
    seen = {}
    for f, data in want.items():
        try:
            got = (m.path / f).read_bytes()
        except OSError as e:
            seen[f] = e.strerror
            continue
        bad = next((i for i, (x, y) in enumerate(zip(got, data)) if x != y), min(len(got), len(data)))
        seen[f] = 'all' if got == data else f'{len(got)} of {len(data)} bytes, first difference at {bad}'
    m.close()
    return seen


def arm(c, kind, round_, shim):
    name = f'{kind}{round_}'
    m = k.Mount(c, 1, name, env=dict(c.env, LD_PRELOAD=str(shim)))
    want = {f'{name}-{n}': os.urandom(size) for n, size in SIZES.items()}
    files = {f: open(m.path / f, 'wb', buffering=0) for f in want}
    for f, data in want.items():
        for half in (data[:len(data) // 2], data[len(data) // 2:]):
            files[f].write(half)
    if kind == 'umount':
        for f in files.values():
            f.close()
    subprocess.check_call([k.tool('fusermount3'), '-u' if kind == 'umount' else '-uz', str(m.path)], **k.NO_COPY)
    for f in files.values():
        f.close()                               # lazy: the last close() lets the detached mount go
    try:
        rc = m.p.wait(timeout=30 * k.SLOW)
    except subprocess.TimeoutExpired:
        rc = None
        m.p.kill()
        m.p.wait()
    if 'reading device' not in m.text():
        print(f'FAIL {name}: libfuse printed no "reading device" line, the case was not driven', flush=True)
        return 1
    seen = content(c, f'{name}-read', want)
    ok = rc in (0, 153) and set(seen.values()) == {'all'}
    print(f'{"PASS" if ok else "FAIL"} {name}: close() returned 0; efs-fuse '
          f'{"still there after 30 s" if rc is None else f"ended with {rc}"}; a second mount reads: {seen}', flush=True)
    if not ok:
        print(m.text()[-4000:], flush=True)
    return int(not ok)


def main():
    if sys.platform != 'linux' or os.getuid() == 0 or not k.fuse_ok() or not shutil.which(os.environ.get('CC', 'cc')):
        print('NOTRUN: needs Linux FUSE, a compiler and a non-root user')
        return 77
    work = Path(tempfile.mkdtemp(prefix='k566-'))
    shim = work / 'k566_log_shim.so'
    subprocess.check_call([os.environ.get('CC', 'cc'), '-shared', '-fPIC', '-O1', '-Wall', '-o', str(shim),
                           str(Path(__file__).resolve().parent / 'k566_log_shim.c'), '-ldl', '-lpthread'])
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    rc = 1
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='256M')
        c.wait_members((1, 2, 3), 3, timeout=120)
        rc = 0
        for round_, kind in [(r, x) for r in range(ROUNDS) for x in ('umount', 'lazy')]:
            rc = arm(c, kind, round_, shim)
            if rc:
                break                           # a hung client keeps rights on its files; one failure says enough
    finally:
        c.stop_all()
    if rc:
        print('kept', work)
    else:
        shutil.rmtree(work, ignore_errors=True)
    return rc


if __name__ == '__main__':
    sys.exit(main())
