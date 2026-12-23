#!/usr/bin/env python3
"""K387: how long another mount's stat() waits for a recall, with the holder on one connection a member.

Mount A dials through proxies that can close every new dial (a member at its limit); mount B dials the members
directly. A keeps a written, fsync()ed file open; B's open() of it needs A's watcher to hear the recall. The
one-connection phases run first, while A still holds one conn a member.
Needs tests/test_k484_mount_full.py (claude/fix-k484) for the proxy and the connect() shim. Not in make test."""
import os, random, subprocess, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, fuse_ok, payload  # noqa: E402
from k387_conn_cell import Capped  # noqa: E402
from test_k484_mount_full import SHIM, wait_start  # noqa: E402
from test_mount_silent_member import start, stop_mount  # noqa: E402

ROUNDS = int(os.environ.get('K387_ROUNDS', '50'))


def rounds(tag, a, b, loaded):
    stop, errors = threading.Event(), []

    def load():
        data = payload('load', 1 << 20)
        while not stop.is_set():
            try:
                with open(a / f'load-{tag}', 'wb') as h:
                    h.write(data)
                    h.flush()
                    os.fsync(h.fileno())
            except OSError as e:
                errors.append(e.errno)

    worker = threading.Thread(target=load)
    if loaded:
        worker.start()
    took, bad = [], []
    try:
        for i in range(ROUNDS):
            h = None
            try:
                h = open(a / f'{tag}-{i}', 'wb')
                h.write(b'x' * 4096)
                h.flush()
                os.fsync(h.fileno())
                time.sleep(1.2 + random.random())  # past one park, at no fixed point of the watcher's cycle
                t = time.monotonic()
                fd = os.open(b / f'{tag}-{i}', os.O_RDONLY)
                took.append(time.monotonic() - t)
                size = os.fstat(fd).st_size
                os.close(fd)
                if size != 4096:
                    bad.append(f'size {size}')
            except OSError as e:
                bad.append(f'errno {e.errno}')
            finally:
                if h:
                    h.close()
    finally:
        stop.set()
        if loaded:
            worker.join()
    s = sorted(took) or [0]
    print(f'recall {tag}: {len(took)} open(), ms min {s[0] * 1000:.0f} median {s[len(s) // 2] * 1000:.0f} '
          f'p90 {s[len(s) * 9 // 10] * 1000:.0f} max {s[-1] * 1000:.0f}, '
          f'failed {bad[:4]}, load errors {len(errors)}', flush=True)


def main():
    if not fuse_ok():
        print('NOTRUN (FUSE unavailable)')
        return 77
    env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    with tempfile.TemporaryDirectory(prefix='k387r-') as d:
        work = Path(d)
        (work / 'c').mkdir()
        c = Cluster(work / 'c', 'k387r', [1, 2, 3], env)
        mounts = []
        try:
            c.start(1)
            c.start(2, join=1)
            c.start(3, join=1)
            for n in (1, 2, 3):
                c.wait_log(n, r'raft-host: formed: 3 members')
            c.wait_members([1, 2, 3], 3)
            proxies = [Capped(c.ports[n]) for n in (1, 2, 3)]
            (work / 'shim.c').write_text(SHIM)
            subprocess.run(['gcc', '-shared', '-fPIC', '-O1', '-o', str(work / 'shim.so'), str(work / 'shim.c'), '-ldl'],
                           check=True)
            a_env = dict(env, LD_PRELOAD=str(work / 'shim.so'),
                         K484_PORTS=','.join(f'{x.port}:{x.front}' for x in proxies))
            for name, e in (('a', a_env), ('b', env)):
                p, mnt, text = start(work, name, [f'127.0.0.1:{proxies[0].port}'], e, foreground=True)
                mounts.append((p, mnt, text))
                assert wait_start(p, mnt, text), f'mount {name} did not come up'
            a, b = mounts[0][1], mounts[1][1]
            time.sleep(40)  # past the idle reap: A holds one conn a member
            for one in ((False,) if os.environ.get('K387_NO_ONE') else (True, False)):  # devel fails on one conn
                for x in proxies:
                    x.cap = 1 if one else 0
                for loaded in (False, True):
                    tag = f'{"one" if one else "many"}-{"load" if loaded else "idle"}'
                    before = sum(x.polls for x in proxies), sum(x.unparked for x in proxies)
                    held, t = [x.live for x in proxies], time.monotonic()
                    rounds(tag, a, b, loaded)
                    dt = time.monotonic() - t
                    print(f'recall {tag}: A held {held} then {[x.live for x in proxies]}, polls/s '
                          f'{(sum(x.polls for x in proxies) - before[0]) / dt:.1f}, unparked/s '
                          f'{(sum(x.unparked for x in proxies) - before[1]) / dt:.1f}', flush=True)
        finally:
            for p, mnt, text in mounts:
                stop_mount(p, mnt, text)
                if os.environ.get('K387_KEEP'):
                    Path(os.environ['K387_KEEP'], f'{mnt.name}.mount.log').write_text(text())
            c.stop_all()
    return 0


if __name__ == '__main__':
    sys.exit(main())
