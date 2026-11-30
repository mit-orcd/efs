#!/usr/bin/env python3
"""truncate_beside.py [--seconds 60] [--cells SPEC,...] [--fsync-delay-us N] [--probe] [--dbg]

ftruncate() beside a stream of write()+fsync() on one file, 3 members, no fault.
SPEC = shape:where:rate:cut[:every[:threads[:writers]]]
  shape   multi (1 MiB pwrite, 8 chunks of 128 KiB) | single (one chunk)
  where   other (ftruncate on mount b) | same (mount a, own descriptor)
  rate    pwrite()s per second of each writer thread; 0 = as fast as it goes
  cut     above: thread t rewrites [t*16 MiB, +16 MiB), the file is extended to 1 GiB first and each call shrinks it
          by 4 KiB, so every call is a shrink that touches none of the writers' bytes; the next call is made only after
          the writers finished --settle more fsync()s each (5), then a random pause up to 2 writer periods;
          burst: the same cut, a call 0.2 s after the last one returned whatever the writers do;
          zero: one writer appends, each call is ftruncate(fd, 0), paced as `above`
  every   pwrite()s per fsync() (1)
  threads writer threads, one descriptor each (1)
  writers the mounts the threads are spread over, e.g. ac (a)
Per cell: the members' publication-unit counters (raft-obs-w77 lines, EFS_RAFT_OBS=1) and mount a's `report-stale`
lines of mount a. After a failed call the size is read by open()+fstat() on mount c: `cut_although_failed`.
--fsync-delay-us N: the members run under tests/live/w159_slow_fsync.c, which adds N us to every fsync/fdatasync (a
slower disk). --probe polls the file's publication pins (efs-mgmt kvdigest, KV kind 52, pin lane 0xFF) on member 1:
how long each pin is seen and how often at least one stands. --dbg sets EFS_RAFT_DBG=1 and counts the members' reasons.
Prints one `FACTS truncate {json}` line per cell. No verdict.
"""
import argparse, collections, json, os, random, re, subprocess, threading, time
from pathlib import Path

import lib
from k33_daemons import kv_digest  # noqa: E402

ALL = ['%s:%s:%d:above' % (s, w, r) for w in ('other', 'same') for r in (5, 20, 50) for s in ('multi', 'single')]
ALL += ['multi:other:50:above:10', 'single:other:50:above:10', 'multi:other:20:zero', 'single:other:20:zero',
        'multi:other:20:burst', 'single:other:20:burst']
ap = argparse.ArgumentParser()
ap.add_argument('--seconds', type=float, default=60)
ap.add_argument('--cells', default=','.join(ALL))
ap.add_argument('--settle', type=int, default=5)
ap.add_argument('--fsync-delay-us', type=int, default=0)
ap.add_argument('--probe', action='store_true')
ap.add_argument('--dbg', action='store_true')
a = ap.parse_args()
TOP = 1024 * lib.MIB


def pins(c, ino):
    out = set()
    for group in (0, 2):
        after = ''
        while True:
            d = kv_digest(c, 1, group, 52, after)
            if not d or not d['listed']:
                break
            for k, _ in d['listed']:
                b = bytes.fromhex(k)
                if len(b) == 40 and b[2] == 52 and b[19] == 0xff and int.from_bytes(b[3:11], 'big') == ino:
                    out.add(k)
            if not d['more']:
                break
            after = d['listed'][-1][0]
    return out


def units(c):
    """Sum over the members of the last printed publication-unit counters."""
    out = collections.Counter(pub_units=0, pub_unit_aborts=0, stage_busy=0)
    for i in (1, 2, 3):
        lines = re.findall(r'raft-obs-w77: (.*)', c.log(i))
        for k, v in re.findall(r'(\w+)=(\d+)', lines[-1] if lines else ''):
            out[k] += int(v)
    return out


def probe(c, ino, done, res):
    first, last, ages, counts, took = {}, {}, [], [], []
    while not done.is_set():
        t = time.monotonic()
        now = pins(c, ino)
        took.append(time.monotonic() - t)
        for k in now:
            first.setdefault(k, t)
            last[k] = t
        counts.append(len(now))
        if now:
            ages.append(max(t - first[k] for k in now))
    res.update(samples=len(counts), sample_ms=lib.pct(took), pins_seen=len(first),
               samples_with_pin=sum(1 for n in counts if n), most_at_once=max(counts or [0]),
               seen_span_ms=lib.pct([last[k] - first[k] for k in first]), oldest_age_ms=lib.pct(ages))


member_env = {'EFS_RAFT_OBS': '1'}
if a.dbg:
    member_env['EFS_RAFT_DBG'] = '1'
if a.fsync_delay_us:
    so = Path(os.environ.get('TMPDIR', '/tmp')) / 'facts_slow_fsync.so'
    subprocess.run(['cc', '-shared', '-fPIC', 'tests/live/w159_slow_fsync.c', '-ldl', '-o', str(so)], check=True)
    member_env.update(LD_PRELOAD=str(so), EFS_TEST_FSYNC_DELAY_US=str(a.fsync_delay_us))

with lib.cluster('trunc', member_env=member_env) as (work, c, m):
    for n, spec in enumerate(a.cells.split(',')):
        part = spec.split(':')
        shape, where, rate, cut = part[0], part[1], float(part[2]), part[3]
        every = int(part[4]) if len(part) > 4 else 1
        threads = int(part[5]) if len(part) > 5 else 1
        size = lib.MIB if shape == 'multi' else lib.CHUNK
        path = m['a'].path / ('f%d' % n)
        wm = part[6] if len(part) > 6 else 'a'
        path.touch()
        fds = [os.open(m[wm[t % len(wm)]].path / path.name, os.O_RDWR) for t in range(threads)]
        if cut != 'zero':
            os.ftruncate(fds[0], TOP)
        os.fsync(fds[0])
        ino = os.fstat(fds[0]).st_ino
        other = m['b' if where == 'other' else 'a'].path / path.name
        tfd = os.open(other, os.O_WRONLY)
        time.sleep(6)  # the members print their counters every few seconds
        marks = {i: len(c.log(i)) for i in (1, 2, 3)}
        amark, before_units = len(m['a'].text()), units(c)
        done = threading.Event()
        w = dict(writes=0, fsyncs=0, errors=collections.Counter(), write_s=[], fsync_s=[])
        lock = threading.Lock()

        def writer(t, fd):
            began, k = time.monotonic(), 0
            while not done.is_set():
                if done.wait(max(0, began + k / rate - time.monotonic()) if rate else 0):
                    break
                off = k * size if cut == 'zero' else t * 16 * lib.MIB + (k * size) % (16 * lib.MIB)
                got, rc, s = lib.call(os.pwrite, fd, os.urandom(size), off)
                with lock:
                    w['write_s'].append(s)
                    if rc != 'OK' or got != size:
                        w['errors']['pwrite %s %s' % (rc, got)] += 1
                    else:
                        w['writes'] += 1
                k += 1
                if k % every == 0:
                    _, rc, s = lib.call(os.fsync, fd)
                    with lock:
                        w['fsync_s'].append(s)
                        if rc != 'OK':
                            w['errors']['fsync %s' % rc] += 1
                        else:
                            w['fsyncs'] += 1

        pr = {}
        ts = [threading.Thread(target=writer, args=(t, fd)) for t, fd in enumerate(fds)]
        if a.probe:
            ts.append(threading.Thread(target=probe, args=(c, ino, done, pr)))
        started = time.monotonic()
        for t in ts:
            t.start()
        calls, cut_failed, new, end = [], 0, TOP, time.monotonic() + a.seconds
        while time.monotonic() < end:
            if cut != 'burst':
                goal = w['fsyncs'] + a.settle * threads
                while w['fsyncs'] < goal and time.monotonic() < end:
                    time.sleep(0.005)
                time.sleep(random.uniform(0, 2 / rate if rate else 0.1))
                if time.monotonic() >= end:
                    break
            new = new - 4096 if cut != 'zero' else 0
            before = os.fstat(fds[0]).st_size if cut == 'zero' else None
            _, rc, s = lib.call(os.ftruncate, tfd, new)
            calls.append((rc, s, before))
            if rc != 'OK' and cut != 'zero':
                fd = os.open(m['c'].path / path.name, os.O_RDONLY)
                cut_failed += os.fstat(fd).st_size == new
                os.close(fd)
            if cut == 'burst':
                time.sleep(0.2)
        done.set()
        for t in ts:
            t.join()
        elapsed = time.monotonic() - started
        os.close(tfd)
        closes = [lib.call(os.close, fd)[1] for fd in fds]
        time.sleep(6)
        after, text = units(c), ''.join(c.log(i)[marks[i]:] for i in (1, 2, 3))
        stale = re.findall(r'report-stale: chunks=(\d+) .*?pull_ms=(\d+)', m['a'].text()[amark:])
        out = dict(cell=spec, fsync_delay_us=a.fsync_delay_us, seconds=a.seconds, calls=len(calls),
                   rc=dict(collections.Counter(x[0] for x in calls)),
                   ok_ms=lib.pct([x[1] for x in calls if x[0] == 'OK']),
                   fail_ms=lib.pct([x[1] for x in calls if x[0] != 'OK']),
                   cut_although_failed=cut_failed,
                   writes=w['writes'], fsyncs=w['fsyncs'], writes_per_s=round(w['writes'] / elapsed, 1),
                   fsyncs_per_s=round(w['fsyncs'] / elapsed, 1), writer_errors=dict(w['errors']),
                   write_ms=lib.pct(w['write_s']), fsync_ms=lib.pct(w['fsync_s']),
                   close=dict(collections.Counter(closes)),
                   units={k: after[k] - before_units[k] for k in after},
                   a_report_stale=dict(n=len(stale), pull_ms=lib.pct([int(p) / 1000 for _, p in stale])))
        if cut == 'zero':
            out['calls_with_data'] = sum(1 for x in calls if x[2])
            out['rc_with_data'] = dict(collections.Counter(x[0] for x in calls if x[2]))
        if a.probe:
            out['pins'] = pr
        if a.dbg:
            out['member'] = dict(
                not_applied=dict(collections.Counter(
                    re.findall(r'truncate not applied ino=%d rc=(-?\d+)' % ino, text))),
                state_moved=len(re.findall(r'truncate refused: state moved since the caller looked ino=%d\b' % ino,
                                           text)),
                # K204: publications a shrink finished itself, by "decision rc" (0 on a tree without that change)
                pin_finish=dict(collections.Counter(
                    re.findall(r'truncate-pin-finish ino=%d (dec=-?\d+ rc=-?\d+)' % ino, text))),
                unit_abort_lines=dict(collections.Counter(
                    re.findall(r'publication unit ino=%d ci=\d+ n=\d+ units=\d+ rc=(-?\d+ verdict=-?\d+)' % ino,
                               text))))
        print('FACTS truncate ' + json.dumps(out), flush=True)
