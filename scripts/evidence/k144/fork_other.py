#!/usr/bin/env python3
"""fork_other.py DIR [MODE...]: the forced trials of fork_read.py outside efs, TRIALS (env, 20) of each variant. Linux;
the FUSE modes need a mount namespace this user is root in, cc and libfuse 3 (pkg-config; EFS_FUSE_PREFIX as for make).
DIR takes the work files and is where `local` reads; they are removed afterwards. MODE (default: all three):
fuse      tinyfs.c, built here: one file of 47,831 bytes, direct I/O; the read is held by SIGSTOP of that process
buffered  the same with the page cache (no direct I/O)
local     a file of 64 MiB less 1,000 bytes in DIR, opened with O_DIRECT, read into the buffer at byte 1,536 (O_DIRECT
          wants 512-byte alignment there, so a program can still share the first page: its bytes 0 to 1,535). Nothing
          holds the read, so a trial counts only if, after the child and the store, the page of the range that the store
          concerns (before: the first; inside: the sixth; else the last) did not yet hold the file's bytes: the results
          are those trials', the others are counted as data_landed_first. 4 KiB pages (transparent huge pages are
          disabled for this process).
One JSON line per mode and variant."""
import collections, ctypes, json, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fork_read import PAGE, VARIANTS, forced  # noqa: E402

PR_SET_THP_DISABLE = 41


def piece(variant, at, n):
    """the part of the read range, within one page, that the variant's store concerns"""
    if variant.endswith('-before'):
        return 0, PAGE - at % PAGE
    if variant.endswith('-inside'):
        return 5 * PAGE - at, 6 * PAGE - at
    return (at + n - 1) // PAGE * PAGE - at, n


def pending(have, want):
    """the data has not landed: more differs than the one byte a program stored"""
    return sum(x != y for x, y in zip(have, want)) > 1


assert piece('fork+store-before', 1536, 20000) == (0, 2560) and piece('fork', 1536, 20000) == (18944, 20000)
assert piece('store-inside', 1536, 40000) == (18944, 23040)
assert pending(b'oooo', b'wwww') and not pending(b'ww!w', b'wwww')


def report(mode, path, daemon, want, trials, at=None, **how):
    for variant in os.environ.get('VARIANTS', ','.join(VARIANTS)).split(','):
        got, landed = collections.Counter(), 0
        for _ in range(trials):
            seen, look = [], None
            if daemon is None:
                a, b = piece(variant, at, len(want))
                look = lambda buf: seen.append(pending(buf[at + a:at + b], want[a:b]))  # noqa: E731
                result = forced(path, daemon, want, variant, at=at, look=look, **how)
            else:
                result = forced(path, daemon, want, variant)
            if seen == [False]:
                landed += 1
            else:
                got[result] += 1
        line = dict(mode=mode, forced=variant, results=got)
        if daemon is None:
            line['data_landed_first'] = landed
        print(json.dumps(line), flush=True)


def tinyfs(mode, work, trials):
    binary = work / 'tinyfs'
    if not binary.exists():
        env = dict(os.environ)
        prefix = env.get('EFS_FUSE_PREFIX')
        if prefix:
            env['PKG_CONFIG_PATH'] = '%s/lib64/pkgconfig:%s/lib/pkgconfig' % (prefix, prefix)
        flags = subprocess.check_output(['pkg-config', '--cflags', '--libs', 'fuse3'], env=env, text=True).split()
        if prefix:
            flags.append('-Wl,-rpath,%s/lib64' % prefix)
        subprocess.check_call([os.environ.get('CC', 'cc'), '-O1', '-Wall', '-o', str(binary), str(HERE / 'tinyfs.c')]
                              + flags)
    want = os.urandom(47831)
    source, mount = work / 'source', work / mode
    source.write_bytes(want)
    mount.mkdir()
    env = dict(os.environ)
    if mode == 'buffered':
        env['TINYFS_BUFFERED'] = '1'
    daemon = subprocess.Popen([str(binary), str(source), str(mount), '-f'], env=env)
    try:
        end = time.monotonic() + 20
        while not os.path.ismount(str(mount)):
            assert daemon.poll() is None and time.monotonic() < end, 'tinyfs did not mount'
            time.sleep(0.01)
        report(mode, mount / 'f', daemon.pid, want, trials)
    finally:
        subprocess.run(['umount', '-l', str(mount)])
        try:
            daemon.wait(timeout=20)
        except subprocess.TimeoutExpired:
            daemon.kill()
            daemon.wait()


def local(work, trials):
    assert ctypes.CDLL(None).prctl(PR_SET_THP_DISABLE, 1, 0, 0, 0) == 0
    want = os.urandom(64 * 1024 * 1024 - 1000)
    path = work / 'local'
    with open(str(path), 'wb') as f:
        f.write(want)
        f.flush()
        os.fsync(f.fileno())
    report('local', path, None, want, trials, at=1536, flags=os.O_DIRECT)


def main():
    base = Path(sys.argv[1]).resolve()
    modes = sys.argv[2:] or ['fuse', 'buffered', 'local']
    trials = int(os.environ.get('TRIALS', '20'))
    mounts = subprocess.check_output(['findmnt', '-n', '-o', 'SOURCE,FSTYPE', '-T', str(base)], text=True).split()
    print(json.dumps(dict(kernel=os.uname().release, python=sys.version.split()[0], trials=trials, dir_on=mounts)),
          flush=True)
    work = Path(tempfile.mkdtemp(prefix='efs-k214c-', dir=str(base)))
    try:
        for mode in modes:
            local(work, trials) if mode == 'local' else tinyfs(mode, work, trials)
    finally:
        shutil.rmtree(str(work), ignore_errors=True)


if __name__ == '__main__':
    main()
