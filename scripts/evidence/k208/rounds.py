#!/usr/bin/env python3
"""K208 rate: how often does fsync() fail, and after how long, beside another mount's shrinks on a healthy cluster?

Run from the root of a built tree: python3 scripts/evidence/k208/rounds.py ROUNDS [CELLS]   (CELLS default "burst,storm")
Three members on loopback, TCP, no fault hook. Mount A: a 1 GiB file, pwrite() of 1 MiB at one of 8 places, fsync().
Mount B ftruncate()s 4 KiB off the far end of that file, cutting none of A's bytes.
  burst  one round = B shrinks 30 times, 0.2 s apart (K208_GAP_S), while A writes and fsyncs 1 MiB blocks until B is done.
  storm  one round = B shrinks back to back for K208_STORM_S seconds (default 30), while A writes and fsyncs.
Every call is timed and its errno kept. Prints one line per round ("round N cell: calls, longest fsync, errors") and a total
("TOTAL cell: rounds, fsync calls, EIO count, longest, errno counts"). A call that fails does not end the run.
K208_CHUNK=n: one chunk instead: every pwrite() is 128 KiB at chunk n (even n: its lane is in the inode's metadata group, odd:
in the other). Counts the mount's stale REPORT rounds per pwrite(). K208_PREWRITE=1 writes the chunk once before the storm
(else the lane's first use is inside it). K208_CUT_INTO=1: B cuts into the chunk and extends again (negative control).
Mounts A, B, C talk to members 1, 2, 3. Each round line ends with both metadata leaders and the host's 1 min load.
"""
import collections, errno, hashlib, os, re, shutil, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok, mgmt  # noqa: E402

ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 100
CELLS = (sys.argv[2] if len(sys.argv) > 2 else 'burst,storm').split(',')
GAP_S = float(os.environ.get('K208_GAP_S', 0.2))
STORM_S = float(os.environ.get('K208_STORM_S', 30))
STORM_ROUNDS = int(os.environ.get('K208_STORM_ROUNDS', 10))  # a storm cuts thousands of 4 KiB: 100 rounds would outrun the 1 GiB file
MIB, TOP, CUT, SHRINKS, SPOTS = 1 << 20, 1 << 30, 4096, 30, 8
CHUNK = os.environ.get('K208_CHUNK')
SIZE = 1 << 17 if CHUNK else MIB
if not fuse_ok():
    sys.exit('NOTRUN: no /dev/fuse, fusermount3 or efs-fuse')


def where(c):
    """'leaders g0=mN g2=mM, load L': the members leading metadata groups 0 and 2, from `efs-mgmt status`."""
    out = mgmt(c.env, 'status', c.ep(1))[1]
    member = {c.node_id(i): i for i in c.ports}
    led = {g: member[int(n)] for n, rest in re.findall(r'^\s+node (\d+): leads (.*)$', out, re.M)
           for g in re.findall(r'group (\d+) ', rest)}
    return f'leaders g0=m{led.get("0")} g2=m{led.get("2")}, load {os.getloadavg()[0]:.1f}'


def main(c):
    A, B, C = Mount(c, 1, 'a', env=dict(c.env, EFS_REPORT_DBG='1')), Mount(c, 2, 'b'), Mount(c, 3, 'c')
    last = {}  # k: (offset, data) of the pwrite() whose fsync() failed
    stored = {}  # offset: data of the last pwrite() there that returned
    (A.path / 'f').touch()
    fd, cut = os.open(A.path / 'f', os.O_WRONLY), os.open(B.path / 'f', os.O_WRONLY)
    os.ftruncate(fd, TOP)
    state = {'size': TOP, 'k': 0}
    total = {x: {'fsync': 0, 'pwrite': 0, 'shrink': 0, 'longest': 0.0, 'wlong': 0.0, 'slong': 0.0, 'stale': 0, 'stalemax': 0, 'err': collections.Counter(), 'slow': []} for x in CELLS}

    def at(k):
        return int(CHUNK) * SIZE if CHUNK else k % SPOTS * MIB

    def shrink(t):
        state['size'] -= CUT
        s = time.monotonic()
        try:
            if os.environ.get('K208_CUT_INTO'):
                os.ftruncate(cut, at(0) + 4096)
                os.ftruncate(cut, TOP)
            else:
                os.ftruncate(cut, state['size'])
            t['shrink'] += 1
        except OSError as e:
            t['err'][('ftruncate', errno.errorcode[e.errno])] += 1
        t['slong'] = max(t['slong'], time.monotonic() - s)

    def put(t):
        k = state['k'] = state['k'] + 1
        data = hashlib.shake_256(b'k208r-%d' % k).digest(SIZE)
        seen = len(A.text())  # shortcut: rereads the mount log per call; fine for a 30 s round
        s = time.monotonic()
        try:
            os.pwrite(fd, data, at(k))
            n = A.text()[seen:].count('report-stale:')
            t['stale'] += n
            t['stalemax'] = max(t['stalemax'], n)
            t['pwrite'] += 1
            stored[at(k)] = data
            t['wlong'] = max(t['wlong'], time.monotonic() - s)
        except OSError as e:
            d = time.monotonic() - s
            t['err'][('pwrite', errno.errorcode[e.errno])] += 1
            t['wlong'] = max(t['wlong'], d)
            n = A.text()[seen:].count('report-stale:')
            t['stale'] += n
            t['stalemax'] = max(t['stalemax'], n)
            off = at(k)
            r3 = os.open(C.path / 'f', os.O_RDONLY)
            got = os.pread(r3, SIZE, off)
            os.close(r3)
            what = ('all of the previous bytes' if got == stored.get(off, bytes(SIZE)) else
                    'all of the failed call\'s bytes' if got == data else 'NEITHER (mixed or short)')
            print(f'  pwrite() {errno.errorcode[e.errno]} after {d:.2f} s; a third mount then reads {what}', flush=True)
            return 0
        s = time.monotonic()
        try:
            os.fsync(fd)
        except OSError as e:
            t['err'][('fsync', errno.errorcode[e.errno])] += 1
            last['bad'] = (at(k), data)
            t['slow'].append(('EIO', time.monotonic() - s))
        t['fsync'] += 1
        d = time.monotonic() - s
        t['longest'] = max(t['longest'], d)
        if d >= 2:
            t['slow'].append(('ok', d))
        return d

    if os.environ.get('K208_PREWRITE'):
        os.pwrite(fd, bytes(SIZE), at(0))
    for cell in CELLS:
        t = total[cell]
        rounds = STORM_ROUNDS if cell == 'storm' else ROUNDS
        for r in range(1, rounds + 1):
            stop, made, warm = threading.Event(), [0], threading.Event()

            def shrinker():
                end = time.monotonic() + STORM_S
                while not stop.is_set():
                    if cell == 'storm':
                        if time.monotonic() >= end:
                            break
                    elif made[0] >= SHRINKS or stop.wait(GAP_S):
                        break
                    shrink(t)
                    made[0] += 1
                    if made[0] == 20:
                        warm.set()
                warm.set()
            n0, e0, l0 = t['fsync'], sum(t['err'].values()), 0.0
            t['wlong'] = t['slong'] = 0.0  # per round
            t['stale'] = t['stalemax'] = 0
            w0 = t['pwrite']
            th = threading.Thread(target=shrinker)
            th.start()
            try:
                if CHUNK and not os.environ.get('K208_PREWRITE') and r == 1:  # the lane's first use is after real shrinks
                    warm.wait()
                while th.is_alive():
                    l0 = max(l0, put(t))
            finally:
                stop.set()
                th.join()
            if 'bad' in last:  # POSIX view after the EIO: the next fsync(), a third mount's read(), close()
                off, data = last.pop('bad')
                s = time.monotonic()
                if os.environ.get('K208_NORETRY'):  # no second fsync(): close() first, then the third mount reads
                    nxt = 'no second fsync()'
                else:
                    try:
                        os.fsync(fd)
                        nxt = f'next fsync() 0 after {time.monotonic() - s:.2f} s'
                    except OSError as e:
                        nxt = f'next fsync() {errno.errorcode[e.errno]} after {time.monotonic() - s:.2f} s'
                try:
                    os.close(fd)
                    cl = 'close() 0'
                except OSError as e:
                    cl = f'close() {errno.errorcode[e.errno]}'
                r3 = os.open(C.path / 'f', os.O_RDONLY)
                got = os.pread(r3, SIZE, off)
                os.close(r3)
                same = sum(a == b for a, b in zip(got, data))
                fd = os.open(A.path / 'f', os.O_WRONLY)
                print(f'  after EIO at {off}: {nxt}; third mount read {len(got)} bytes, {same} equal to the pwrite(); {cl}', flush=True)
            if not os.environ.get('K208_CUT_INTO'):  # what a third mount sees once both writers are quiet
                r3 = os.open(C.path / 'f', os.O_RDONLY)
                good = sum(os.pread(r3, SIZE, off) == d for off, d in stored.items())
                size = os.fstat(r3).st_size
                os.close(r3)
                print(f'  third mount: {good}/{len(stored)} written places read back, size {size} '
                      f'({"as" if size == state["size"] else "NOT as"} the last ftruncate())', flush=True)
            print(f'round {r} {cell}: {t["fsync"] - n0} fsync, longest {l0:.3f} s, longest pwrite {t["wlong"]:.3f} s, '
                  f'{made[0]} shrinks, longest ftruncate {t["slong"]:.3f} s, '
                  f'errors {sum(t["err"].values()) - e0}, {t["pwrite"] - w0} pwrite, stale rounds {t["stale"]} (most in one pwrite {t["stalemax"]}), {where(c)}', flush=True)
    for cell in CELLS:
        t = total[cell]
        print(f'TOTAL {cell}: rounds {STORM_ROUNDS if cell == "storm" else ROUNDS}, fsync {t["fsync"]}, pwrite {t["pwrite"]}, shrinks {t["shrink"]}, longest fsync '
              f'{t["longest"]:.3f} s, errors {dict(t["err"])}, fsync of 2 s or more {[(a, round(b, 2)) for a, b in t["slow"]][:20]}', flush=True)
    for f in (fd, cut):
        try:
            os.close(f)
        except OSError as e:
            print(f'close(): {e.strerror}')


work = Path(tempfile.mkdtemp(prefix='efs-k208r-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = Cluster(work, 'k208r', [1, 2, 3], env)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3], 3)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.leader_placement(1)
    print(f'mounts a=m1 b=m2 c=m3; {where(c)}', flush=True)
    main(c)
    n = collections.Counter(m for p in c.dir.glob('*.log') for m in re.findall(r'k208: site=(\S+) .*ok=(\d)', p.read_text(errors='replace')))
    print('member epoch checks (site, accepted):', dict(sorted(n.items())), flush=True)
    text = ''.join(p.read_text(errors='replace') for p in c.dir.glob('n*.log'))
    print(f'log lines over three members: {text.count("k208: sweep ")} sweep starts, {text.count("k208: retire ")} retires', flush=True)
finally:
    c.stop_all()
    print(f'logs in {c.dir}', flush=True)
