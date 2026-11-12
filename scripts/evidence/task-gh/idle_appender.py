#!/usr/bin/env python3
"""Task GH idle-appender reproducer: does an idle O_APPEND descriptor on mount A block appends from mount B?

usage: idle_appender.py --tree TREE --out DIR [--variants a,b,c,d5,d30,d120] [--a-records 50] [--b-records 20]
TREE is a built efs tree (tests/faults/efsd, efs-fuse, efs-mgmt); the helpers come from TREE/tests/k33_daemons.py.
Per variant a fresh 3-member loopback cluster (TCP, free ports) and two mounts A and B (both to node 1's address):
  A opens FILE O_APPEND and appends --a-records records of 4 KiB, then idles with the descriptor open:
    a  never fsyncs      b  fsyncs once after its last record      c  closes the descriptor
    k  as a, then A's efs-fuse is SIGKILLed (A's session is never revoked); B appends one record at a time for up to
       --k-cap seconds and the run records when (if ever) a call first returns 0
    dN as a, and B waits N seconds before its first append (d5, d30, d120); B writes 3 records in d variants
  B opens FILE O_APPEND and appends --b-records records of 4 KiB one at a time, timing each call (errno, seconds).
Writes DIR/<variant>.json (per-call times and errnos) and copies the member and mount logs to DIR/<variant>-logs/.
Client traces are on (EFS_OPID_TRACE, EFS_OPID_TRACE_VERBOSE) so one refused record can be followed in B's log.
"""
import argparse, json, os, shutil, sys, tempfile, time
from pathlib import Path

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--tree', required=True, type=Path)
ap.add_argument('--out', required=True, type=Path)
ap.add_argument('--variants', default='a,b,c,d5,d30,d120')
ap.add_argument('--a-records', type=int, default=50)
ap.add_argument('--b-records', type=int, default=20)
ap.add_argument('--k-cap', type=int, default=600)
args = ap.parse_args()
sys.path.insert(0, str(args.tree / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402

REC = 4096
args.out.mkdir(parents=True, exist_ok=True)
if not fuse_ok():
    sys.exit('no /dev/fuse, fusermount3 or efs-fuse')


def body(who, i):
    return (f'{who}{i:06d}'.encode() * 600)[:REC]


def one(variant):
    work = Path(tempfile.mkdtemp(prefix='efs-idle-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_OPID_TRACE='1', EFS_OPID_TRACE_VERBOSE='1')
    c = Cluster(work, 'c', [1, 2, 3], env)
    mounts, res = [], dict(variant=variant, a_records=args.a_records)
    try:
        c.start(1); c.start(2, join=1); c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        A, B = Mount(c, 1, 'A'), Mount(c, 1, 'B')
        mounts += [A, B]
        fa = A.path / 'f'
        fd = os.open(fa, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        t = time.time()
        for i in range(args.a_records):
            os.write(fd, body('A', i))
        res['a_write_s'] = round(time.time() - t, 3)
        if variant == 'b':
            os.fsync(fd)
        if variant == 'c':
            os.close(fd)
        res['a_idle_from'] = time.time()
        if variant == 'k':
            A.closing = True   # the watchdog must not call the death a failure
            A.p.kill(); A.p.wait()
            res['a_killed_at'] = time.time()
        wait = int(variant[1:]) if variant.startswith('d') else 0
        n = 3 if variant.startswith('d') else args.b_records
        time.sleep(wait)
        fb = B.path / 'f'
        calls = []
        bfd = os.open(fb, os.O_WRONLY | os.O_APPEND)
        k_end = time.time() + args.k_cap
        for i in range(n if variant != 'k' else 10**6):
            if variant == 'k' and (time.time() > k_end or (calls and not calls[-1]['errno'])):
                break
            b = time.time()
            try:
                os.write(bfd, body('B', i)); rc = 0
            except OSError as e:
                rc = e.errno
            calls.append(dict(i=i, start=b, seconds=round(time.time() - b, 3), errno=rc))
        res['b_wait_s'] = wait
        res['b_calls'] = calls
        res['b_errors'] = sorted({x['errno'] for x in calls if x['errno']})
        res['b_longest_s'] = max(x['seconds'] for x in calls)
        res['b_ok'] = sum(1 for x in calls if not x['errno'])
        res['a_held_open'] = variant != 'c'
        try:
            os.close(bfd)
        except OSError as e:
            res['b_close_errno'] = e.errno
        if variant == 'k':
            res['b_first_ok_after_kill_s'] = next((round(x['start'] + x['seconds'] - res['a_killed_at'], 1)
                                                   for x in calls if not x['errno']), None)
        if variant not in ('c', 'k'):
            b = time.time()
            try:
                os.close(fd); res['a_close_errno'] = 0
            except OSError as e:
                res['a_close_errno'] = e.errno
            res['a_close_s'] = round(time.time() - b, 3)
    finally:
        for m in mounts:
            m.close()
        c.stop_all()
        dest = args.out / f'{variant}-logs'
        dest.mkdir(exist_ok=True)
        for p in (work / 'c').glob('*.log'):
            shutil.copy(p, dest / p.name)
        shutil.rmtree(work, ignore_errors=True)
    (args.out / f'{variant}.json').write_text(json.dumps(res, indent=1))
    print(variant, json.dumps({k: v for k, v in res.items() if k != 'b_calls'}), flush=True)


for v in args.variants.split(','):
    one(v)
