#!/usr/bin/env python3
"""K387 count cell: does a mount's connection pool stick under mixed load? A count, not a rate.

count.py TREE ARM      (TREE built with make efs-fuse efsd efs-mgmt; env EFS_STORE_ROOT, TMPDIR; SECS=300)
Three members on loopback TCP and one mount. 8 GiB file written, mount replaced (cold cache), then for SECS:
32 threads reading 128 KiB at random offsets, 32 reading every 12th 128 KiB, each dropping what it read from the
page cache, and 32 writers (own file, 4 MiB then fsync, wrapping at 256 MiB). Every 0.2 s the established TCP
connections of the mount to each member's port are counted from /proc: an arm whose peak never reaches the pool's 64
answers nothing (NOTRUN). Prints one JSON line.
It also lists every write() call over 1 s (wall-clock start, seconds), counts the mount's dcache-pressure lines, and
measures the cores used by processes outside this run (their command line does not name the run directory): it waits
up to 10 minutes for that to be at most 6 before it starts, and reports it at the start and half way."""
import json, os, random, re, subprocess, sys, tempfile, threading, time
from pathlib import Path

tree, arm = Path(sys.argv[1]).resolve(), sys.argv[2]
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

k.EFSD, k.FUSE, k.MGMT = tree / 'efsd', tree / 'efs-fuse', tree / 'efs-mgmt'
env = dict(os.environ, EFS_TRANSPORT='tcp')
SECS, SIZE, MIB, CHUNK = int(os.environ.get('SECS', '300')), 8 << 30, 1 << 20, 128 << 10
work = Path(tempfile.mkdtemp(prefix='k387p-', dir=os.environ['TMPDIR']))
c = k.Cluster(work, 'c', [1, 2, 3], env)
longest, ops, errors = {'read': 0.0, 'fsync': 0.0, 'write': 0.0}, {'read': 0, 'fsync': 0, 'write': 0}, {}
lock = threading.Lock()


slow = []


def others():
    """cores used over 5 s by processes that are not this run's"""
    run = str(tree.parent).encode()

    def ticks():
        got = {}
        for d in os.listdir('/proc'):
            if d.isdigit():
                try:
                    if run not in Path('/proc/%s/cmdline' % d).read_bytes():
                        f = Path('/proc/%s/stat' % d).read_text().rsplit(')', 1)[1].split()
                        got[d] = int(f[11]) + int(f[12])
                except OSError:
                    pass
        return got

    a = ticks()
    time.sleep(5)
    b = ticks()
    return round(sum(b[d] - a[d] for d in b if d in a) / os.sysconf('SC_CLK_TCK') / 5, 1)


def timed(kind, call, *a):
    begun = time.time()
    t = time.monotonic()
    try:
        r = call(*a)
    except OSError as e:
        r = None
        with lock:
            errors[kind, e.errno] = errors.get((kind, e.errno), 0) + 1
    t = time.monotonic() - t
    with lock:
        ops[kind] += 1
        longest[kind] = max(longest[kind], t)
        if kind == 'write' and t > 1:
            slow.append((time.strftime('%H:%M:%S', time.gmtime(begun)), round(t, 3)))
    return r


def watch(pid, ports, peak, stop):
    """no child process here: one would flush, and wait for, every file this driver holds on the mount"""
    while not stop.wait(0.2):
        inodes = set()
        for fd in os.listdir('/proc/%d/fd' % pid):
            try:
                link = os.readlink('/proc/%d/fd/%s' % (pid, fd))
            except OSError:
                continue
            if link.startswith('socket:['):
                inodes.add(link[8:-1])
        now = dict.fromkeys(ports, 0)
        for line in Path('/proc/net/tcp').read_text().splitlines()[1:]:
            f = line.split()
            port = int(f[2].split(':')[1], 16)
            if f[3] == '01' and port in now and f[9] in inodes:
                now[port] += 1
        for port, n in now.items():
            peak[port] = max(peak.get(port, 0), n)


def reader(path, n, stop):
    fd = os.open(path, os.O_RDONLY)
    rng, step = random.Random(n), n % 12
    while not stop.is_set():
        if n < 32:
            off = rng.randrange(SIZE // CHUNK) * CHUNK
        else:
            off = (((n - 32) * (SIZE // 32) // CHUNK) + step) * CHUNK % SIZE
            step += 12
            if step * CHUNK >= SIZE // 32:
                step %= 12
        got = timed('read', os.pread, fd, CHUNK, off)
        if got is not None and len(got) != CHUNK:
            with lock:
                errors['read', 'short'] = errors.get(('read', 'short'), 0) + 1
        os.posix_fadvise(fd, off, CHUNK, os.POSIX_FADV_DONTNEED)
    os.close(fd)


def writer(path, stop):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
    buf, at = os.urandom(MIB), 0
    while not stop.is_set():
        for _ in range(4):
            timed('write', os.pwrite, fd, buf, at)
            at = (at + MIB) % (256 * MIB)
        timed('fsync', os.fsync, fd)
    os.close(fd)


waited = time.monotonic()
other0 = others()
while other0 > 6 and time.monotonic() - waited < 600:
    time.sleep(20)
    other0 = others()
try:
    for i in (1, 2, 3):
        c.start(i, join=1 if i > 1 else None, quota='300G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=180)
    c.wait_voters([1, 2, 3], lambda i, v: v == {0: (1, 7), 2: (1, 7)}, timeout=180)
    k.place_leaders(c, 1)
    m = k.Mount(c, 1, 'fill')
    block = os.urandom(MIB)
    with open(m.path / 'big', 'wb') as f:
        for _ in range(SIZE // MIB):
            f.write(block)
        f.flush()
        os.fsync(f.fileno())
    subprocess.run(['fusermount3', '-u', str(m.path)], check=True)
    m.p.wait(timeout=120)
    m = k.Mount(c, 1, 'load')
    stop = threading.Event()
    ts = [threading.Thread(target=reader, args=(m.path / 'big', n, stop), daemon=True) for n in range(64)]
    ts += [threading.Thread(target=writer, args=(m.path / ('w%d' % n), stop), daemon=True) for n in range(32)]
    peak = {}
    ts += [threading.Thread(target=watch, args=(m.p.pid, [c.ports[i] for i in (1, 2, 3)], peak, stop), daemon=True)]
    begun = time.monotonic()
    for t in ts:
        t.start()
    time.sleep(SECS / 2)
    other1 = others()
    time.sleep(max(0, SECS / 2 - 5))
    stop.set()
    for t in ts:
        t.join(timeout=600)
    hung = sum(t.is_alive() for t in ts)
    ran = time.monotonic() - begun
    text = m.logp.read_text(errors='replace')
    reached = [int(x) for x in re.findall(r'checkout deadline reached \(pool=\d+ per node; timeout #(\d+)\)', text)]
    more = sum(int(x) for x in re.findall(r'put_fragments: (\d+) more degraded acknowledgements', text))
    print(json.dumps(dict(
        arm=arm, secs=round(ran), writes_over_1s=slow, pressure_lines=text.count('dcache-pressure '),
        others_cores=[other0, other1], busy=max(other0, other1) > 6, peak_conns=[peak.get(c.ports[i], 0) for i in (1, 2, 3)],
        pool_filled=max(peak.values(), default=0) >= 64, hung_threads=hung, checkout_lines=len(reached),
        checkout_timeouts_at_least=max(reached, default=0),
        degraded_acks=len(re.findall(r': degraded acknowledgement', text)) + more,
        longest_s={x: round(v, 3) for x, v in longest.items()}, ops=ops,
        errors={'%s errno %s' % x: v for x, v in errors.items()}, mount_log=str(m.logp))), flush=True)
    subprocess.run(['fusermount3', '-u', str(m.path)], check=not hung)
    print('DONE-ok')
finally:
    c.stop_all()
