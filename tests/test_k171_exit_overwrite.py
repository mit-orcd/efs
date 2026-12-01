#!/usr/bin/env python3
"""K171 step 3: a killed process is gone only after its bytes are published, so a later writer's bytes win.

Three loopback daemons and two efs-fuse mounts; every fragment PUT is answered after 20 s while the holders are killed.
EFS_K171_OVERWRITE_FILES (8) holder processes on the first mount each open a file (the even ones take flock(LOCK_EX),
the odd ones take no lock), write 98,304 bytes `A` they do not sync and get SIGKILL. A writer on the second mount, started
the moment the kernel reports the holder gone, takes the flock (even files, LOCK_NB polled) or just opens (odd files),
writes 98,304 bytes `B` over the same range and closes. A's write() returned before B's, so both mounts must read B's
bytes in every file. The exiting task waits for the reply to its FLUSH (devel's order, Dec 1 section 53); an early
reply let the second mount in before A's flush and A's older bytes landed over B's 20 s later (0 of 98,304 read as B).
EFS_K171_OVERWRITE_ROUNDS (1) repeats it.

  test_k171_exit_overwrite.py        (make test-long)
"""
import fcntl, os, shutil, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path

N = 98304
HOLDER = '''
import fcntl, os, sys, time
fd = os.open(sys.argv[1], os.O_WRONLY | os.O_CREAT, 0o644)
if sys.argv[2] == 'flock': fcntl.flock(fd, fcntl.LOCK_EX)
print('open', flush=True); sys.stdin.readline()
os.write(fd, b'A' * %d); print('written', flush=True); time.sleep(600)
''' % N


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import k33_daemons as k
    if not k.fuse_ok():
        print('NOTRUN: FUSE device or fusermount3 unavailable')
        sys.exit(3)
    files = int(os.environ.get('EFS_K171_OVERWRITE_FILES', '8'))
    rounds = int(os.environ.get('EFS_K171_OVERWRITE_ROUNDS', '1'))
    with tempfile.TemporaryDirectory(prefix='efs-k171-over-', dir=os.environ.get('TMPDIR')) as w:
        work = Path(w)
        env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
        env['EFS_TRANSPORT'] = 'tcp'
        c = k.Cluster(work, 'c', (1, 2, 3), env)
        faults = [work / f'fault-n{i}' for i in (1, 2, 3)]
        procs = []

        def slow(on):
            for f in faults:
                if on:
                    tmp = f.with_suffix('.tmp')
                    tmp.write_text('slow:20000 put\n')
                    tmp.rename(f)
                else:
                    f.unlink(missing_ok=True)

        try:
            for i in (1, 2, 3):
                c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_DEST_FILE': str(faults[i - 1])})
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
            a = k.Mount(c, 1, 'a', env=c.env)
            b = k.Mount(c, 2, 'b', env=c.env)
            lost, firsts, lasts, closed = [], [], [], 0.0
            for rnd in range(rounds):
                names = [f'r{rnd}-{i}' for i in range(files)]
                procs.clear()
                for n in names:
                    p = subprocess.Popen([sys.executable, '-c', HOLDER, str(a.path / n), 'flock' if len(procs) % 2 == 0 else 'open'], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, text=True)
                    procs.append(p)
                    assert p.stdout.readline().strip() == 'open'
                slow(True)
                for p in procs:
                    p.stdin.write('go\n')
                    p.stdin.flush()
                for p in procs:
                    assert p.stdout.readline().strip() == 'written'
                t0 = time.monotonic()
                for p in procs:
                    p.send_signal(signal.SIGKILL)
                for p in procs:
                    p.wait(timeout=120 * k.SLOW)
                fast, locked, fds, errors = threading.Event(), {}, {}, []

                def writer(n):
                    try:
                        fd = os.open(b.path / n, os.O_RDWR)
                        while n in flocked and time.monotonic() - t0 < 90 * k.SLOW:
                            try:
                                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                                break
                            except OSError:
                                time.sleep(0.02)
                        else:
                            if n in flocked:
                                raise AssertionError(f'{n}: no flock in 90 s')
                        locked[n] = time.monotonic() - t0
                        assert os.pwrite(fd, b'B' * N, 0) == N
                        fast.wait()
                        began = time.monotonic()
                        os.close(fd)
                        fds[n] = time.monotonic() - began
                    except Exception as e:  # reported below
                        errors.append(f'{n}: {e!r}')

                flocked = {n for i, n in enumerate(names) if i % 2 == 0}
                threads = [threading.Thread(target=writer, args=(n,)) for n in names]
                for t in threads:
                    t.start()
                time.sleep(1)
                slow(False)
                fast.set()
                for t in threads:
                    t.join()
                assert not errors, errors
                closed = max(closed, max(fds.values()))
                firsts.append(min(locked.values()))
                lasts.append(max(locked.values()))
                time.sleep(max(0.0, 30 * k.SLOW - (time.monotonic() - t0)))
                lost += [(m.path.name, n) for m in (a, b) for n in names if (m.path / n).read_bytes() != b'B' * N]
            print(f'K171 exit overwrite: {rounds} x {files} files, flock taken by the second mount after '
                  f'{min(firsts):.2f} to {max(lasts):.2f} s, close() at most {closed:.2f} s, '
                  f'{len(lost)} of {2 * files * rounds} reads other than the later writer\'s bytes', flush=True)
            assert not lost, f'a killed writer\'s older bytes overwrote the later writer\'s: {lost[:4]}'
            for m in (a, b):
                m.close()
            print('K171 exit overwrite: PASS')
        finally:
            slow(False)
            for p in procs:
                if p.poll() is None:
                    p.kill()
            c.stop_all()


if __name__ == '__main__':
    main()
