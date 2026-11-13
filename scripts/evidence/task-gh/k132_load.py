#!/usr/bin/env python3
"""Review gh3 load driver: one workload on a fresh 3-member loopback cluster (TCP), one JSON result line.

usage: k132_load.py --tree TREE --workload pause|cont|churn|fence [--seconds 30] [--threads 4] [--label L] [--keep DIR]
The timed loop of pause and cont is the author's (scripts/evidence/task-gh/k129_cost.py): 4 KiB records, O_APPEND,
one file per thread, pause = 50 ms after every 100 records. Added here: every record is unique (writer tag and
sequence number), every call is timed (calls over 2 s, slowest), and after the writers closed their files a SECOND
mount reads every file back: an acknowledged record must be present exactly once and intact, a record whose write
failed at most once, nothing else may be in the file.
  pause  one mount, N threads, own files, the 50 ms pause
  cont   as pause, no pause
  churn  mounts A and B append to ONE shared file for --seconds; a third client C appends to the same file for 4 s,
         closes it and is unmounted (clean unmount = session revoke), then is mounted again: three times in the run
  mixed  as cont, plus ONE more thread of the same mount (same session, same directory) that in a loop creates a new
         file (O_CREAT|O_EXCL, close) and sets the times of a file of its own (utimens), 50 ms apart; each call timed.
         utimens takes the session row as a shared guard since K132. The CREATE here is a plain create: it never
         reaches the hashed-directory CREATE with a pending lease, so that path is untested by this driver.
  crash  as cont; after 8 s the member that leads the most Raft groups is SIGKILLed (a transaction coordinator dies
         with PREPAREs outstanding), the writers go on to --seconds, close, and the mount is unmounted: its session
         revoke (FENCE_LOC on the session row) must complete, i.e. no intent or guard of a dead coordinator is left
         on the row; then the read back through a mount on a surviving member
  fence  one mount, N threads, own files, no pause; after 10 s `efs-mgmt raft-session fence UUID` revokes the LIVE
         appending session; the time and exit of the fence, the writes acknowledged after it returned, and the read
         back (no duplicate, nothing corrupt; a record acknowledged but never published may be absent: the session
         was revoked before its publication, as after a client crash) are recorded; file sizes are read twice 5 s apart
"""
import argparse, json, os, re, signal, sys, tempfile, threading, time, shutil
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument('--tree', required=True, type=Path)
ap.add_argument('--workload', required=True, choices=['pause', 'cont', 'churn', 'fence', 'mixed', 'crash'])
ap.add_argument('--seconds', type=int, default=30)
ap.add_argument('--threads', type=int, default=4)
ap.add_argument('--label', default='')
ap.add_argument('--victim-group', type=int, default=-1, help='crash: kill the leader of this Raft group (default: the member leading most groups)')
ap.add_argument('--keep', type=Path)
args = ap.parse_args()
sys.path.insert(0, str(args.tree / 'tests'))
from k33_daemons import Cluster, Mount, mgmt  # noqa: E402

REC = 4096
work = Path(tempfile.mkdtemp(prefix='efs-gh3-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp', EFS_RPC_PROF='1')
c = Cluster(work, 'c', [1, 2, 3], env)
mounts = []
res = dict(label=args.label, tree=str(args.tree), workload=args.workload, seconds=args.seconds, threads=args.threads)
lock = threading.Lock()
W = {}   # tag -> dict(file, acked=[seq], failed=[seq], errnos, over2, worst, calls, ack_times)


def body(tag, i):
    return (f'{tag}:{i:08d}|'.encode() * 400)[:REC]


def writer(tag, path, pause, stop, fname, halt=None, stop_on_error=False):
    st = dict(file=fname, acked=[], failed=[], errnos=set(), over2=0, worst=0.0, calls=0, ack_t=[])
    with lock:
        W[tag] = st
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    except OSError as x:
        st['errnos'].add(x.errno); st['open_failed'] = x.errno
        return
    i = n = 0
    while time.time() < stop and not (halt and halt.is_set()):
        t = time.time()
        try:
            got = os.write(fd, body(tag, i))
            if got != REC:
                st['errnos'].add(-got); st['failed'].append(i)
            else:
                st['acked'].append(i); st['ack_t'].append(time.time()); n += 1
        except OSError as x:
            st['failed'].append(i); st['errnos'].add(x.errno)
            print(f'ERR t={time.time():.3f} {tag} seq={i} errno={x.errno} after {time.time() - t:.3f}s', file=sys.stderr, flush=True)
            if stop_on_error:
                break
        d = time.time() - t
        st['calls'] += 1; st['worst'] = max(st['worst'], d); st['over2'] += d > 2.0
        i += 1
        if pause and n % 100 == 0:
            time.sleep(0.05)
    try:
        os.close(fd)
    except OSError as x:
        st['errnos'].add(x.errno); st['close_errno'] = x.errno


def verify(vmount, strict=True):
    """Read every file through vmount. Returns dict(missing, dup, corrupt, unknown, unacked_present, wait_s)."""
    files = {}
    for tag, st in W.items():
        files.setdefault(st['file'], []).append(tag)
    out = dict(missing=0, dup=0, corrupt=0, unknown=0, unacked_present=0, holes=0, wait_s=0.0, records_in_files=0)
    t0 = time.time()
    for fname, tags in files.items():
        want = sum(len(W[t]['acked']) for t in tags) * REC
        p = vmount.path / fname
        end = time.time() + 30
        while strict and time.time() < end:
            try:
                if os.stat(p).st_size >= want:
                    break
            except OSError:
                pass
            time.sleep(0.2)
        try:
            data = p.read_bytes()
        except OSError as x:
            out['read_errno'] = x.errno; out['missing'] += want // REC
            continue
        if len(data) % REC:
            out['corrupt'] += 1
        seen = {}
        for k in range(len(data) // REC):
            r = data[k * REC:(k + 1) * REC]
            if r == bytes(REC):   # a reservation retired as a hole (revoked session): zeros, not corruption
                out['holes'] += 1
                continue
            m = re.match(rb'([A-Za-z0-9]+):(\d{8})\|', r)
            if not m or r != body(m.group(1).decode(), int(m.group(2))):
                out['corrupt'] += 1
                continue
            key = (m.group(1).decode(), int(m.group(2)))
            seen[key] = seen.get(key, 0) + 1
        out['records_in_files'] += len(seen)
        out['dup'] += sum(1 for v in seen.values() if v > 1)
        for t in tags:
            acked, failed = set(W[t]['acked']), set(W[t]['failed'])
            out['missing'] += sum(1 for i in acked if (t, i) not in seen)
            out['unacked_present'] += sum(1 for i in failed if (t, i) in seen)
        out['unknown'] += sum(1 for (t, i) in seen if t not in tags or (i not in W[t]['acked'] and i not in W[t]['failed']))
    out['wait_s'] = round(time.time() - t0, 2)
    return out


try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    a = Mount(c, 1, 'A'); mounts.append(a)
    stop = time.time() + args.seconds
    t0 = time.time()
    if args.workload in ('pause', 'cont', 'mixed'):
        ts = [threading.Thread(target=writer, args=(f'w{i}', a.path / f'f{i}', args.workload == 'pause', stop, f'f{i}'))
              for i in range(args.threads)]
        side = dict(creates=0, create_worst=0.0, create_over2=0, utimes=0, utime_worst=0.0, utime_over2=0, errnos=[], durs=[])

        def sideops():
            own = a.path / 'side'
            try:
                own.write_bytes(b'x')
            except OSError as x:
                side['errnos'].append(('init', x.errno)); return
            k = 0
            while time.time() < stop:
                t = time.time()
                try:
                    os.close(os.open(a.path / f'n{k:06d}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)); side['creates'] += 1
                except OSError as x:
                    side['errnos'].append(('create', x.errno))
                d = time.time() - t; side['create_worst'] = max(side['create_worst'], d); side['create_over2'] += d > 2.0; side['durs'].append(d)
                t = time.time()
                try:
                    os.utime(own, ns=(1700000000 * 10**9 + k, 1700000000 * 10**9 + k)); side['utimes'] += 1
                except OSError as x:
                    side['errnos'].append(('utime', x.errno))
                d = time.time() - t; side['utime_worst'] = max(side['utime_worst'], d); side['utime_over2'] += d > 2.0
                k += 1
                time.sleep(0.05)
        if args.workload == 'mixed':
            ts.append(threading.Thread(target=sideops))
        for t in ts: t.start()
        for t in ts: t.join()
        if args.workload == 'mixed':
            d = sorted(side.pop('durs')) or [0]
            side.update(create_p50=round(d[len(d) // 2], 3), create_p99=round(d[int(len(d) * 0.99)], 3),
                        create_worst=round(side['create_worst'], 3), utime_worst=round(side['utime_worst'], 3),
                        errnos=sorted(set(side['errnos']))[:10], n_err=len(side['errnos']))
            res['side'] = side
    elif args.workload == 'churn':
        b = Mount(c, 1, 'B'); mounts.append(b)
        (a.path / 'f').write_bytes(b'')
        stop = time.time() + args.seconds; t0 = time.time()
        ts = [threading.Thread(target=writer, args=(tag, m.path / 'f', False, stop, 'f')) for tag, m in (('A', a), ('B', b))]
        for t in ts: t.start()
        cyc = []
        for k in range(3):
            time.sleep(2)
            m = Mount(c, 1, f'C{k}')
            tag = f'C{k}'
            wt = threading.Thread(target=writer, args=(tag, m.path / 'f', False, time.time() + 4, 'f'))
            wt.start(); wt.join()
            tu = time.time(); m.close()
            log = m.logp.read_text(errors='replace')
            rv = re.findall(r'session revoked at unmount[^\n]*', log)
            cyc.append(dict(unmount_s=round(time.time() - tu, 2), exit=m.p.returncode, revoke=rv[-1][:160] if rv else None,
                            c_errnos=sorted(W[tag]['errnos']), c_acked=len(W[tag]['acked'])))
        for t in ts: t.join()
        res['cycles'] = cyc
    elif args.workload == 'crash':
        ts = [threading.Thread(target=writer, args=(f'w{i}', a.path / f'f{i}', False, stop, f'f{i}')) for i in range(args.threads)]
        for t in ts: t.start()
        time.sleep(8)
        led = c.leader_placement(1)
        cnt = {}
        for g, nid in led.items(): cnt[nid] = cnt.get(nid, 0) + 1
        victim = max(cnt, key=lambda k: (cnt[k], k))
        if args.victim_group >= 0:
            victim = led[args.victim_group]
        c.expect_exit(victim); c.stop(victim, signal.SIGKILL)
        res.update(leaders={str(g): n for g, n in led.items()}, victim=victim, killed_at_s=round(time.time() - t0, 1))
        for t in ts: t.join()
        tu = time.time(); a.close(); mounts.remove(a)
        rv = re.findall(r'session revoked at unmount[^\n]*|unmount not clean[^\n]*', a.logp.read_text(errors='replace'))
        res.update(unmount_s=round(time.time() - tu, 2), unmount_exit=a.p.returncode, revoke=[x[:200] for x in rv[-2:]])
        survivor = [i for i in (1, 2, 3) if i != victim][0]
    else:  # fence
        uuid = None
        end = time.time() + 10
        while not uuid and time.time() < end:
            g = re.search(r'session uuid=([0-9a-f]{32})', a.logp.read_text(errors='replace'))
            uuid = g.group(1) if g else None
            time.sleep(0.1)
        assert uuid, 'no session uuid in the mount log'
        halt = threading.Event()
        stop = time.time() + args.seconds; t0 = time.time()
        ts = [threading.Thread(target=writer, args=(f'w{i}', a.path / f'f{i}', False, stop, f'f{i}', halt, True))
              for i in range(args.threads)]
        for t in ts: t.start()
        time.sleep(10)
        before = sum(len(s['acked']) for s in W.values())
        tf = time.time()
        frc, fout = mgmt(env, 'raft-session', c.ep(1), 'fence', uuid)
        tfe = time.time()
        res.update(fence_exit=frc, fence_s=round(tfe - tf, 2), fence_out=fout.strip()[-300:], acked_before_fence=before)
        if frc != 0:   # a refused fence: try again up to 60 s, as an operator would
            tries = 1
            while frc != 0 and time.time() - tf < 60:
                frc, fout = mgmt(env, 'raft-session', c.ep(1), 'fence', uuid); tries += 1
            tfe = time.time()
            res.update(fence_retry_exit=frc, fence_total_s=round(tfe - tf, 2), fence_tries=tries, fence_retry_out=fout.strip()[-300:])
        time.sleep(3)
        halt.set()
        for t in ts: t.join(60)
        res['writers_stuck'] = sum(t.is_alive() for t in ts)
        res['acked_after_fence_returned'] = sum(1 for s in W.values() for x in s['ack_t'] if x > tfe + 0.05) if frc == 0 else None
        res['last_ack_after_fence_s'] = round(max([x for s in W.values() for x in s['ack_t']] + [0]) - tfe, 3)
    wall = time.time() - t0
    acked = sum(len(s['acked']) for s in W.values())
    main_tags = [t for t in W if not t.startswith('C')]
    res.update(records=acked, records_per_s=round(acked / wall, 1),
               calls=sum(s['calls'] for s in W.values()),
               errors=sum(len(s['failed']) for s in W.values()),
               errnos=sorted({x for s in W.values() for x in s['errnos']}),
               main_errors=sum(len(W[t]['failed']) for t in main_tags),
               over2=sum(s['over2'] for s in W.values()), slowest_s=round(max(s['worst'] for s in W.values()), 3))
    v = Mount(c, survivor if args.workload == 'crash' else 1, 'V'); mounts.append(v)
    if args.workload == 'fence':
        s1 = {f.name: f.stat().st_size for f in sorted(v.path.iterdir())}
        time.sleep(5)
        s2 = {f.name: f.stat().st_size for f in sorted(v.path.iterdir())}
        res['sizes_stable_after_fence'] = s1 == s2
        res['verify'] = verify(v, strict=False)
        res['published_records'] = sum(s2.values()) // REC
    else:
        res['verify'] = verify(v)
    vv = res['verify']
    bad = vv['dup'] or vv['corrupt'] or vv['unknown'] or (args.workload != 'fence' and (vv['missing'] or vv['holes']))
    res['verdict'] = 'FAIL' if bad else 'ok'
except BaseException as x:   # one line always
    res['exception'] = repr(x)[:400]; res['verdict'] = 'EXC'
finally:
    for m in list(mounts):
        try:
            m.close()
        except Exception as x:
            res.setdefault('close_exc', repr(x)[:200])
    rep = 0
    for m in mounts:
        try:
            for line in m.logp.read_text(errors='replace').splitlines():
                g = re.search(r'RPC-PROF .* report=(\d+)/', line)
                if g: rep += int(g.group(1))
        except OSError:
            pass
    res['reports'] = rep
    try:
        c.stop_all()
    except BaseException as x:
        res['stop_exc'] = repr(x)[:200]
    if args.keep and (res.get('verdict') != 'ok' or res.get('errors') or res.get('over2') or args.workload == 'fence'):
        args.keep.mkdir(parents=True, exist_ok=True)
        for lg in work.rglob('*.log'):
            shutil.copy(lg, args.keep / f'{args.label}-{lg.name}')
    shutil.rmtree(work, ignore_errors=True)
print(json.dumps(res), flush=True)
