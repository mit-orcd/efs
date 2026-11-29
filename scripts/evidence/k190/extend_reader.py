#!/usr/bin/env python3
"""K190: a reader following a writer into lanes the file has not used. No injection.

extend_reader.py [SECONDS]: run from the root of a built tree (make efsd efs-fuse efs-mgmt). Three members, A on
member 1 writes, B on member 2 reads. Each file gets 8 pwrite()s of 1 MiB, each followed by fsync(): the first 8 MiB,
so every write is the first use of its lanes. B stat()s the file and read()s what the size has grown by. The bytes are
random, so a 4096-byte block of zeros under the size was never written. Prints the counts, the 128 KiB chunks that held
zero blocks, and two times, each with how many reached 50 ms: pread() alone, and open() to the end of that pread()
(the look). SECONDS (default 100) is when no further file is started.
"""
import collections, errno, faulthandler, hashlib, os, shutil, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402

MIB = 1024 * 1024
BLOCK = 4096
CHUNK = 128 * 1024


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 100.0
    assert fuse_ok(), 'NOTRUN: FUSE unavailable'
    faulthandler.dump_traceback_later(int(seconds) + 120)
    work = Path(tempfile.mkdtemp(prefix='efs-k190x-', dir=os.environ.get('TMPDIR'))).resolve()
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'k190x', [1, 2, 3], env)
    mounts = []
    n = collections.Counter()
    first = []
    longest = [0.0, 0.0]
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        mounts = [Mount(c, i, f'x-{i}', env=env) for i in (1, 2)]
        A, B = mounts
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            name = f'f{n["files"]}'
            data = hashlib.shake_256(name.encode()).digest(8 * MIB)
            fd = os.open(A.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            done = threading.Event()

            def reader():
                off = 0
                while True:
                    last = done.is_set()
                    try:
                        opened = time.monotonic()
                        with open(B.path / name, 'rb', buffering=0) as f:
                            size = os.fstat(f.fileno()).st_size
                            if size > off:
                                began = time.monotonic()
                                got = os.pread(f.fileno(), size - off, off)
                                took = time.monotonic() - began
                                longest[0] = max(longest[0], took)
                                n['reads of 50 ms or more'] += took >= 0.05
                                look = time.monotonic() - opened
                                longest[1] = max(longest[1], look)
                                n['looks of 50 ms or more'] += look >= 0.05
                                n['reads'] += 1
                                zero = [i for i in range(0, len(got) - len(got) % BLOCK, BLOCK)
                                        if not any(got[i:i + BLOCK])]
                                if zero:
                                    n['reads with zeros'] += 1
                                    n['zero bytes'] += BLOCK * len(zero)
                                    if len(first) < 20:
                                        chunks = sorted({(off + i) // CHUNK for i in zero})
                                        first.append(f'{name}: pread({size - off}, {off}) -> {len(got)} bytes in '
                                                     f'{took * 1000:.1f} ms, {len(zero)} zero blocks in chunks '
                                                     f'{chunks}, size {size}')
                                elif got != data[off:off + len(got)]:
                                    n['reads with other wrong bytes'] += 1
                                off += len(got)
                    except OSError as e:
                        n['reader ' + errno.errorcode[e.errno]] += 1
                    if last:
                        break
                    time.sleep(0.001)
                n['bytes read'] += off

            t = threading.Thread(target=reader, daemon=True)
            t.start()
            try:
                for k in range(8):
                    assert os.pwrite(fd, data[k * MIB:(k + 1) * MIB], k * MIB) == MIB, 'short write'
                    os.fsync(fd)
                    n['fsyncs'] += 1
            except OSError as e:
                n['writer ' + errno.errorcode[e.errno]] += 1
            finally:
                done.set()
                t.join(60)
                assert not t.is_alive(), 'a read() has not returned'
                os.close(fd)
            if (B.path / name).read_bytes() != data:
                n['files wrong at the end'] += 1
            os.unlink(A.path / name)
            n['files'] += 1
    finally:
        print('extend_reader: ' + ', '.join(f'{k} {v}' for k, v in sorted(n.items())), flush=True)
        print(f'extend_reader: longest pread() {longest[0] * 1000:.1f} ms, longest look {longest[1] * 1000:.1f} ms',
              flush=True)
        for line in first:
            print('extend_reader: ' + line, flush=True)
        for m in mounts:
            m.closing = True
            m.close()
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
