#!/usr/bin/env python3
"""K589 mounted: a member stopped in order while it forwards a PUT ticket ADMIT must not fail the writer's fsync().

Three members. Member 3 leads both groups and a mount writes once, so it asks member 3. Leadership moves to member 1,
member 1 is frozen (SIGSTOP: it answers nothing), the program writes and calls fsync(): member 3 forwards the ADMIT and
waits. SIGTERM then ends member 3, which cuts that forward (K268). Member 1 is continued once member 3 has exited.

PASS (exit 0): member 3 logged the cut and fsync() returned 0. RED (exit 1): fsync() failed. NOTRUN (exit 77): no
forward was cut. A build without the repair prints no cut line: its failure is the red.

Built tree (make all tests/faults/efsd), EFS_STORE_ROOT set to the run's directory on the data volume:
    python3 scripts/evidence/k589/stop_fsync_cell.py
"""
import errno, os, re, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

# Its own process: a driver holding descriptors on the mount stalls its own Popen (K395).
WRITER = r'''
import errno, os, sys, time
fd = os.open(sys.argv[1], os.O_CREAT | os.O_RDWR, 0o644)
os.pwrite(fd, b'a' * 4096, 0); os.fsync(fd)
print('ready', flush=True)
sys.stdin.readline()
start = time.monotonic()
try:
    os.pwrite(fd, b'b' * 4096, 0); os.fsync(fd); got = '0'
except OSError as e:
    got = errno.errorcode[e.errno]
print('fsync %s after %d ms' % (got, (time.monotonic() - start) * 1000), flush=True)
try:
    ok = os.pread(fd, 4096, 0) == b'b' * 4096
except OSError as e:
    ok = errno.errorcode[e.errno]
print('read back %s' % ok, flush=True)
'''


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k589-', dir=os.environ.get('TMPDIR')))
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    c = k.Cluster(work, 'c', [1, 2, 3], env)
    frozen = writer = None
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1)
        c.wait_members([1, 2, 3], 3)
        k.place_leaders(c, 3)
        m = k.Mount(c, 3, 'w', env=env)
        writer = subprocess.Popen([sys.executable, '-c', WRITER, str(m.path / 'f')], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)
        assert writer.stdout.readline() == 'ready\n'
        k.place_leaders(c, 1)
        frozen = c.procs[1]
        frozen.send_signal(signal.SIGSTOP)
        writer.stdin.write('go\n')
        writer.stdin.flush()
        time.sleep(0.5)
        leaving = c.procs.pop(3)
        print(f'SIGTERM pid={leaving.pid}', flush=True)
        leaving.send_signal(signal.SIGTERM)
        rc = leaving.wait(timeout=60)
        frozen.send_signal(signal.SIGCONT)
        print(f'member 3 exited rc={rc}; member 1 continued', flush=True)
        said = writer.communicate(timeout=120)[0]
        print(said, end='')
        cut = [x for x in c.last_run(3).splitlines() if 'forward-cut' in x and 'why=stop' in x]
        for x in cut:
            print('member 3:', x[:200])
        for x in m.logp.read_text(errors='replace').splitlines():
            if re.search(r'put-ticket|reply-eio|I/O error', x):
                print('mount:', x[:200])
        m.close()
        if 'fsync 0 ' not in said or 'read back True' not in said:
            print('K589 cell RED: fsync() or read() failed')
            return 1
        if not cut:
            print('K589 cell NOTRUN: no forward was cut')
            return 77
        print('K589 cell PASS: the forward was cut and fsync() returned 0')
        return 0
    finally:
        if frozen and frozen.poll() is None:
            frozen.send_signal(signal.SIGCONT)
        if writer and writer.poll() is None:
            writer.kill()
        c.stop_all()
        print(f'logs: {work}')


if __name__ == '__main__':
    sys.exit(main())
