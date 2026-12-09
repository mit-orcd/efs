#!/usr/bin/env python3
"""K280 trace: run.py against a tree built with trunc_probe.py. Every run keeps its `k280 ...` step lines (from the mount's
log) and the strace of ftruncate/fsync in MOUNTS/k280-N.txt; STOP_AFTER=N ends the series after N failed runs.
EFS_STORE_ROOT is STORE/rN per run (tests/store_root.py), work directories are under MOUNTS.
Original run.py text: repeat uutils dd of 2 GiB to a new file until WANT runs passed idle and WANT under load, or HOURS ran out.
usage: run.py TREE STORE MOUNTS SRC [WANT [HOURS]]. TREE is an unmodified built tree; STORE a new directory on the data
volume; MOUNTS a new directory. Every run: a new cluster of three loopback members on TCP, a new mount, `strace -f -tt`
of dd, SHA-256 read back on a second new mount. Idle: load below 12 and disk full-stall below 10%. Otherwise a loaded
run: busy loops top the load up to about 68 and two synchronous writers run in STORE. Logs of a run that fails are kept
in MOUNTS/fail-N, with what the file held and whether the failed call succeeds when repeated. IDLE_ONLY=1: no load
is made and a run starts whenever the load is below 12, whatever the disk stall (which each line records)."""
import hashlib, os, re, shutil, subprocess, sys, time, traceback
from pathlib import Path

MB = 1 << 20


def load():
    return os.getloadavg()[0]


def stall():
    return float(re.search(r'full avg10=\S+ avg60=(\S+)', Path('/proc/pressure/io').read_text()).group(1))


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while b := f.read(8 * MB):
            h.update(b)
    return h.hexdigest()


class Load:
    """My own processes only; each ends by itself after 15 minutes if this driver dies."""
    def __init__(self, store):
        self.store, self.spin, self.disk = store, [], []

    def start(self, argv):
        return subprocess.Popen(['timeout', '900', 'sh', '-c', argv], stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True)

    def up(self):
        self.down()
        kind = os.environ.get('LOAD', 'both')  # cpu, disk or both; SPIN=n fixed busy loops, DISKW=n dsync writers
        n = int(os.environ.get('SPIN', max(0, min(64, 68 - int(load()))))) if kind in ('cpu', 'both') else 0
        self.spin = [self.start('while :; do :; done') for _ in range(n)]
        w = int(os.environ.get('DISKW', 2)) if kind in ('disk', 'both') else 0
        self.disk = [self.start('while :; do dd if=/dev/zero of=%s/load%d bs=1M count=256 oflag=dsync; done'
                                % (self.store, i)) for i in range(w)]
        return n

    def down(self):
        for p in self.spin + self.disk:
            if p.poll() is None:
                os.killpg(p.pid, 9)
            p.wait()
        self.spin, self.disk = [], []
        for f in self.store.glob('load*'):
            f.unlink()


def calls(trace):
    """dd's output descriptor: bytes written before the first failed call, and the failed calls."""
    done, bad = 0, []
    for line in trace.read_text(errors='replace').splitlines():
        if '= -1 E' in line:
            bad.append((done, line[:200]))
        m = re.search(r'(?: write\((?!2,)\d+, |<\.\.\. write resumed).*= (\d+) <', line)  # all but stderr
        if m and not bad:
            done += int(m.group(1))
    return done, bad


def keep_k280(mnt, mounts, n):
    """The probe's step lines and the traced ftruncate/fsync/close calls of run n, in time order (wall clock)."""
    out = []
    for x in mnt.glob('*.log'):
        out += [l.rstrip() for l in x.read_text(errors='replace').splitlines() if ' k280 ' in l or 'flush-' in l or 'report-' in l]
    for l in (mnt / 'strace').read_text(errors='replace').splitlines():
        if 'ftruncate' in l or 'fsync' in l or 'fdatasync' in l or '= -1 E' in l:
            out.append('strace ' + l)
    (mounts / ('k280-%d.txt' % n)).write_text('\n'.join(out) + '\n')


def examine(m, f, src, done, bad, say):
    """After a failure, on the writer's mount: what the file holds and whether the call succeeds again."""
    size = f.stat().st_size if f.exists() else -1
    wrong = []
    if size > 0:
        with open(f, 'rb') as a, open(src, 'rb') as b:
            off = 0
            while x := a.read(MB):
                if x != b.read(len(x)):
                    wrong.append(off // MB)
                off += len(x)
    say('  file size %d, MiB blocks that differ from the source: %d %s' % (size, len(wrong), wrong[:20]))
    try:
        fd = os.open(f, os.O_WRONLY)
        try:
            if any(' write(' in l or '<... write' in l for _, l in bad):
                with open(src, 'rb') as b:
                    b.seek(done)
                    say('  retry pwrite at %d: %d' % (done, os.pwrite(fd, b.read(MB), done)))
            for _, line in bad:
                m = re.search(r'ftruncate\(\d+, (\d+)', line)
                if m:
                    t = time.time()
                    os.ftruncate(fd, int(m.group(1)))
                    say('  retry ftruncate %s: 0 after %.1fs' % (m.group(1), time.time() - t))
            os.fsync(fd)
            say('  retry fsync: 0')
        finally:
            os.close(fd)
            say('  retry close: 0')
    except OSError as e:
        say('  retry failed: %s' % e)


def one(n, mode, tree, store, mounts, src, want_sha, say):
    import k33_daemons
    from k33_daemons import Cluster, Mount
    k33_daemons.EFSD, k33_daemons.FUSE = tree / 'efsd', tree / 'efs-fuse'
    sroot, work, mnt = store / ('r%d' % n), mounts / ('w%d' % n), mounts / ('r%d' % n)
    sroot.mkdir()
    work.mkdir()
    mnt.mkdir()
    env = dict(os.environ, EFS_TRANSPORT='tcp', EFS_STORE_ROOT=str(sroot))
    os.environ['EFS_STORE_ROOT'] = str(sroot)
    c, ok = Cluster(work, 'c', [1, 2, 3], env), False

    def mount(name):
        real, c.dir = c.dir, mnt
        try:
            return Mount(c, 1, name, env=env)
        finally:
            c.dir = real

    try:
        c.start(1, quota='20G'); c.start(2, join=1, quota='20G'); c.start(3, join=1, quota='20G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members', timeout=180)
        a = mount('a')
        f, trace = a.path / 'f0', mnt / 'strace'
        l0, s0, t0 = load(), stall(), time.time()
        p = subprocess.run(['strace', '-f', '-tt', '-T', '-qq', '-e', 'trace=write,pwrite64,ftruncate,fsync,fdatasync,close',
                            '-o', str(trace), 'dd', 'if=%s' % src, 'of=%s' % f, 'bs=1M', 'count=2048', 'conv=fsync',
                            'status=none'], capture_output=True, text=True)
        took = time.time() - t0
        done, bad = calls(trace)
        b = mount('b')
        try:
            got = sha(b.path / 'f0')
        except OSError as e:
            got = 'read failed: %s' % e
        b.close()
        try:
            keep_k280(mnt, mounts, n)
        except OSError as e:
            say('  k280 keep failed: %s' % e)
        ok = p.returncode == 0 and got == want_sha and not bad
        say('run %d %-6s %s exit %d %.0fs written %d failed-calls %d sha %s | load %.0f->%.0f stall %.0f->%.0f | %s' % (
            n, mode, time.strftime('%H:%M:%SZ', time.gmtime(t0)), p.returncode, took, done, len(bad),
            'equal' if got == want_sha else got[:60], l0, load(), s0, stall(), 'PASS' if ok else 'FAIL'))
        if not ok:
            say('  dd stderr: %s' % p.stderr.strip()[:300])
            for off, line in bad[:10]:
                say('  after %d bytes: %s' % (off, line))
            examine(a, f, src, done, bad, say)
    except KeyboardInterrupt:
        if not c.dead:
            raise
        ok = None
        say('run %d %-6s HARNESS %s' % (n, mode, c.dead))
    except Exception:
        ok = None
        say('run %d %-6s HARNESS %s' % (n, mode, traceback.format_exc()[-600:].replace('\n', ' | ')))
    finally:
        c.stop_all()
        if not ok:
            keep = mounts / ('fail-%d' % n)
            keep.mkdir()
            for x in list(mnt.glob('*.log')) + list(mnt.glob('strace')) + list((work / 'c').glob('*.log')):
                shutil.copy(x, keep / x.name)
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(sroot, ignore_errors=True)
    return ok


def main(tree, store, mounts, src, want, hours):
    sys.path.insert(0, str(tree / 'tests'))
    store.mkdir()
    mounts.mkdir()
    out = open(mounts / 'results.log', 'a')

    def say(s):
        print(s, file=out, flush=True)

    want_sha, gen = sha(src), Load(store)
    idle_only = os.environ.get('IDLE_ONLY')
    fails = 0
    count, n, end = {'idle': 0, 'loaded': want if idle_only else 0}, 0, time.time() + hours * 3600
    say('source sha256 %s, want %d of each' % (want_sha, want))
    try:
        while min(count.values()) < want and time.time() < end:
            gen.down()
            quiet = load() < 12 and (idle_only or stall() < 10) and not os.environ.get('LOAD')
            mode = 'idle' if quiet and count['idle'] < want else 'loaded'
            if mode == 'loaded' and count['loaded'] >= want:
                time.sleep(60)
                continue
            if mode == 'loaded':
                gen.up()
                time.sleep(45)  # let the one-minute load average follow
            n += 1
            res = one(n, mode, tree, store, mounts, src, want_sha, say)
            if res is not None:
                count[mode] += 1
            if res is False:
                fails += 1
                if fails >= int(os.environ.get('STOP_AFTER', '3')):
                    break
            say('counts %s' % count)
    finally:
        gen.down()
        say('done %s' % count)


if __name__ == '__main__':
    a = sys.argv[1:]
    main(*(Path(x).resolve() for x in a[:4]), int(a[4]) if len(a) > 4 else 30, float(a[5]) if len(a) > 5 else 8)
