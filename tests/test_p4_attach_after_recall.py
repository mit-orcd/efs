#!/usr/bin/env python3
"""A create's attach that comes after (or during) a recall of the create's rights must not take the rights back.

Mount A creates a file and is held between the create reply and the attach; mount B stat()s the name, which recalls
the rights the create gave A, and A's callback gives them back. A then writes and closes: every call succeeds and B
reads the bytes. Arm "drain" lets the attach go while A's callback has stored everything and not yet surrendered.
Usage: tests/test_p4_attach_after_recall.py [after|drain]
"""
import os, sys, tempfile
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

import k33_daemons as k


def release(fifo_fd):
    os.write(fifo_fd, b'G')


def arm(cluster, a, b, control, work, name, during_drain):
    held, held2 = work / f'attach-{name}', work / f'surrender-{name}'
    os.mkfifo(held)
    os.mkfifo(held2)
    go = os.open(held, os.O_RDWR | os.O_NONBLOCK)
    go2 = os.open(held2, os.O_RDWR | os.O_NONBLOCK)
    with ThreadPoolExecutor(2) as pool:
        control.write_text(f'created-attach 0 {held}\n')
        creating = pool.submit(os.open, a.path / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            a.wait_log(r'u1-held phase=created-attach ')
            if during_drain:
                control.write_text(f'surrender 0 {held2}\n')
            looking = pool.submit(os.stat, b.path / name)
            if during_drain:
                a.wait_log(r'u1-held phase=surrender ')
            else:
                looking.result(timeout=30)   # B's barrier has ended: A's rights are gone
            if not during_drain:
                control.write_text(f'created-view 0 {held2}\n')   # base: the create's worker must not look before the write
            release(go)
            if during_drain and not wait([creating], timeout=1.5).done:
                release(go2)   # the attach waits for the drain
            fd = creating.result(timeout=30)
            try:
                assert os.write(fd, b'ready') == 5
                if during_drain:   # after: the create's worker stays held until close() has reported
                    release(go2)
                    looking.result(timeout=30)
            finally:
                os.close(fd)   # base: EIO, the report goes under a grant the file's row no longer holds
        finally:
            release(go)
            release(go2)
            os.close(go)
            os.close(go2)
    assert (b.path / name).read_bytes() == b'ready'
    assert (a.path / name).read_bytes() == b'ready'


def main():
    if not k.fuse_ok():
        print('SKIP: no FUSE')
        return 0
    arms = sys.argv[1:] or ['after', 'drain']
    work = Path(tempfile.mkdtemp(prefix='p4-attach-'))
    control = work / 'hold'
    env = dict(os.environ)
    c = k.Cluster(work, 'c', (1, 2, 3, 4), env)
    failed = []
    try:
        c.start(1)
        for i in (2, 3, 4):
            c.start(i, join=1)
        c.wait_members((1, 2, 3, 4), 4)
        normal = k.FUSE
        for name in arms:
            try:
                k.FUSE = k.root / 'tests/faults/fullwait-client'
                a = k.Mount(c, 1, f'a-{name}', env=dict(env, EFS_FAULT_U1_HOLD=str(control), EFS_DCACHE_TRACE='1'))
                k.FUSE = normal
                b = k.Mount(c, 2, f'b-{name}', env=dict(env, EFS_DCACHE_TRACE='1'))
                (a.path / f'warm-{name}').write_bytes(b'w')   # A's callback workers are running
                arm(c, a, b, control, work, name, name == 'drain')
                print(f'PASS {name}', flush=True)
            except (AssertionError, OSError) as e:
                print(f'FAIL {name}: {e!r}', flush=True)
                failed.append(name)
            finally:
                k.FUSE = normal
    finally:
        c.stop_all()
    print(f'logs in {c.dir}', flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
