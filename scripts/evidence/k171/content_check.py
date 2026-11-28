#!/usr/bin/env python3
"""K171: after an ior close() failure, compare the phase's files byte by byte through the harness's fresh mount.

  run ...   : P1's ior_scaling.py (found beside this file as ior_scaling_p1.py) with readback() wrapped. window.sh
              copies this file there as ior_scaling.py, so P1's k172_controls.sh calls it unchanged.
  check ... : compare the files under --view with ior 4.0.0's default pattern; rc 0 PASS, 1 FAIL, other = error.
  selftest

ior argv is P1's (no -G, no -l): every transfer of rank r holds the little-endian words (r << 32) | (sig + i),
sig = the job's time(NULL) at write start (ior.c, utilities.c generate_memory_pattern). So sig is read from the data
and must agree with the log's Began time. A block from another offset of the same rank cannot be told apart.
Rules (page section 11): a job that ended cleanly, and the rank that aborted its job on close() with no WARNING in
the log, must match everywhere; a byte that is neither expected nor zero, a read error or a longer file fails
anywhere; zero or missing bytes of the other ranks are only counted.
"""
import argparse
import array
import errno
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

HARD_T = 47008
PIECE = 4096


def pattern(rank, sig, size):
    assert size % 8 == 0 and sys.byteorder == 'little'
    base = rank << 32
    return array.array('Q', (base | (sig + i) for i in range(size // 8))).tobytes()


def to_bytes(v):
    return int(v[:-1]) * {'k': 2**10, 'm': 2**20, 'g': 2**30}[v[-1].lower()] if v[-1].isalpha() else int(v)


def job_info(text, np_job):
    began = re.search(r'^Began\s*:\s*(.+)$', text, re.M)
    if not began:
        raise ValueError('no Began line in the ior log')
    t = time.mktime(time.strptime(' '.join(began.group(1).split()), '%a %b %d %H:%M:%S %Y'))
    errors = [x for x in text.splitlines() if re.search(r'\bERROR\b', x)]
    warnings = [x for x in text.splitlines() if re.search(r'\bWARNING\b', x)]
    aborted = sorted({int(r) for r in re.findall(r'\(rank (\d+) in comm', text)})
    clean = not errors and not warnings and 'Abort' not in text and 'Summary of all tests' in text
    close_only = bool(errors) and all('ERROR: close(' in x for x in errors) and not warnings
    must = list(range(np_job)) if clean else aborted if close_only else []
    return {'began': t, 'clean': clean, 'must_match_ranks': must, 'aborted_ranks': aborted,
            'errors': errors[:5], 'warnings': len(warnings)}


def read_at(fd, size, off):
    got = b''
    while len(got) < size:
        part = os.pread(fd, size - len(got), off + len(got))
        if not part:
            break
        got += part
    return got


def classify(got, exp, size):
    """ok, unwritten (every differing byte is zero or past EOF) or wrong."""
    if exp is not None and got == exp:
        return 'ok'
    for k in range(0, len(got), PIECE):
        g = got[k:k + PIECE]
        if g.count(0) == len(g):
            continue
        if exp is None:
            return 'wrong'
        e = exp[k:k + len(g)]
        if g != e and any(x and x != y for x, y in zip(g, e)):
            return 'wrong'
    return 'unwritten'


def signature(files, began):
    votes = {}
    for path, blocks, _ in files:
        try:
            fd = os.open(path, os.O_RDONLY)
        except OSError:
            continue
        try:
            for rank, off in blocks:
                try:
                    head = os.pread(fd, 8, off)
                except OSError:
                    continue
                w = int.from_bytes(head, 'little')
                sig = w & 0xffffffff
                if len(head) == 8 and w >> 32 == rank and began - 2 <= sig <= began + 600:
                    votes[sig] = votes.get(sig, 0) + 1
                    if votes[sig] >= 64:
                        return sig
        finally:
            os.close(fd)
    return max(votes, key=votes.get) if votes else None


def layout(a, j, np_job):
    """[(path, [(rank, offset)], transfer size)] of job j."""
    d = Path(a.view) / ('ior%d' % j) / a.phase
    if a.phase == 'hard':
        blocks = [(r, (s * np_job + r) * HARD_T) for s in range(a.hard_s) for r in range(np_job)]
        return [(d / 'f', blocks, HARD_T)]
    t, b = to_bytes(a.easy_t), to_bytes(a.easy_b)
    return [(d / ('f.%08d' % r), [(r, i * t) for i in range(b // t)], t) for r in range(np_job)]


def check_job(a, j, np_job):
    name = 'ior-%s_write%s.log' % (a.phase, '-m%d' % j if a.mounts > 1 else '')
    info = job_info((Path(a.logs) / name).read_text(errors='replace'), np_job)
    files = layout(a, j, np_job)
    sig = signature(files, info['began'])
    ranks = {r: {'ok': 0, 'unwritten': 0, 'wrong': 0, 'unreadable': 0, 'first_bad': None, 'states': []}
             for r in range(np_job)}
    too_long, exp = [], {}
    for path, blocks, size in files:
        fd, open_state = -1, None
        try:
            fd = os.open(path, os.O_RDONLY)
            end = max(off for _, off in blocks) + size
            if os.fstat(fd).st_size > end:
                too_long.append([str(path), os.fstat(fd).st_size, end])
        except OSError as e:
            open_state = 'unwritten' if e.errno == errno.ENOENT else 'unreadable'
        try:
            for rank, off in blocks:
                state = open_state
                if state is None:
                    if sig is not None and (rank, size) not in exp:
                        exp[rank, size] = pattern(rank, sig, size)
                    try:
                        state = classify(read_at(fd, size, off), exp.get((rank, size)), size)
                    except OSError:
                        state = 'unreadable'
                x = ranks[rank]
                x[state] += 1
                x['states'].append(state == 'ok')
                if state != 'ok' and x['first_bad'] is None:
                    x['first_bad'] = {'path': str(path), 'offset': off, 'state': state}
        finally:
            if fd >= 0:
                os.close(fd)
    failures = ['file longer than written: %s %d > %d' % tuple(x) for x in too_long]
    for r, x in ranks.items():
        states = x.pop('states')
        last_ok = max((i for i, ok in enumerate(states) if ok), default=-1)
        x['bad_before_a_correct_block'] = sum(not ok for ok in states[:last_ok + 1])
        if x['wrong'] or x['unreadable']:
            failures.append('rank %d: %d wrong, %d unreadable' % (r, x['wrong'], x['unreadable']))
        if r in info['must_match_ranks'] and x['ok'] != len(states):
            failures.append('rank %d must match: %d of %d blocks do' % (r, x['ok'], len(states)))
    return dict(info, job=j, signature=sig, ranks=ranks, failures=failures)


def check(a):
    if a.np <= 0 or a.mounts <= 0 or a.np % a.mounts:
        raise ValueError('np must be divisible by mounts')
    jobs = [check_job(a, j, a.np // a.mounts) for j in range(a.mounts)]
    return {'verdict': 'FAIL' if any(x['failures'] for x in jobs) else 'PASS', 'phase': a.phase, 'jobs': jobs}


def run_harness():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import ior_scaling_p1 as h
    original = h.readback

    def readback(cell, res, a, name):
        original(cell, res, a, name)
        try:
            logs = cell.d.glob('ior-%s*.log' % name)
            if not any('ERROR: close(' in p.read_text(errors='replace') for p in logs):
                res['readback']['content'] = 'not run: no close() failure'
                return
            fresh = cell.mnts[-1]
            if fresh.name != 'mnt-readback' or not os.path.ismount(fresh):
                raise RuntimeError('the fresh mount is not up')
            argv = [sys.executable, str(Path(__file__).resolve()), 'check', '--phase', name.split('_')[0],
                    '--view', str(fresh), '--logs', str(cell.d), '--np', str(a.np), '--mounts', str(a.mounts),
                    '--easy-b', a.easy_b, '--easy-t', a.easy_t, '--hard-s', str(a.hard_s)]
            r = h.sh(argv, timeout=900)
            (cell.d / 'content-check.json').write_text(r.stdout)
            res['readback']['content'] = {
                'rc': r.returncode, 'verdict': {0: 'PASS', 1: 'FAIL'}.get(r.returncode, 'ERROR'),
                'checker_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), 'stderr': r.stderr[-500:]}
        except Exception as e:  # never touches the run's validity or teardown
            res['readback']['content'] = 'ERROR: %s: %s' % (type(e).__name__, e)
        finally:
            print('content check %s: %s' % (cell.d.name, res['readback'].get('content')), flush=True)

    h.readback = readback
    h.main()


def parser():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['check'])
    ap.add_argument('--phase', choices=['easy', 'hard'], required=True)
    ap.add_argument('--view', required=True)
    ap.add_argument('--logs', required=True)
    ap.add_argument('--np', type=int, default=16)
    ap.add_argument('--mounts', type=int, default=4)
    ap.add_argument('--easy-b', default='2g')
    ap.add_argument('--easy-t', default='2m')
    ap.add_argument('--hard-s', type=int, default=4000)
    return ap


def selftest():
    began = 'Thu Nov 26 09:18:45 2026'
    sig = int(time.mktime(time.strptime(began, '%a %b %d %H:%M:%S %Y'))) + 1
    head = 'Began               : %s\n' % began
    clean = head + 'Summary of all tests:\n'
    failed = head + ('ERROR: close(31) failed, (aiori-POSIX.c:827)\nAbort(-1) on node 1 (rank 1 in comm 0): '
                     'application called MPI_Abort(MPI_COMM_WORLD, -1) - process 1\n')
    segs, np_job = 6, 3
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        for phase in ('hard', 'easy'):
            argv = ['check', '--phase', phase, '--view', d, '--logs', d, '--np', str(np_job), '--mounts', '1',
                    '--hard-s', str(segs), '--easy-b', '64k', '--easy-t', '16k']
            a = parser().parse_args(argv)
            files = layout(a, 0, np_job)

            def write(drop=(), flip=None, cut=None):
                for path, blocks, size in files:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with open(path, 'wb') as f:
                        for n, (r, off) in enumerate(blocks):
                            if (r, n) in drop:
                                continue
                            data = bytearray(pattern(r, sig, size))
                            if flip == (r, n):
                                data[5000] ^= 0x5a
                            f.seek(off)
                            f.write(data)
                        if cut:
                            f.truncate(cut)

            def verdict(log):
                (root / ('ior-%s_write.log' % phase)).write_text(log)
                return check(a)

            last = len(files[-1][1]) - 1  # a block of the last rank; in hard it is the last block of the file
            mine = next(n for n, (r, _) in enumerate(files[-1 if phase == 'hard' else 1][1]) if r == 1)
            write()
            for log in (clean, failed):
                v = verdict(log)
                assert v['verdict'] == 'PASS' and v['jobs'][0]['signature'] == sig, v
            write(drop={(2, last)})  # a killed rank lost its tail
            v = verdict(failed)
            assert v['verdict'] == 'PASS' and v['jobs'][0]['ranks'][2]['unwritten'] == 1, v
            assert verdict(clean)['verdict'] == 'FAIL'
            write(drop={(1, mine)})  # the rank whose close failed lost an acknowledged block
            v = verdict(failed)
            assert v['verdict'] == 'FAIL' and v['jobs'][0]['ranks'][1]['unwritten'] == 1, v
            assert verdict(failed + 'WARNING: fsync(31) failed\n')['verdict'] == 'PASS'  # no claim for that rank
            write(flip=(2, last))  # wrong data fails whoever wrote it
            v = verdict(failed)
            assert v['verdict'] == 'FAIL' and v['jobs'][0]['ranks'][2]['wrong'] == 1, v
            write()
            with open(files[-1][0], 'ab') as f:
                f.write(b'x')
            assert verdict(failed)['verdict'] == 'FAIL'
    print('selftest ok')


if __name__ == '__main__':
    if sys.argv[1:2] == ['selftest']:
        selftest()
    elif sys.argv[1:2] == ['check']:
        try:
            out = check(parser().parse_args())
        except Exception as e:
            print('content check error: %s: %s' % (type(e).__name__, e), file=sys.stderr)
            sys.exit(2)
        print(json.dumps(out, indent=1))
        sys.exit(0 if out['verdict'] == 'PASS' else 1)
    else:
        run_harness()
