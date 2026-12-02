#!/usr/bin/env python3
"""K171 step 3: a SIGKILLed writer's flush behind must not publish its older bytes over a later writer's.

    python3 killed_overwrite.py <built tree> <rounds> <mode> [<mode> ...]      modes: flock, open

Three loopback daemons and two efs-fuse mounts (the tree's tests/k33_daemons.py; TCP). Every fragment PUT is answered
after 20 s while A's flush runs. Per round: process A (first mount) opens the file, in mode flock takes flock(LOCK_EX),
writes 98,304 bytes `A` that it does not sync, and gets SIGKILL; once it can be waited for, B (second mount) opens
the file, in mode flock takes flock(LOCK_EX) (blocking, as LOCK_NB polls), writes 98,304 bytes `B` over the same range,
the PUT delay is switched off, and B closes. A's write() returned before B's, so B's bytes must be what both mounts
read once A's flush has ended. Printed per round: when A could be waited for, when B had the lock (flock mode), B's
close(), and how many bytes of `B` each mount reads 30 s after the kill. Asserts nothing about the figures; exit 1 when a
mount read other bytes than B's in any round.
"""
import fcntl, os, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

N = 98304
HOLDER = '''
import fcntl, os, sys, time
fd = os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT, 0o644)
if sys.argv[1] == 'flock': fcntl.flock(fd, fcntl.LOCK_EX)
print('open', flush=True); sys.stdin.readline()
os.write(fd, b'A' * %d); print('written', flush=True); time.sleep(300)
''' % N


def main():
    tree, rounds, modes = Path(sys.argv[1]).resolve(), int(sys.argv[2]), sys.argv[3:]
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons as k
    work = Path(tempfile.mkdtemp(prefix='efs-k171-over-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    faults = {i: work / f'fault-n{i}' for i in (1, 2, 3)}
    bad = 0

    def slow(on):
        for f in faults.values():
            if on:
                tmp = f.with_suffix('.tmp')
                tmp.write_text('slow:20000 put\n')
                tmp.rename(f)
            else:
                f.unlink(missing_ok=True)

    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_DEST_FILE': str(faults[i])})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        m = k.Mount(c, 1, 'mnt', env=c.env)
        other = k.Mount(c, 2, 'other', env=c.env)
        for mode in modes:
            for r in range(rounds):
                name = f'{mode}{r}'
                p = subprocess.Popen([sys.executable, '-c', HOLDER, mode, str(m.path / name)],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
                assert p.stdout.readline().strip() == 'open'
                slow(True)
                p.stdin.write('go\n'); p.stdin.flush()
                assert p.stdout.readline().strip() == 'written'
                t0 = time.monotonic(); p.kill(); p.wait()
                gone = time.monotonic() - t0
                fd = os.open(other.path / name, os.O_RDWR)
                locked = None
                if mode == 'flock':
                    while locked is None and time.monotonic() - t0 < 60:
                        try:
                            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB); locked = time.monotonic() - t0
                        except OSError:
                            time.sleep(0.02)
                    assert locked is not None, 'B never got the flock in 60 s'
                assert os.pwrite(fd, b'B' * N, 0) == N
                slow(False)
                t1 = time.monotonic(); os.close(fd); closed = time.monotonic() - t1
                time.sleep(max(0.0, 30 - (time.monotonic() - t0)))
                seen = []
                for mount in (m, other):
                    got = (mount.path / name).read_bytes()
                    seen.append(got.count(b'B'))
                    bad += got != b'B' * N
                print(f'{mode} round {r}: A gone {gone:.2f} s; B had the flock '
                      f'{"after %.2f s" % locked if locked is not None else "(not asked)"}; B close() {closed:.2f} s; '
                      f'B bytes of {N} read 30 s after the kill: first mount {seen[0]}, second mount {seen[1]}', flush=True)
        for mount in (m, other):
            mount.close()
    finally:
        slow(False)
        c.stop_all()
        shutil.rmtree(work, ignore_errors=True)
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
