#!/usr/bin/env python3
"""python3 race.py <built tree> <out dir> [case=40] [paired=60] [free=60]

rename("a","b") on one mount while another mount unlink()s "b" (the two-mount suite's peer_rename_vs_unlink_dst).
POSIX: the rename succeeds whether b is there or not; ENOENT is only for a missing source or path prefix.

One private three-member TCP cluster, metadata groups 0 and 2 led by the members EFS_RACE_LEADERS names (default
"3,3"), mount A on member 1, mount B on member 2. Parts, each skipped when its number is 0:
  case=N    the suite's case alone, N times (tests/posix/posix_2client.py --local A B --filter ...)
  paired=S  for S seconds: A creates a (fsync) and b, then rename(a,b) on A and unlink(b) on B start together
  free=S    for S seconds: A loops {create a (fsync); rename(a,b)}, B loops unlink(b), neither waits for the other
After every rename that failed, A stat()s a and b. result.json holds the counts and every failed rename with its
monotonic start and end and those of B's unlink calls around it; the member and mount logs are left in <out>.
EFS_EVIDENCE_PORTS=lo-hi is required. Linux, FUSE. Build first: make all. The store tree (`work`) is left to delete.
"""
import errno, json, multiprocessing, os, shutil, subprocess, sys, tempfile, time
from collections import Counter
from pathlib import Path

CASE = 'peer_rename_vs_unlink_dst'
tree, OUT = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
want = {'case': 40, 'paired': 60, 'free': 60}
want.update({k: int(v) for k, v in (x.split('=') for x in sys.argv[3:])})
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok, place_leaders  # noqa: E402
k33_daemons.EFSD = tree / 'efsd'  # the product daemon, not the tests' fault-hook build


def call(fn, *a):
    """(errno name or 'ok', start, end) of one syscall."""
    s = time.monotonic()
    try:
        fn(*a)
        r = 'ok'
    except OSError as e:
        r = errno.errorcode.get(e.errno, str(e.errno))
    return r, s, time.monotonic()


def make(path, data):
    with open(path, 'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def look(path):
    try:
        st = os.stat(path)
        with open(path, 'rb') as f:
            return {'ino': st.st_ino, 'data': f.read(32).decode('latin1')}
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))


def unlinker(path, start, done, stop, out):
    """paired: one unlink per round, released with the rename. free: unlink in a loop."""
    got = []
    while True:
        if start is not None:
            start.wait()
        if stop.value:
            break
        got.append(call(os.unlink, path))
        if done is not None:
            done.wait()
    out.put(got)


def loop(mode, seconds, da, db):
    a, b = os.path.join(da, 'a'), os.path.join(da, 'b')
    ctx = multiprocessing.get_context('fork')
    paired = mode == 'paired'
    start, done = (ctx.Barrier(2, timeout=60), ctx.Barrier(2, timeout=60)) if paired else (None, None)
    stop, out = ctx.Value('i', 0), ctx.Queue()
    p = ctx.Process(target=unlinker, args=(os.path.join(db, 'b'), start, done, stop, out))
    p.start()
    renames, failed, other, end, n = Counter(), [], Counter(), time.monotonic() + seconds, 0
    try:
        while time.monotonic() < end:
            data = b'NEW%d' % n
            for what, path, payload in (('a', a, data), ('b', b, b'OLD'))[:2 if paired else 1]:
                r = call(make, path, payload)[0]
                if r != 'ok':
                    other['create %s %s' % (what, r)] += 1
            before = {'a': look(a)} if paired else None
            if paired:
                start.wait()
            r, s, e = call(os.rename, a, b)
            if paired:
                done.wait()
            renames[r] += 1
            if r != 'ok':
                failed.append({'round': n, 'errno': r, 'start': s, 'end': e, 'wrote': data.decode(),
                               'source_before': before, 'a_after': look(a), 'b_after': look(b),
                               'parent_ino': os.stat(da).st_ino})
                if r != 'ENOENT' or len(failed) > 2000:
                    other['rename ' + r] += 1
            elif paired:
                x, y = look(a), look(b)
                if x != 'ENOENT' or not (y == 'ENOENT' or (isinstance(y, dict) and y['data'] == data.decode())):
                    other['state after a good rename: a=%s b=%s' % (x, y)] += 1
            n += 1
    finally:
        stop.value = 1
        if paired:
            start.wait()
        unlinks = out.get(timeout=120)
        p.join(30)
    for f in failed:  # B's calls that overlap the failed rename, 20 ms either side
        f['unlinks_around'] = [[u, round(s - f['start'], 6), round(e - f['start'], 6)] for u, s, e in unlinks
                               if e > f['start'] - 0.02 and s < f['end'] + 0.02][:40]
    return {'seconds': seconds, 'rounds': n, 'rename': dict(renames), 'unlink': dict(Counter(u for u, _, _ in unlinks)),
            'other': dict(other), 'failed': failed}


def main():
    assert 'EFS_EVIDENCE_PORTS' in os.environ
    assert fuse_ok(), 'FUSE unavailable'
    OUT.mkdir(parents=True)
    work = Path(tempfile.mkdtemp(prefix='efs-race-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    leaders = [int(x) for x in os.environ.get('EFS_RACE_LEADERS', '3,3').split(',')]
    res = {'tree': str(tree), 'work': str(work), 'leaders': leaders, 'verdict': 'NOTRUN'}
    c = Cluster(work, 'c', [1, 2, 3], env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='16G')
        c.wait_members((1, 2, 3), 3, timeout=120)
        for group, member in zip((0, 2), leaders):
            place_leaders(c, member, groups=(group,))
        res['leaders_before'] = c.leader_placement(1)
        ma, mb = Mount(c, 1, 'mnta'), Mount(c, 2, 'mntb')
        if want['case']:
            runs = []
            for n in range(1, want['case'] + 1):
                p = subprocess.run([sys.executable, '-u', str(tree / 'tests/posix/posix_2client.py'), '--local',
                                    str(ma.path), str(mb.path), '--filter', CASE], stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, timeout=300)
                text = p.stdout.decode(errors='replace')
                runs.append({'n': n, 'rc': p.returncode, 'end': time.monotonic(),
                             'line': next((x for x in text.splitlines() if x.startswith(('pass ', 'FAIL '))), text[-300:])})
                print('case', n, p.returncode, runs[-1]['line'][:200], flush=True)
            res['case'] = runs
        for mode in ('paired', 'free'):
            if want[mode]:
                d = 'race-' + mode
                os.mkdir(os.path.join(ma.path, d))
                os.stat(os.path.join(mb.path, d))
                res[mode] = loop(mode, want[mode], os.path.join(ma.path, d), os.path.join(mb.path, d))
                x = res[mode]
                print(mode, x['rounds'], 'rename', x['rename'], 'unlink', x['unlink'], 'other', x['other'], flush=True)
        res['leaders_after'] = c.leader_placement(1)
        c.check_alive()
        want_line = 'transport tcp (EFS_TRANSPORT=tcp)'
        res['tcp_in_every_log'] = all(want_line in c.log(i) for i in (1, 2, 3)) and \
            all(want_line in p.read_text(errors='replace') for p in c.mount_logs)
        res['verdict'] = 'RUN'
    except BaseException as e:
        res['error'] = repr(e)[-3000:]
        raise
    finally:
        c.stop_all()
        for p in list(c.mount_logs) + sorted(c.dir.glob('n*.log')):
            shutil.copy(p, OUT / p.name)
        (OUT / 'result.json').write_text(json.dumps(res, indent=1))
        print('VERDICT', res['verdict'], res['work'], flush=True)


main()
