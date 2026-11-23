#!/usr/bin/env python3
"""K157: when `client.sh stop` reports finished, the mount lock is free and an immediate start succeeds.

Three private TCP members and one client started and stopped through scripts/client.sh (the real lock
`.efs-<name>.lock`, descriptor 9 inherited by the daemonized efs-fuse). The client takes a write load, is stopped
at once, and the lock is probed in the same instant the stop returns, then the mount is started again.
Before the fix the stop returned when the thread-group leader was a zombie while other threads of the old client
still held the descriptor: the lock was busy and the start failed with "another efs-fuse already holds".
On failure the holders are named (pid, thread, state) from /proc.

usage: test_k157_stop_lock.py [rounds]   (default 1). Exit 0: PASS.
"""
import fcntl
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import k33_daemons as k

ROOT = k.root
BIG = int(os.environ.get('K157_BIG', '0'))
LOAD_S = float(os.environ.get('K157_LOAD_S', '8'))


def holders(lock):
    """pid:tid:state of every thread whose process holds the lock file open."""
    want, found = os.stat(lock).st_ino, []
    for p in Path('/proc').iterdir():
        if not p.name.isdigit():
            continue
        try:
            if not any(os.stat(f).st_ino == want and os.readlink(f) == str(lock) for f in (p / 'fd').iterdir()):
                continue
            for t in (p / 'task').iterdir():
                found.append(f'{p.name}:{t.name}:{(t / "stat").read_text().rsplit(")", 1)[1].split()[0]}')
        except OSError:
            continue
    return found


def lock_free(lock):
    with open(lock, 'a') as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False


def main():
    if not k.fuse_ok():
        print('NOTRUN: K157 needs FUSE')
        return 0
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    work = Path(tempfile.mkdtemp(prefix='efs-k157-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    mnt, lock = c.dir / 'mnt-a', c.dir / '.efs-mnt-a.lock'
    verdict = 'FAIL'

    def client(*a):
        return subprocess.run(['bash', str(ROOT / 'scripts/client.sh'), *a], cwd=ROOT, env=env,
                              capture_output=True, text=True, timeout=700)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        for r in range(rounds):
            s = client(c.ep(1), str(mnt))
            assert s.returncode == 0, f'round {r}: start failed: {s.stderr}'
            # the d4-progress load in small: 16 writers create small files (every eighth also unlinks an older one),
            # which leaves the client with a large heap and many threads
            end = time.monotonic() + LOAD_S
            def write(w):
                d = mnt / f'w{r}-{w}'
                d.mkdir()
                n = 0
                while time.monotonic() < end:
                    (d / f'f{n}').write_bytes(b'z' * (1 + n * 97 % 8192))
                    if n % 8 == 7:
                        (d / f'f{n - 7}').unlink()
                    n += 1
            ts = [threading.Thread(target=write, args=(w,)) for w in range(16)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            if BIG:
                for w in range(BIG):
                    with open(mnt / f'big{r}-{w}', 'wb') as f:
                        for _ in range(64):
                            f.write(b'q' * (1 << 20))
            rss = [l.split()[1] for pid in {h.split(':')[0] for h in holders(lock)}
                   for l in (Path('/proc') / pid / 'status').read_text().splitlines() if l.startswith('VmRSS')]
            threads = [len(list((Path('/proc') / pid / 'task').iterdir())) for pid in {h.split(':')[0] for h in holders(lock)}]
            print(f'K157 round {r}: client VmRSS {rss} kB, threads {threads} before the stop', flush=True)
            t0 = time.monotonic()
            st = client('stop', str(mnt))
            took = time.monotonic() - t0
            assert st.returncode == 0, f'round {r}: stop failed: {st.stdout} {st.stderr}'
            held = holders(lock) if not lock_free(lock) else []
            print(f'K157 round {r}: stop took {took:.1f} s; lock {"FREE" if not held else "HELD by " + " ".join(held)}', flush=True)
            if held:
                t1 = time.monotonic()
                while not lock_free(lock):
                    time.sleep(0.05)  # evidence only: how long the lock stays held after the stop returned
                print(f'K157 round {r}: the lock was freed {time.monotonic() - t1:.2f} s after the stop returned', flush=True)
            assert not held, f'the stop returned but the old client still holds the lock: {held}'
            again = client(c.ep(1), str(mnt))
            assert again.returncode == 0, f'round {r}: immediate start failed: {again.stderr}'
            st = client('stop', str(mnt))
            assert st.returncode == 0 and lock_free(lock), f'round {r}: second stop: {st.stdout} {st.stderr}'
        verdict = 'PASS'
        return 0
    finally:
        if mnt.exists() and os.path.ismount(mnt):
            client('stop', str(mnt))
        c.stop_all()
        if verdict == 'PASS':
            shutil.rmtree(work, ignore_errors=True)
        else:
            print('K157 kept the work directory', work, flush=True)
        print('K157', verdict, flush=True)


if __name__ == '__main__':
    raise SystemExit(main())
