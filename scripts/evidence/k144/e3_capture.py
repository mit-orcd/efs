#!/usr/bin/env python3
"""e3_capture.py [MEMBERS]: tests/test_e3_catchup.py unchanged, plus a capture on the wrong-read branch only (K144).

Run from the root of a built tree. The test's source is read and one place in read_check() is extended: when a read
returns bytes that differ from the acknowledged payload, the bytes are written first to <work>/k144-hit/N.got, then
N.json gets the differing ranges, stat() of the name on every live mount, a second read on the same mount, a read
through every other live mount and every member's raft-status. The test then fails as before and keeps its work
directory (stores, member and mount logs). Nothing runs and nothing is printed while reads are right.
K144_FORCE=1 flips one byte of the first read compared, to prove the capture works (the run then fails)."""
import json, os, sys, threading, time, traceback
from pathlib import Path

test = Path.cwd() / 'tests' / 'test_e3_catchup.py'
source = test.read_text()
anchor = '    want = k.payload(name, sz(name))\n    if got == want:\n        return None\n'
assert source.count(anchor) == 1, 'read_check() changed: update the anchor'
source = source.replace(anchor, '    want = k.payload(name, sz(name))\n    got = k144_force(got)\n'
                                '    if got == want:\n        return None\n    k144_capture(m, name, got, want)\n')
lock = threading.Lock()
count = [0]
forced = [False]


def k144_force(got):
    if os.environ.get('K144_FORCE') and not forced[0] and got:
        forced[0] = True
        return bytes([got[0] ^ 1]) + got[1:]
    return got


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


def k144_capture(m, name, got, want):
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
            step('again', lambda: read(m, 'again'))
            step('other_mounts', lambda: {x.path.name: read(x, x.path.name) for x in live if x is not m})
            step('raft_status', lambda: {i: G['k'].mgmt(G['env'], 'raft-status', G['c'].ep(i))[1]
                                         for i in sorted(G['c'].ports)})
            step('diff_ranges', lambda: ranges(got, want))
        except BaseException:
            info['capture_failed'] = traceback.format_exc()
        try:
            (d / f'{n}.json').write_text(json.dumps(info, indent=1))
        finally:
            print('K144 HIT', n, name, 'on', m.path.name, 'saved under', d, flush=True)


G = dict(__name__='__main__', __file__=str(test), k144_force=k144_force, k144_capture=k144_capture)
sys.argv = [str(test)] + sys.argv[1:]
sys.path.insert(0, str(test.parent))
exec(compile(source, str(test), 'exec'), G)
