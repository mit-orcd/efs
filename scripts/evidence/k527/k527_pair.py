#!/usr/bin/env python3
"""K501's cell with two mounts where the ticket stream fills (K527 beside K531's bound). Run on the client host.

usage: k527_pair.py [--cal] SEED ROUNDS OUT ARMS
  ARMS     directory with <arm>/efs-fuse for arm in devel, bound, step1: the arm's tests/faults/fullwait-client with
           claude/k527-hook's delay and pair_peak.py's prints
One try per round and arm, new mounts each try, arms in turn (the order rotates). Mount a and b on this host, mount c
(devel) only reads. The clients of a and b are the arm's EFS_FAULTS build. On a, a writer rewrites the whole 1 MiB
without a pause and a reader reads it. After 1 s the next background REPORT of the file is delayed HOLD_MS at its send
(EFS_FAULT_REPORT_DELAY). The first part whose ticket stream passes half full under that delay is the try's part: A
writes X at [4096, 8192) of it and rewrites the part with X in the range for 1 s, then leaves the range alone; B writes
Z over it and fsync()s; c must read Z, then and after A's fsync() and close(). "In the state": X written, B's fsync()
back before the delay ended, and the stream seen over half between X and that.
--cal: ROUNDS devel tries up to the fill: says whether the stream passes half under the hold."""
import datetime
import json
import mmap
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

ARM_NAMES = ('devel', 'bound', 'step1')
HOLD_MS = 20000  # under the client's 30 s REPORT bound
SIZE, AT, N, CHUNK, HALF = 1 << 20, 4096, 4096, 128 * 1024, 2048


def over(text, shard):
    """Lines saying this stream is over half full (the 100 ms sample, or the bound's own test)."""
    return len(re.findall(rb'k531-over shard=%d live=' % shard, text))


def seen_by(new):
    """What saw the stream over half in these lines: the 10 ms sample, or the check at the bound's code point."""
    return sorted({v.decode() for v in re.findall(rb'k531-over shard=\d+ live=\d+ by=(\w+)', new)})


def over_lines(text, shard):
    return b'\n'.join(re.findall(rb'k531-over shard=%d live=\d+ by=\w+' % shard, text))


def counts(text, part):
    """rec, full, ans of this part at the end of this text."""
    v = re.findall(rb'k531-cnt ci=%d rec=(\d+) full=(\d+) ans=(\d+)' % part, text)
    return [int(x) for x in v[-1]] if v else [0, 0, 0]


def part_shards(ino):
    """Shard of each part's ticket stream (efs_kv_lane_shard)."""
    stride = 2 * ((ino * 2654435761 & 0xffffffff) & 0x7ff) + 1
    return [((ino & 0xfff) + p * stride) & 0xfff for p in range(SIZE // CHUNK)]


def first_over(text, shards):
    for s in re.findall(rb'k531-over shard=(\d+) live=', text):
        if int(s) in shards:
            return shards.index(int(s))
    return None


def peak(text):
    return max([int(v) for v in re.findall(rb'k531-peak live=(\d+)', text)] or [0])


def summary(done):
    out = []
    acted = sum(bool(d.get('bound_acted') and sum(d['bound_acted'].values())) for d in done if d['arm'] != 'devel' and d['in_state'])
    if not acted:
        out.append('NOTRUN for "does the bound add wrong reads": the bound acted in the window of no try in the state')
    for arm in ARM_NAMES:
        t = [d for d in done if d['arm'] == arm]
        s = [d for d in t if d['in_state']]
        out.append(f'ARM {arm}: rounds={len(t)} in_state={len(s)} in_state_by_sample={sum("sample" in d.get("seen_by", []) for d in s)} wrong_total={sum(bool(d["wrong"]) for d in t)} wrong_in_state={sum(bool(d["wrong"]) for d in s)} '
                   f'wrong_outside={sum(bool(d["wrong"]) for d in t if not d["in_state"])} '
                   f'stuck={sum(bool(d["stuck"]) for d in t)} '
                   f'bound_acted_in_window={sum(bool(d.get("bound_acted") and sum(d["bound_acted"].values())) for d in s)} '
                   f'answers_in_window={sum(d.get("answers") or 0 for d in s)}' + ('' if s else ' NOTRUN'))
    return '\n'.join(out)


def mount(exe, seed, d, log, env=None):
    d.mkdir(parents=True, exist_ok=True)
    f = open(log, 'ab')
    p = subprocess.Popen([str(exe), seed, str(d), '-f'], stdin=subprocess.DEVNULL, stdout=f, stderr=f, env=env)
    end = time.monotonic() + 30
    while not os.path.ismount(d):
        assert p.poll() is None and time.monotonic() < end, f'mount {d.name} did not come up, see {log}'
        time.sleep(0.1)
    return d, p


def behind(text, shard, t0, t1):
    """Whole seconds of [t0, t1) in which the sample saw this stream over half full (log stamps, UTC)."""
    secs = set()
    for stamp in re.findall(rb'^(\S+)Z k531-over shard=%d live=\d+ by=sample' % shard, text, re.M):
        t = datetime.datetime.fromisoformat(stamp.decode() + '+00:00').timestamp()
        if t0 <= t < t1:
            secs.add(int(t - t0))
    return sorted(secs)


def totals(text):
    v = re.findall(rb'k531-tot up=(\d+) over=(\d+) rep_bg=(\d+) rep_sync=(\d+)', text)
    return dict(zip(('up', 'overtaken', 'rep_bg', 'rep_sync'), map(int, v[-1]))) if v else None


def one(r, arm, seed, out, arms, cal=False):
    res = dict(round=r, arm=arm, in_state=False, seen_by=[], bound_acted=None, answers=None, flush_eio=0, peak=0, x='', times={}, wrong=[], stuck=[], why='')
    alog = out / f'r{r}-{arm}-a.log'
    mroot = Path('/tmp/efs/mounts') / out.name
    mounts, stop, fa, threads = [], threading.Event(), None, []
    delay = Path('/tmp/efs') / f'{out.name}-delay'  # mount a's EFS_FAULT_REPORT_DELAY, local to the client
    delay.unlink(missing_ok=True)

    def said(word):
        return alog.read_bytes().count(word)

    try:
        for name, build in (('a', arm), ('b', arm), ('c', 'devel')):
            env = dict(os.environ, EFS_FAULT_REPORT_DELAY=str(delay)) if name == 'a' else None
            mounts.append(mount(arms / build / 'efs-fuse', seed, mroot / name, out / f'r{r}-{arm}-{name}.log', env))
        (a, _), (b, _), (c, _) = mounts
        path = f'r{r}-{arm}-{os.getpid()}'
        fa = os.open(a / path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        assert os.pwrite(fa, b'0' * SIZE, 0) == SIZE
        os.fsync(fa)
        ino = os.fstat(fa).st_ino
        shards = part_shards(ino)
        hole, xat = [], []  # xat: X's offset, rewritten with every pass until hole says that range is left alone
        writing = threading.Lock()
        errs = []

        def storm():
            n, page = 0, mmap.mmap(-1, SIZE)  # page-aligned: each write() reaches the client as one request
            while not stop.is_set():
                n += 1
                try:
                    buf = (b'%08d' % (n % 10 ** 8)) * (SIZE // 8)
                    with writing:
                        page[:] = buf
                        if xat:
                            page[xat[0]:xat[0] + N] = x
                        if not hole:
                            os.pwrite(fa, page, 0)
                        else:
                            os.pwrite(fa, memoryview(page)[:hole[0]], 0)
                            os.pwrite(fa, memoryview(page)[hole[0] + N:], hole[0] + N)
                except OSError as e:
                    errs.append(e.errno)
                    time.sleep(0.01)

        def reader():
            fr = os.open(a / path, os.O_RDONLY)
            while not stop.is_set():
                try:
                    os.pread(fr, SIZE, 0)
                except OSError:
                    time.sleep(0.01)
            os.close(fr)

        threads += [threading.Thread(target=t, daemon=True) for t in (storm, reader)]
        for t in threads:
            t.start()
        acked = []
        x = (b'X%07d' % r) * (N // 8)
        z = (b'Z%07d' % r) * (N // 8)
        at = 0

        def read_c(when):
            try:
                fc = os.open(c / path, os.O_RDONLY)
                got = os.pread(fc, N, at)
                os.close(fc)
            except OSError as e:
                res['stuck'].append(f'C {when} errno={e.errno}')
                return
            if got != z:
                res['wrong'].append(f'{when}: {got[:8].decode(errors="replace")}')

        time.sleep(1)  # the rewriter runs
        mark = len(alog.read_bytes())
        delay.write_text(f'{ino} {HOLD_MS}')
        end = time.monotonic() + 90
        while not said(b'fault-report-delay ino=') and time.monotonic() < end:
            time.sleep(0.05)
        t_held, t0, part = time.monotonic(), time.time(), None
        res['times']['held'] = t0
        got_held = bool(said(b'fault-report-delay ino='))
        while got_held and part is None and time.monotonic() < t_held + 10:
            time.sleep(0.05)
            part = first_over(alog.read_bytes()[mark:], shards)
        if not got_held:
            res['why'] = 'no REPORT held'
        elif part is None:
            res['why'] = 'no part stream over half while the REPORT was held'
        else:
            res['part'], res['times']['over'] = part, time.time()
        if got_held and cal:
            while not said(b'fault-report-delay-done') and time.monotonic() < t_held + 60:
                time.sleep(0.2)
            text, n = alog.read_bytes(), HOLD_MS // 1000
            seconds = {p: behind(text, shards[p], t0, t0 + n) for p in range(len(shards))}
            best = max(seconds, key=lambda p: len(seconds[p]))
            res.update(part=best, seconds_over=len(seconds[best]), of=n, over_at_release=n - 1 in seconds[best],
                       why=f'calibration: part {best} over half in {len(seconds[best])} of the {n} s held')
        elif part is not None:
            shard, at = shards[part], part * CHUNK + AT
            try:
                with writing:
                    x = (b'X%07d' % r) * (N // 8)
                    before_x = counts(alog.read_bytes(), part)
                    mark = len(alog.read_bytes())
                    res['x'] = 'ok' if os.pwrite(fa, x, at) == N else 'short'
                    xat.append(at)
            except OSError as e:
                res['x'] = f'errno={e.errno}'
                res['stuck'].append(f'A write X errno={e.errno}')
            time.sleep(1)  # A rewrites the part with X in the range
            with writing:
                hole.append(at)  # every write() of A over the range has returned before B's begins

            def peer():
                try:
                    fb = os.open(b / path, os.O_RDWR)
                    if os.pwrite(fb, z, at) == N:
                        os.fsync(fb)
                        acked.append(1)
                    os.close(fb)
                except OSError as e:
                    res['stuck'].append(f'B errno={e.errno}')

            tb = threading.Thread(target=peer, daemon=True)
            tb.start()
            tb.join(10)  # the client gives a REPORT up at 30 s: the hold stays under that
            b_in_hold = bool(acked) and not said(b'fault-report-delay-done')
            time.sleep(0.05)  # the counters are printed every 10 ms
            after = counts(alog.read_bytes(), part)
            new = over_lines(alog.read_bytes()[mark:], shard)
            res['in_state'] = res['x'] == 'ok' and b_in_hold and bool(new)
            if res['in_state']:
                res['seen_by'] = seen_by(new)
                res['bound_acted'] = dict(rec=after[0] - before_x[0], full=after[1] - before_x[1])
                res['answers'] = after[2] - before_x[2]
            else:
                res['why'] = 'X not written' if res['x'] != 'ok' else 'B fsync not back in the hold' if not b_in_hold else 'stream not over half after X'
        if part is not None and not cal:
            tb.join(120)
            if tb.is_alive():
                res['stuck'].append('B did not return in 120 s')
            if acked and res['x'] == 'ok':
                time.sleep(1)
                read_c('after B fsync')
        stop.set()
        for t in threads:
            t.join(120)
        for name, call in (('A fsync', os.fsync), ('A close', os.close)):
            try:
                call(fa)
            except OSError as e:
                res['stuck'].append(f'{name} errno={e.errno}')
        fa = None
        if acked and res['x'] == 'ok':
            read_c('after A close')
        res['write_errnos'] = sorted(set(errs))
    except (AssertionError, OSError) as e:
        res['why'] = f'setup: {e}'[:200]
    finally:
        stop.set()
        delay.unlink(missing_ok=True)
        for t in threads:
            t.join(120)
        if fa is not None:
            try:
                os.close(fa)
            except OSError as e:
                res['stuck'].append(f'A close errno={e.errno}')
        if alog.exists():
            res['peak'] = peak(alog.read_bytes())
            res['totals'] = totals(alog.read_bytes())
            res['flush_eio'] = alog.read_bytes().count(b'reply-eio call=ll_flush')
            res['read_eio'] = alog.read_bytes().count(b'reply-eio call=ll_read')
        for d, p in reversed(mounts):
            try:
                subprocess.run(['fusermount3', '-u', str(d)], timeout=600)
                if p.wait(600):
                    res['stuck'].append(f'client {d.name} exit {p.returncode}')
            except subprocess.TimeoutExpired:
                res['stuck'].append(f'client {d.name} pid {p.pid} still running')
        if alog.exists() and b'UNMOUNT DATA LOSS' in alog.read_bytes():
            res['stuck'].append('UNMOUNT DATA LOSS')
    return res


def selfcheck():
    assert part_shards(8193)[:3] == [1, 868, 1735] and first_over(b'k531-over shard=868 live=1', part_shards(8193)) == 1
    text = b'k531-over shard=12 live=3000 by=sample\nk531-over shard=123 live=2049 by=point\nk531-peak live=2050 shard=12\n'
    assert over(text, 12) == 1 and over(text, 123) == 1 and over(text, 1) == 0 and peak(text) == 2050 and peak(b'') == 0
    row = dict(arm='devel', in_state=True, wrong=['x'], stuck=[])
    text = summary([row, dict(row, in_state=False, wrong=[], stuck=['A close errno=5'])])
    assert 'ARM devel: rounds=2 in_state=1 in_state_by_sample=0 wrong_total=1 wrong_in_state=1 wrong_outside=0 stuck=1' in text and text.count('NOTRUN') == 3
    two = b'k531-over shard=1 live=3000 by=point\nk531-over shard=1 live=2050 by=sample'
    assert seen_by(two) == ['point', 'sample'] and over_lines(two, 1) == two
    assert counts(b'k531-cnt ci=2 rec=1 full=0 ans=4\nk531-cnt ci=2 rec=3 full=1 ans=9', 2) == [3, 1, 9] and counts(b'', 2) == [0, 0, 0]
    line = b'2026-12-24T06:00:01.500Z k531-over shard=7 live=2100 by=sample\n'
    t0 = datetime.datetime.fromisoformat('2026-12-24T06:00:00+00:00').timestamp()
    assert behind(line, 7, t0, t0 + 20) == [1] and behind(line, 8, t0, t0 + 20) == []
    assert totals(b'k531-tot up=5 over=4 rep_bg=1 rep_sync=0')['overtaken'] == 4 and totals(b'') is None
    print('selfcheck ok')


def main():
    if sys.argv[1:] == ['--selfcheck']:
        return selfcheck()
    cal = sys.argv[1] == '--cal'
    argv = sys.argv[2:] if cal else sys.argv[1:]
    seed, rounds, out, arms = argv[0], int(argv[1]), Path(argv[2]), Path(argv[3])
    assert os.environ.get('EFS_TRANSPORT') == 'rdma' and os.environ.get('EFS_RDMA_DEV'), 'set EFS_TRANSPORT=rdma EFS_RDMA_DEV'
    out.mkdir(parents=True, exist_ok=True)
    print(f'transport=rdma dev={os.environ["EFS_RDMA_DEV"]}', flush=True)
    if cal:
        got = []
        for r in range(1, max(rounds, 1) + 1):
            res = one(r, 'devel', seed, out, arms, cal=True)
            got.append(res['why'])
            print('CAL ' + json.dumps(res), flush=True)
        for why in got:
            print(f'CAL {why}')
        return 0
    done = []
    for r in range(1, rounds + 1):
        for k in range(len(ARM_NAMES)):
            res = one(r, ARM_NAMES[(r - 1 + k) % len(ARM_NAMES)], seed, out, arms)
            done.append(res)
            print('TRY ' + json.dumps(res), flush=True)
            if any('still running' in s for s in res['stuck']):
                print('STOP: a client did not exit; nothing further is started', flush=True)
                print(summary(done))
                return 1
    print(summary(done))


sys.exit(main())
