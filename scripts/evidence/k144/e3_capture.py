#!/usr/bin/env python3
"""e3_capture.py [MEMBERS]: tests/test_e3_catchup.py unchanged, plus a capture on the wrong-read branch only (K144).

Run from the root of a built tree. The test's source is read and extended in two places: Load.run() notes every name it
is about to write, and read_check(), when a read returns bytes that differ from the acknowledged payload, writes the
bytes first to <work>/k144-hit/N.got; N.json then gets the differing ranges, stat() of the name on every live mount
(and whether the inode numbers differ), a second read on the same mount, a read through every other live mount, every
member's raft-status, every mount's `inode-rpc: retry` and `why=recv` log lines and, for the first five hits, whose
bytes they are (classify.py against every name noted), how many bytes the returned buffer has before its next 4096
boundary (page_remainder), the read's start and end, and the last 64 child processes this process started (any of them
forks: fork_read.py), with those that overlap the read. The test then fails as before and keeps its work directory
(stores, member and mount logs). While reads are right only names are noted and nothing is printed.
To prove the capture works (the run then fails): K144_FORCE=1 flips one byte of the first read compared;
K144_FORCE=other instead answers a read with the bytes of the file read before it, which classify.py must name.

Aimed at the Nov 30 hit's shape, all off unless set:
K144_SHAPE=N        after each restart, before the test's own prober, N fresh mounts one after another on the restarted
                    member, each reading two files at a time, each pair twice (a, b, a, b): the first 6 acknowledged
                    files (the ones written before the stop, so with fragments on that member) three times over, then
                    the newest 12; a wrong read fails the run as in the test.
K144_SHAPE_FORK=1   while those mounts read, a second thread runs the test's `efs-mgmt raft-status` in a loop (the test
                    itself starts no process during them).
K144_PROBE_FUSE=P   those mounts and the test's probe mount run program P instead of ./efs-fuse (a sanitizer build, or a
                    script that traces it)."""
import collections, errno, json, os, subprocess, sys, threading, time, traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from classify import classify  # noqa: E402

forks = collections.deque(maxlen=64)  # [start, end, program, thread] of every child this process starts
_execute_child = subprocess.Popen._execute_child


def k144_execute_child(self, args, *a, **kw):
    rec = [time.time(), None, os.path.basename(str(args if isinstance(args, str) else args[0])),
           threading.current_thread().name]
    forks.append(rec)
    try:
        return _execute_child(self, args, *a, **kw)
    finally:
        rec[1] = time.time()


subprocess.Popen._execute_child = k144_execute_child

test = Path.cwd() / 'tests' / 'test_e3_catchup.py'
source = test.read_text()
anchor = '    want = k.payload(name, sz(name))\n    if got == want:\n        return None\n'
assert source.count(anchor) == 1, 'read_check() changed: update the anchor'
source = source.replace(anchor, '    want = k.payload(name, sz(name))\n    got = k144_force(got)\n'
                                '    recent = k144_seen(m.path.name, name)\n    if got == want:\n        return None\n'
                                '    k144_capture(m, name, got, want, recent, window)\n')
anchor = '        got = (m.path / name).read_bytes()\n    except OSError as e:\n        return e.errno\n    want ='
assert source.count(anchor) == 1, 'read_check() changed: update the anchor'
source = source.replace(anchor, '        t0 = time.time()\n        got = (m.path / name).read_bytes()\n'
                                '        window = (t0, time.time())\n    except OSError as e:\n        return e.errno\n    want =')
anchor = "        probe = k.Mount(c, victim, f'mp{r}')\n"
assert source.count(anchor) == 1, 'round_() changed: update the anchor'
source = source.replace(anchor, "        k144_shape(c, victim, r, load)\n        probe = k144_mount(c, victim, f'mp{r}')\n")
anchor = "            name = f'{self.rnd}/w{w}-{n:05d}'\n"
assert source.count(anchor) == 1, 'Load.run() changed: update the anchor'
source = source.replace(anchor, anchor + '            k144_names.append(name)\n')
names = []  # every name a writer set out to write, all rounds
history = collections.defaultdict(lambda: collections.deque(maxlen=64))  # mount -> names it read, oldest first
history_lock = threading.Lock()


def k144_seen(mount, name):
    with history_lock:
        before = list(history[mount])
        history[mount].append(name)
    return before

lock = threading.Lock()
count = [0]
forced = [False]
last = [None]


def k144_force(got):
    mode = os.environ.get('K144_FORCE')
    if not mode or forced[0] or not got:
        return got
    if mode == 'other':
        before, last[0] = last[0], got
        if before is None or before == got:
            return got
        forced[0] = True
        return before
    forced[0] = True
    return bytes([got[0] ^ 1]) + got[1:]


def ranges(a, b):
    """[start, end) of every run of differing bytes, runs closer than 16 bytes merged; at most 64"""
    out, n = [], min(len(a), len(b))
    for lo in range(0, n, 4096):
        if a[lo:lo + 4096] == b[lo:lo + 4096]:
            continue
        for i in range(lo, min(lo + 4096, n)):
            if a[i] != b[i]:
                if out and i - out[-1][1] < 16:
                    out[-1][1] = i + 1
                else:
                    out.append([i, i + 1])
        if len(out) > 64:
            break
    if len(a) != len(b):
        out.append([n, max(len(a), len(b))])
    return out[:65]


def k144_mount(c, node, name):
    """k.Mount with K144_PROBE_FUSE as the program, if set; only the main thread mounts."""
    k = G['k']
    real, other = k.FUSE, os.environ.get('K144_PROBE_FUSE')
    if other:
        k.FUSE = Path(other)
    try:
        return k.Mount(c, node, name)
    finally:
        k.FUSE = real


def pairs(names):
    """a, b, a, b, c, d, c, d, ...; a last odd name twice"""
    out = []
    for i in range(0, len(names), 2):
        out += names[i:i + 2] * 2
    return out


assert pairs(['a', 'b', 'c']) == ['a', 'b', 'a', 'b', 'c', 'c']


def k144_shape(c, victim, r, load):
    for i in range(int(os.environ.get('K144_SHAPE') or 0)):
        m = k144_mount(c, victim, 'mx%d-%d' % (r, i))
        stop = threading.Event()

        def forker():
            while not stop.is_set():
                G['k'].mgmt(G['env'], 'raft-status', c.ep(victim))
        ft = threading.Thread(target=forker, daemon=True) if os.environ.get('K144_SHAPE_FORK') else None
        if ft:
            ft.start()
        try:
            plan = pairs(load.acked[:6]) * 3 + pairs(load.newest(12))
            seen = collections.Counter()
            for name in plan:
                e = G['read_check'](m, name)
                seen['ok' if e is None else str(e)] += 1
                assert e is None or e in (errno.EBUSY, errno.EAGAIN, errno.ETIMEDOUT, errno.EIO), \
                    'round %d: returning member %d served wrong reads: %s %s on %s' % (r, victim, name, e, m.path.name)
            print('K144 SHAPE', r, i, dict(seen), flush=True)
        finally:
            stop.set()
            if ft:
                ft.join()
            m.close()


def page_remainder(b):
    """bytes of the bytes object b that lie before the next 4096 boundary (CPython: the data follows the header)"""
    return 4096 - (id(b) + bytes.__basicsize__ - 1) % 4096


def k144_capture(m, name, got, want, recent, window=(0, 0)):
    remainder, children = page_remainder(got), [list(x) for x in list(forks)]
    with lock:
        count[0] += 1
        n = count[0]
        d = G['work'] / 'k144-hit'
        info = dict(name=name, mount=m.path.name, wall=time.time(), got=len(got), want=len(want))
        try:
            info.update(page_remainder=remainder, read_window=window, children=children,
                        children_during_read=[x for x in children if x[0] <= window[1] and (x[1] or window[1]) >= window[0]])
            d.mkdir(exist_ok=True)
            (d / f'{n}.got').write_bytes(got)

            def step(key, fn):
                try:
                    info[key] = fn()
                except BaseException as e:  # the capture must record what it can
                    info[key] = 'capture error: ' + repr(e)

            live = [x for x in list(G['c'].mounts) if x.p.poll() is None]

            def stat_all():
                r = {}
                for x in live:
                    try:
                        s = os.stat(x.path / name)
                        r[x.path.name] = dict(ino=s.st_ino, size=s.st_size, mtime_ns=s.st_mtime_ns)
                    except OSError as e:
                        r[x.path.name] = dict(errno=e.errno)
                return r

            def read(x, tag):
                try:
                    data = (x.path / name).read_bytes()
                except OSError as e:
                    return dict(errno=e.errno)
                if data != want:
                    (d / f'{n}.{tag}.got').write_bytes(data)
                return dict(len=len(data), right=data == want, same_as_first=data == got)

            step('stat', stat_all)
            step('ino_differs', lambda: len({v['ino'] for v in info['stat'].values() if 'ino' in v}) > 1)
            step('again', lambda: read(m, 'again'))
            step('other_mounts', lambda: {x.path.name: read(x, x.path.name) for x in live if x is not m})
            step('raft_status', lambda: {i: G['k'].mgmt(G['env'], 'raft-status', G['c'].ep(i))[1]
                                         for i in sorted(G['c'].ports)})
            step('diff_ranges', lambda: ranges(got, want))
            step('rpc_retry_lines', lambda: {x.path.name: [l for l in x.text().splitlines()
                                                           if 'inode-rpc: retry' in l or 'why=recv' in l][-200:]
                                             for x in list(G['c'].mounts)})
            info['recent_reads'] = recent
            if n <= 5:
                step('classify', lambda: classify(got, name, list(names), G['sz'], G['k'].payload, recent))
        except BaseException:
            info['capture_failed'] = traceback.format_exc()
        try:
            (d / f'{n}.json').write_text(json.dumps(info, indent=1))
        finally:
            print('K144 HIT', n, name, 'on', m.path.name, 'saved under', d, flush=True)
            print('K144 PAGE', n, 'page_remainder', remainder, 'diff_ranges', str(info.get('diff_ranges'))[:200],
                  'children_during_read', info.get('children_during_read'), flush=True)
            c = info.get('classify')
            if isinstance(c, dict):
                print('K144 CLASS', n, json.dumps({k: c[k] for k in ('none', 'equal', 'cut', 'padded', 'xor', 'blocks', 'spans')}),
                      flush=True)


G = dict(__name__='__main__', __file__=str(test), k144_force=k144_force, k144_capture=k144_capture,
         k144_seen=k144_seen, k144_names=names, k144_mount=k144_mount, k144_shape=k144_shape)
sys.argv = [str(test)] + sys.argv[1:]
sys.path.insert(0, str(test.parent))
exec(compile(source, str(test), 'exec'), G)
