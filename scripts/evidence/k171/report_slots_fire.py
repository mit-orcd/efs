#!/usr/bin/env python3
"""report_slots_fire.py: fill a running mount's 64 REPORT slots, so a background REPORT finds none free and is asked
for again by a slot release.

Three loopback members, a writing mount with one FUSE thread per caller and a second mount that reads. For SECONDS
(first argument, default 20) CLOSERS threads (third argument, default 112) write 4 KiB into a file of their own and
fsync() it, again and again, so many calls hold a slot; 8 holder threads write 1 MiB into a new file each round, keep it open and make
no further call, so only a background REPORT can publish it. Fragment PUTs are the second argument late (default
50 ms, 0 for none). Then the fsync() load stops and, 5 s later, the second mount reads every held file, still
unflushed by its writer: `held_unread` counts those whose bytes it does not read.
How often a REPORT found no slot, and how often a release asked, needs a build that records it (the page says which
lines). Needs `make tests/faults/efsd efs-fuse efs-mgmt` and FUSE.
"""
import json, mmap, os, shutil, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402

if not fuse_ok():
    sys.exit('NOTRUN: needs FUSE')
SECONDS = int(sys.argv[1]) if sys.argv[1:] else 20
LATE_MS = int(sys.argv[2]) if sys.argv[2:] else 50
CLOSERS, HOLDERS, MIB = int(sys.argv[3]) if sys.argv[3:] else 112, 8, 1 << 20
work = Path(tempfile.mkdtemp(prefix='efs-k171s-', dir=os.environ.get('TMPDIR')))
env = {key: v for key, v in os.environ.items() if not key.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp')
c = Cluster(work, 'k171s', [1, 2, 3], env)
try:
    faults = [work / f'fault{i}' for i in (1, 2, 3)]
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_DEST_FILE': str(faults[i - 1])})
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    wrapper = work / 'efs-fuse-128'
    wrapper.write_text(f'#!/bin/sh\nexec {k33_daemons.FUSE} "$@" -o max_threads={CLOSERS + HOLDERS + 8}\n')
    wrapper.chmod(0o755)
    real, k33_daemons.FUSE = k33_daemons.FUSE, wrapper
    A = Mount(c, 1, 'a', env=env)
    k33_daemons.FUSE = real
    B = Mount(c, 2, 'b', env=env)
    block = mmap.mmap(-1, MIB)  # page-aligned: one write() is eight whole chunks
    block.write(os.urandom(MIB))
    for f in faults:
        f.write_text(f'slow:{LATE_MS} put\n') if LATE_MS else None
    stop, held, synced, errors = time.monotonic() + SECONDS, [], [0] * CLOSERS, []

    def closer(n):
        try:
            fd = os.open(A.path / f'c{n}', os.O_WRONLY | os.O_CREAT, 0o644)
            while time.monotonic() < stop:
                assert os.pwrite(fd, block[:4096], synced[n] % 32 * 4096) == 4096
                os.fsync(fd)
                synced[n] += 1
            os.close(fd)
        except Exception as e:
            errors.append(repr(e))

    def holder(n):
        try:
            k = 0
            while time.monotonic() < stop and k < 40:
                fd = os.open(A.path / f'h{n}-{k}', os.O_WRONLY | os.O_CREAT, 0o644)
                held.append((f'h{n}-{k}', fd))
                assert os.pwrite(fd, block, 0) == MIB
                k += 1
                time.sleep(0.2)
        except Exception as e:
            errors.append(repr(e))

    threads = [threading.Thread(target=closer, args=(n,)) for n in range(CLOSERS)]
    threads += [threading.Thread(target=holder, args=(n,)) for n in range(HOLDERS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    time.sleep(5)
    unread = [name for name, _ in held if (B.path / name).read_bytes() != block[:]]
    for f in faults:
        f.unlink(missing_ok=True)
    for _, fd in held:
        os.close(fd)
    wrong = sum((B.path / name).read_bytes() != block[:] for name, _ in held)
    print(json.dumps(dict(seconds=SECONDS, fsyncs=sum(synced), held_files=len(held), held_unread=len(unread),
                          files_wrong_after_close=wrong, errors=errors[:3])))
    B.close()
    A.close()
except BaseException:
    print(f'kept {work}', file=sys.stderr)
    c.stop_all()
    raise
c.stop_all()
shutil.rmtree(work, ignore_errors=True)
raise SystemExit(1 if wrong or errors else 0)
