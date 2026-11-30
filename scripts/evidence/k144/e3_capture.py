#!/usr/bin/env python3
"""e3_capture.py [MEMBERS]: tests/test_e3_catchup.py unchanged, plus a capture on the wrong-read branch only (K144).

Run from the root of a built tree. The test's source is read and extended in two places: Load.run() notes every name it
is about to write, and read_check(), when a read returns bytes that differ from the acknowledged payload, writes the
bytes first to <work>/k144-hit/N.got; N.json then gets the differing ranges, stat() of the name on every live mount
(and whether the inode numbers differ), a second read on the same mount, a read through every other live mount, every
member's raft-status, every mount's `inode-rpc: retry` and `why=recv` log lines and, for the first five hits, whose
bytes they are (classify.py against every name noted). The test then fails as before and keeps its work directory
(stores, member and mount logs). While reads are right only names are noted and nothing is printed.
To prove the capture works (the run then fails): K144_FORCE=1 flips one byte of the first read compared;
K144_FORCE=other instead answers a read with the bytes of the file read before it, which classify.py must name.

Aimed at the Nov 30 hit's shape, all off unless set:
K144_SHAPE=N        after each restart, before the test's own prober, N fresh mounts one after another on the restarted
                    member, each reading the newest 20 and the first 10 acknowledged files two at a time, each pair
                    twice (a, b, a, b); a wrong read fails the run as in the test.
K144_PROBE_FUSE=P   those mounts and the test's probe mount run program P instead of ./efs-fuse (a sanitizer build, or a
                    script that traces it)."""
import collections, errno, json, os, sys, threading, time, traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from classify import classify  # noqa: E402

test = Path.cwd() / 'tests' / 'test_e3_catchup.py'
source = test.read_text()
anchor = '    want = k.payload(name, sz(name))\n    if got == want:\n        return None\n'
assert source.count(anchor) == 1, 'read_check() changed: update the anchor'
source = source.replace(anchor, '    want = k.payload(name, sz(name))\n    got = k144_force(got)\n'
                                '    recent = k144_seen(m.path.name, name)\n    if got == want:\n        return None\n'
                                '    k144_capture(m, name, got, want, recent)\n')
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
        try:
            plan = pairs(load.newest(20) + load.acked[:10])
            seen = collections.Counter()
            for name in plan:
                e = G['read_check'](m, name)
                seen['ok' if e is None else str(e)] += 1
                assert e is None or e in (errno.EBUSY, errno.EAGAIN, errno.ETIMEDOUT, errno.EIO), \
                    'round %d: returning member %d served wrong reads: %s %s on %s' % (r, victim, name, e, m.path.name)
            print('K144 SHAPE', r, i, dict(seen), flush=True)
        finally:
            m.close()


def k144_capture(m, name, got, want, recent):
    with lock:
        count[0] += 1
        n = count[0]
        d = G['work'] / 'k144-hit'
        info = dict(name=name, mount=m.path.name, wall=time.time(), got=len(got), want=len(want))
        try:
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
            c = info.get('classify')
            if isinstance(c, dict):
                print('K144 CLASS', n, json.dumps({k: c[k] for k in ('none', 'equal', 'cut', 'padded', 'xor', 'blocks', 'spans')}),
                      flush=True)


G = dict(__name__='__main__', __file__=str(test), k144_force=k144_force, k144_capture=k144_capture,
         k144_seen=k144_seen, k144_names=names, k144_mount=k144_mount, k144_shape=k144_shape)
sys.argv = [str(test)] + sys.argv[1:]
sys.path.insert(0, str(test.parent))
exec(compile(source, str(test), 'exec'), G)
