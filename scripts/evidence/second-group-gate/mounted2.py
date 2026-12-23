"""K410 mounted check. Run in a scratch tree whose efsd turns every utimens COMMIT into ABORT while $K410_FLAG exists."""
import errno, os, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons as k

FLAG = Path(os.environ['K410_FLAG'])


def row(p):
    s = os.stat(p)
    return (s.st_size, s.st_mtime_ns, s.st_atime_ns, s.st_ctime_ns, s.st_mode, s.st_uid, s.st_gid)


def call(path, value):
    t = time.monotonic()
    try:
        os.utime(path, (value, value))
        e = '0'
    except OSError as x:
        e = errno.errorcode[x.errno]
    return e, round(time.monotonic() - t, 1)


work = Path(tempfile.mkdtemp(prefix='efs-k410m-', dir=os.environ['TMPDIR']))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)
try:
    FLAG.unlink(missing_ok=True)
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=15)
    m1 = k.Mount(c, 1, 'mnt1')
    m2 = k.Mount(c, 2, 'mnt2')
    f1, f2 = m1.path / 'd' / 'f', m2.path / 'd' / 'f'
    (m1.path / 'd').mkdir()
    with open(f1, 'wb') as f:
        for i in range(8):
            os.pwrite(f.fileno(), b'a' * 4096, i * 131072)
        os.fsync(f.fileno())
    print('plain utimens', call(f1, 1000000000), flush=True)

    before = (row(f1), row(f2))
    FLAG.touch()
    print('A refused, nothing moves', call(f1, 1100000000), flush=True)
    after = (row(f1), row(f2))
    print('A stat unchanged on both mounts', before == after, before[1], after[1], flush=True)

    stop = threading.Event()
    wrote = [0, 0]

    def writer():
        fd = os.open(f2, os.O_RDWR)
        while not stop.wait(2):
            try:
                os.pwrite(fd, b'b' * 4096, (wrote[0] % 8) * 131072)
                os.fsync(fd)
                wrote[0] += 1
            except OSError:
                wrote[1] += 1
        os.close(fd)

    w = threading.Thread(target=writer)
    w.start()
    lift = threading.Timer(70, FLAG.unlink)
    lift.start()
    print('B refused for 70 s beside a writer', call(f1, 1200000000), 'writes ok/failed', wrote, flush=True)
    stop.set()
    w.join()
    lift.cancel()
    FLAG.unlink(missing_ok=True)
    print('after', call(f1, 1300000000), os.stat(f2).st_mtime == 1300000000, flush=True)
    def refused():
        return int(subprocess.run('grep -rhao k410-forced-refusal %s %s/c-* | wc -l' % (work, os.environ['EFS_STORE_ROOT']), shell=True, capture_output=True, text=True).stdout)

    def mode(p):
        return oct(os.stat(p).st_mode & 0o7777)

    os.chmod(f1, 0o644)
    FLAG.touch()
    t = time.monotonic()
    try:
        os.chmod(f1, 0o600); e = '0'
    except OSError as x:
        e = errno.errorcode[x.errno]
    print('C chmod refused', e, round(time.monotonic() - t, 1), 'mode', mode(f1), mode(f2), flush=True)

    for name, op in (('chmod', 'os.chmod(p, 0o600)'), ('utimens', 'os.utime(p, (7, 7))')):
        before = (row(f1), row(f2))
        child = subprocess.Popen([sys.executable, '-c', 'import os,sys; p=sys.argv[1]; ' + op, str(f1)])
        time.sleep(5)
        print('D', name, 'still waiting after 5 s', child.poll() is None, flush=True)
        t = time.monotonic()
        child.send_signal(signal.SIGKILL)
        child.wait(60)
        gone = round(time.monotonic() - t, 2)
        n = refused(); time.sleep(3)
        print('D', name, 'killed: returned in', gone, 's rc', child.returncode, 'refusals after', n, refused(), 'unchanged', before == (row(f1), row(f2)), flush=True)

    # A signal the caller handles does not end the call.
    child = subprocess.Popen([sys.executable, '-c', 'import os,signal,sys; signal.signal(signal.SIGUSR1, lambda *a: None); os.chmod(sys.argv[1], 0o640)', str(f1)])
    time.sleep(5)
    child.send_signal(signal.SIGUSR1)
    time.sleep(3)
    print('E handled signal: still waiting', child.poll() is None, flush=True)
    FLAG.unlink()
    child.wait(60)
    print('E after the flag is lifted rc', child.returncode, 'mode', mode(f1), mode(f2), flush=True)

    # The same file, this mount and the other, after the kills.
    os.chmod(f1, 0o604)
    fd = os.open(f2, os.O_RDWR); os.pwrite(fd, b'c' * 4096, 0); os.fsync(fd); os.close(fd)
    print('F next calls ok', mode(f2), call(f1, 1400000000), flush=True)
finally:
    FLAG.unlink(missing_ok=True)
    c.stop_all()
