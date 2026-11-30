#!/usr/bin/env python3
"""K171 (commit 5, piece A), mounted: a whole chunk whose upload was refused is sent again after one that works.

As tests/test_k171_idle_kick.py, but the held upload of chunk 0 of file f is not released: the hold ends by itself
after 8 s and the flush thread's take fails (EFS_FAULT_U1_HOLD returns BUSY). Then the writer makes one more 128 KiB
write() to a second file g and nothing else. Required: the other mount reads both files within 10 s. Exit 0 PASS,
1 FAIL, 0 with NOTRUN without FUSE. Run from a built tree's root:
    make -j16 efsd efs-mgmt tests/faults/fullwait-client && python3 scripts/evidence/k171/lost_take.py"""
import mmap, os, re, shutil, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import test_k171_idle_kick as t  # noqa: E402  (the harness, the bound and k.FUSE)
from test_k171_idle_kick import MB, k  # noqa: E402


def main():
    if not sys.platform.startswith('linux') or not k.fuse_ok():
        print('K171 lost take: NOTRUN (FUSE unavailable)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k171-lost-', dir=os.environ.get('TMPDIR')))
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'lost', [1, 2, 3], env)
    hold, fifo = work / 'hold', work / 'release'
    os.mkfifo(fifo)
    release = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
    ok = False
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        writer = k.Mount(c, 1, 'writer', env={**env, 'EFS_FAULT_U1_HOLD': str(hold), 'EFS_DCACHE_TRACE': '1'})
        reader = k.Mount(c, 2, 'reader', env=env)
        data, more = os.urandom(MB), os.urandom(MB // 8)
        aligned, small = mmap.mmap(-1, MB), mmap.mmap(-1, MB // 8)
        aligned.write(data)
        small.write(more)
        f = os.open(writer.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        g = os.open(writer.path / 'g', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        hold.write_text(f'detached 0 {fifo}\n')
        assert os.pwrite(f, aligned, 0) == MB
        t.until('chunk 0 held', lambda: Path(f'{fifo}.ready').exists())
        t.until('the hold ran out', lambda: re.search(r'u1-released phase=detached ino=\d+ ci=0 rc=-', writer.text()))
        assert t.first_write(reader.path / 'f') != data, 'setup: visible although chunk 0 was refused'
        assert os.pwrite(g, small, 0) == MB // 8
        end = time.monotonic() + t.BOUND_S * k.SLOW
        seen = {'f': False, 'g': False}
        while not all(seen.values()) and time.monotonic() < end:
            seen = {'f': t.first_write(reader.path / 'f') == data,
                    'g': (reader.path / 'g').read_bytes() == more}
            time.sleep(0.05)  # observation only
        assert ' sync=1 rc=' not in writer.text(), 'setup: a flush, not the background, may have published'
        ok = all(seen.values())
        print(f'K171 lost take: read by the other mount: {seen} {"PASS" if ok else "FAIL"}')
        os.close(f)
        os.close(g)
        reader.close()
        writer.close()
    except BaseException:
        print(f'kept {work}', file=sys.stderr)
        c.stop_all()
        raise
    os.close(release)
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
