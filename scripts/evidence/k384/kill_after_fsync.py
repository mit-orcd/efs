#!/usr/bin/env python3
"""kill_after_fsync.py [N]: K384 mounted attempt. N times: two mounts write different ranges of one chunk (so mount A's
REPORT goes STALE and replays) while A also writes many files; A write()s, fsync()s and is SIGKILLed as fsync() returns;
mount B reads the bytes back. Run from the root of a built tree, EFS_STORE_ROOT and TMPDIR under /data1/efs/runs/<run>.
Exit 0: every acknowledged byte was there. No hit does not show the defect absent (the window is small)."""
import collections, os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import MGMT, Cluster, Mount

N = int(sys.argv[1]) if len(sys.argv) > 1 else 100
work = Path(tempfile.mkdtemp(prefix='efs-k384-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')} | {'EFS_DCACHE_TRACE': '1'}
c = Cluster(work, 'k384', [1, 2, 3], env)
lost, seen = [], collections.Counter()


def churn(root, stop):
    """Files kept open and overwritten (their landed PUTs stay marked), and an open()+close() per write: each close counts
    towards the mount's whole-mount batch flush."""
    fds = []
    try:
        fds = [os.open(root / f'bg{i}', os.O_WRONLY | os.O_CREAT, 0o644) for i in range(16)]
        i = 0
        while not stop.is_set():
            os.pwrite(fds[i % 16], b'x' * 131072, 0)
            os.close(os.open(root / 'closer', os.O_RDONLY | os.O_CREAT, 0o644))
            i += 1
            time.sleep(0.002)
    except OSError:
        pass
    for fd in fds:
        ignore(os.close, fd)


def mgmt(*a):
    return subprocess.run([str(MGMT), a[0], c.ep(2), *a[1:]], capture_output=True, text=True, timeout=60)


def fence(mount_log):
    """P25: a killed mount keeps its cache rights (on the file and on the directory) until an operator fences its
    session; the session is the one it logged at start."""
    uuid = re.search(r'session uuid=([0-9a-f]{32})', mount_log).group(1)
    r = mgmt('raft-session', 'fence', uuid)
    assert r.returncode == 0, (r.stdout, r.stderr)


def ignore(fn, *a):
    try:
        fn(*a)
    except OSError:
        pass


try:
    c.start(1, quota='4G')
    for i in (2, 3):
        c.start(i, join=1, quota='4G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    b = Mount(c, 2, 'b')
    for it in range(N):
        a = Mount(c, 1, f'a{it}')
        stop = threading.Event()
        t = threading.Thread(target=churn, args=(a.path, stop))
        t.start()
        time.sleep(0.1)  # let the load start
        fa = os.open(a.path / f't{it}', os.O_WRONLY | os.O_CREAT, 0o644)
        os.pwrite(fa, b'A' * 65536, 0)
        os.fsync(fa)
        fb = os.open(b.path / f't{it}', os.O_WRONLY)
        os.pwrite(fb, b'B' * 4096, 8192)
        os.fsync(fb)
        os.close(fb)
        os.pwrite(fa, b'C' * 4096, 32768)
        os.fsync(fa)
        ino = os.fstat(fa).st_ino
        a.closing = True  # the harness's watchdog: this death is arranged
        a.p.kill()
        a.p.wait()
        stop.set()
        ignore(os.close, fa)
        t.join()
        fence(a.text())
        seen['fenced'] += 1
        killed, errors = time.monotonic(), 0
        while True:  # an EIO here is not the loss
            try:
                with open(b.path / f't{it}', 'rb') as f:
                    got_c, got_b = os.pread(f.fileno(), 4096, 32768), os.pread(f.fileno(), 4096, 8192)
                break
            except OSError as e:
                errors += 1
                if time.monotonic() - killed > 90:
                    raise
                time.sleep(1)
        if errors:
            seen['read-eio'] += errors
            print(f'iteration {it}: {errors} read errors, readable after {time.monotonic() - killed:.0f} s', flush=True)
        if got_c != b'C' * 4096 or got_b != b'B' * 4096:
            lost.append((it, len(got_c), got_c[:1], len(got_b), got_b[:1]))
            print('LOST', lost[-1], flush=True)
        log = a.text()
        seen.update(re.findall(r'\b(report-[a-z-]+) ', log))
        whole = re.findall(r'report ino=(\d+) ci=\d+ only=0 ', log)  # chunk records sent by a whole-mount REPORT
        seen['whole-mount-chunk-records'] += len(whole)
        seen['iterations-target-in-whole-mount'] += str(ino) in whole
        a.close()
    b.close()
finally:
    c.stop_all()
print(f'K384-ATTEMPT iterations={N} lost={len(lost)} report-lines={dict(seen)}')
sys.exit(1 if lost else 0)
