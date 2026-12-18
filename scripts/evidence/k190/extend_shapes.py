#!/usr/bin/env python3
"""K190: does a reader on a second mount see the new length with zeros inside, beside a writer that extends a file?
Healthy cluster, no fault hook (EFS_FAULT_* removed from the environment).

extend_shapes.py SHAPE [FILES, 100]: run from the root of a built tree (make efsd efs-fuse efs-mgmt). Three members,
mount A on member 1 writes a new 8 MiB file after another, mount B on member 2 reads each file while it grows: B
stat()s, and read()s what the size has grown by. The bytes are random, so a 4096-byte block of zeros under the size was
never written. When B reads zeros it reads the same range again every 5 ms for up to 10 s and records when it came
right (the transient) or that it did not (stays). A file is a round.
SHAPE (A's calls, each file 8 MiB):
  mib       pwrite() of 1 MiB, then fsync()
  chunk     pwrite() of 128 KiB, fsync() after every eighth
  async     pwrite() of 128 KiB, one fsync() at the end (background REPORTs publish what B sees)
  unit      pwrite() of 512 KiB (4 chunks, one unit), then fsync()
  overlap   pwrite() of 1 MiB that starts half a MiB before the end of the last one (rewrites bytes, extends), fsync()
  rewrite   the file is written and fsync()ed whole first; then A pwrite()s the whole file again in 1 MiB steps with
            fsync(); B reads from the start of each pass (bytes are the same, so no zero may appear at all)
Prints per shape: files, reads, reads with zeros, files with zeros, transients (ms: median, longest), stays, other wrong
bytes, final read back of each file, longest pread().

Strict exit (Codex 501). Call: pread(fd, size-off, off) on mount B of a file that mount A is extending (fstat size already
published). Required result (POSIX and Linux on xfs: bytes below st_size that were written and fsync()ed by another client
are the written bytes, never zeros, never fewer than st_size - off bytes): the first pread() whose bytes differ from what A wrote
is FATAL even when the same range reads right 5 ms later (healed), the run stops after that file and exits 1; any
errno on either side, a short pread() below st_size, a file wrong at the end, or fewer files than asked also exit 1.
Exit 0 only when every read of every file matched at once."""
import collections, errno, faulthandler, hashlib, os, shutil, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402

k33_daemons.EFSD = k33_daemons.root / 'efsd'  # the release member: no fault hook compiled in

MIB = 1024 * 1024
BLOCK = 4096
CHUNK = 128 * 1024
SHAPES = ('mib', 'chunk', 'async', 'unit', 'overlap', 'rewrite')


def writes(shape):
    """(offset, length, fsync_after) of A's calls, 8 MiB."""
    out = []
    if shape == 'mib':
        out = [(k * MIB, MIB, True) for k in range(8)]
    elif shape == 'chunk':
        out = [(k * CHUNK, CHUNK, k % 8 == 7) for k in range(64)]
    elif shape == 'async':
        out = [(k * CHUNK, CHUNK, k == 63) for k in range(64)]
    elif shape == 'unit':
        out = [(k * 4 * CHUNK, 4 * CHUNK, True) for k in range(16)]
    elif shape == 'overlap':
        out = [(0, MIB, True)] + [(k * MIB - MIB // 2, MIB, True) for k in range(1, 8)] + [(7 * MIB + MIB // 2, MIB // 2, True)]
    elif shape == 'rewrite':
        out = [(k * MIB, MIB, True) for k in range(8)]
    return out


def failures(n):
    """The strict verdict on the counters: a healed read still counts (a transient is a wrong read that came right later)."""
    return {k: v for k, v in n.items() if v and (k.startswith(('reader ', 'writer ')) or k in (
        'files with zeros', 'reads with zeros', 'reads with other wrong bytes', 'stays (10 s)', 'files wrong at the end', 'short read'))}


def selftest():
    c = collections.Counter
    assert not failures(c({'files': 100, 'reads': 5000, 'bytes read': 1}))
    assert failures(c({'files': 100, 'files with zeros': 1, 'reads with zeros': 1}))            # healed 5 ms later: still FAIL
    assert failures(c({'files': 100, 'reads with other wrong bytes': 1}))
    assert failures(c({'files': 100, 'reader EIO': 1})) and failures(c({'writer ENOSPC': 2}))
    assert failures(c({'files': 100, 'short read': 1})) and failures(c({'files wrong at the end': 1}))
    print('selftest ok')


def main():
    if sys.argv[1] == '--selftest':
        return selftest()
    shape = sys.argv[1]
    files = int(sys.argv[2]) if len(sys.argv) > 2 else 100
    assert shape in SHAPES, shape
    assert fuse_ok(), 'NOTRUN: FUSE unavailable'
    faulthandler.dump_traceback_later(files * 30 + 300)
    work = Path(tempfile.mkdtemp(prefix='efs-k190e-', dir=os.environ.get('TMPDIR'))).resolve()
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'k190e', [1, 2, 3], env)
    mounts = []
    n = collections.Counter()
    heal = []
    first = []
    longest = [0.0]
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        mounts = [Mount(c, i, f'e-{i}', env=env) for i in (1, 2)]
        A, B = mounts
        for r in range(files):
            name = f'f{r}'
            data = hashlib.shake_256(name.encode()).digest(8 * MIB)
            fd = os.open(A.path / name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
            done = threading.Event()
            started = threading.Event()
            hit = [False]
            if shape == 'rewrite':
                for off, ln, _ in writes('mib'):
                    os.pwrite(fd, data[off:off + ln], off)
                os.fsync(fd)

            def reader():
                off = 0
                started.set()
                while True:
                    last = done.is_set()
                    try:
                        with open(B.path / name, 'rb', buffering=0) as f:
                            size = os.fstat(f.fileno()).st_size
                            if shape == 'rewrite':
                                size = min(size, 8 * MIB)
                            if size > off:
                                began = time.monotonic()
                                got = os.pread(f.fileno(), size - off, off)
                                if len(got) != size - off:
                                    n['short read'] += 1
                                longest[0] = max(longest[0], time.monotonic() - began)
                                n['reads'] += 1
                                bad = [i for i in range(0, len(got) - len(got) % BLOCK, BLOCK)
                                       if got[i:i + BLOCK] != data[off + i:off + i + BLOCK]]
                                if bad:
                                    zero = [i for i in bad if not any(got[i:i + BLOCK])]
                                    n['reads with zeros'] += bool(zero)
                                    n['reads with other wrong bytes'] += len(zero) != len(bad)
                                    hit[0] = True
                                    if len(first) < 10:
                                        first.append(f'{name}: pread({size - off}, {off}) -> {len(got)} bytes, '
                                                     f'{len(zero)} zero and {len(bad) - len(zero)} other wrong blocks, '
                                                     f'chunks {sorted({(off + i) // CHUNK for i in bad})[:6]}, size {size}')
                                    t0 = time.monotonic()
                                    ok = False
                                    while time.monotonic() - t0 < 10:
                                        again = os.pread(f.fileno(), len(got), off)
                                        if again == data[off:off + len(got)]:
                                            ok = True
                                            break
                                        time.sleep(0.005)
                                    if ok:
                                        heal.append((time.monotonic() - t0) * 1000)
                                    else:
                                        n['stays (10 s)'] += 1
                                        got = data[off:off + len(got)]
                                if shape != 'rewrite':
                                    off += len(got)
                    except OSError as e:
                        n['reader ' + errno.errorcode[e.errno]] += 1
                    if last:
                        break
                    time.sleep(0.001)
                n['bytes read'] += off

            t = threading.Thread(target=reader, daemon=True)
            t.start()
            started.wait()
            try:
                for off, ln, sync in writes(shape):
                    assert os.pwrite(fd, data[off:off + ln], off) == ln, 'short write'
                    if sync:
                        os.fsync(fd)
            except OSError as e:
                n['writer ' + errno.errorcode[e.errno]] += 1
            finally:
                done.set()
                t.join(120)
                assert not t.is_alive(), 'a read() has not returned'
                os.close(fd)
            n['files with zeros'] += hit[0]
            if (B.path / name).read_bytes() != data:
                n['files wrong at the end'] += 1
            os.unlink(A.path / name)
            n['files'] += 1
            if hit[0]:
                break   # the first wrong bytes are fatal: no later file can make this run clean
    finally:
        heal.sort()
        print(f'extend_shapes {shape}: ' + ', '.join(f'{k} {v}' for k, v in sorted(n.items())), flush=True)
        print(f'extend_shapes {shape}: transients {len(heal)}, median {heal[len(heal) // 2] if heal else 0:.0f} ms, '
              f'longest {heal[-1] if heal else 0:.0f} ms; longest pread() {longest[0] * 1000:.1f} ms', flush=True)
        for line in first:
            print('extend_shapes: ' + line, flush=True)
        for m in mounts:
            m.closing = True
            m.close()
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)
    wrong = failures(n)
    if wrong or n['files'] != files:
        print(f'extend_shapes {shape}: FAIL {wrong or ""} files {n["files"]} of {files}', flush=True)
        sys.exit(1)
    print(f'extend_shapes {shape}: PASS', flush=True)


if __name__ == '__main__':
    main()
