#!/usr/bin/env python3
"""K201/K171: a writer that makes no further call still gets its file published when a late upload ends.

Three loopback daemons, a writing mount (tests/faults/fullwait-client) and a reading mount. The writer makes one 1 MiB
write() and then does nothing: no fsync(), no close(). The upload of chunk 0 is held in the client
(EFS_FAULT_U1_HOLD), so every REPORT meanwhile leaves the write() out (a write() is published whole or not at all) and
the reading mount does not see it. Required: once the upload is released, the reading mount reads the bytes, with
nothing called on the writer's descriptor. Without the kick on the last closed PUT window nothing sends that REPORT and
this fails.
The buffer is page-aligned so that the write() is one FUSE request and all eight of its chunks are uploaded at once: from
an unaligned buffer the kernel sends two requests, and the chunk they share is uploaded only by a later drain or flush.
A run in which any sync REPORT (a flush or drain, which would also publish) was sent, or in which the hold ended by
itself (8 s), is a setup failure.
Skipped (NOTRUN) without FUSE."""
import mmap, os, re, shutil, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

k.FUSE = k.root / 'tests/faults/fullwait-client'
MB = 1 << 20
BOUND_S = 10  # for each observation below; the passing run needs well under 1 s for each


def until(what, condition):
    end = time.monotonic() + BOUND_S * k.SLOW
    while not condition():
        assert time.monotonic() < end, f'not within {BOUND_S} s: {what}'
        time.sleep(0.02)  # observation only: another process's log and another mount's content


def first_write(path):
    with open(path, 'rb', buffering=0) as f:
        return os.pread(f.fileno(), MB, 0)


def main():
    if not sys.platform.startswith('linux') or not k.fuse_ok():
        print('K171 idle kick: NOTRUN (FUSE unavailable)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k171-idle-', dir=os.environ.get('TMPDIR')))
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'idle', [1, 2, 3], env)
    hold, fifo = work / 'hold', work / 'release'
    os.mkfifo(fifo)
    release = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        writer = k.Mount(c, 1, 'writer', env={**env, 'EFS_FAULT_U1_HOLD': str(hold), 'EFS_DCACHE_TRACE': '1'})
        reader = k.Mount(c, 2, 'reader', env=env)
        data = os.urandom(MB)
        aligned = mmap.mmap(-1, MB)
        aligned.write(data)
        fd = os.open(writer.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        ino = os.fstat(fd).st_ino
        hold.write_text(f'detached 0 {fifo}\n')
        assert os.pwrite(fd, aligned, 0) == MB
        until('chunk 0 held', lambda: Path(f'{fifo}.ready').exists())
        stored = rf'dcache ino={ino} ci=(\d+) put-(?:record|SKIP-old)'
        until('chunks 1 to 7 uploaded', lambda: {str(i) for i in range(1, 8)} <= set(re.findall(stored, writer.text())))
        assert first_write(reader.path / 'f') != data, 'setup: the write() is visible while chunk 0 is held'
        mark = len(writer.text())
        os.write(release, b'R')
        until('the held upload released', lambda: 'u1-released phase=detached' in writer.text()[mark:])
        assert re.search(r'u1-released phase=detached ino=\d+ ci=0 rc=0\n', writer.text()), 'setup: the hold ran out'
        began = time.monotonic()
        until('the write() read by the other mount, nothing called on the writer',
              lambda: first_write(reader.path / 'f') == data)
        seen = time.monotonic() - began
        assert ' sync=1 rc=' not in writer.text(), 'setup: a flush, not the kick, may have published'
        os.close(fd)
        reader.close()
        writer.close()
    except BaseException:
        print(f'kept {work}', file=sys.stderr)
        c.stop_all()
        raise
    os.close(release)
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
    print(f'K171 idle kick: the held write() read by the other mount {seen:.2f} s after the release PASS')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
