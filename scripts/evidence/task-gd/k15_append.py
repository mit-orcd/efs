#!/usr/bin/env python3
"""K15 distinct-host append case, run from the Mac as a qualify plugin (W52 20k and the step-down 8k of Task N,
but on a cluster whose members and two mounts sit on different hosts).

WPH writers per mount host (two mounts, so two sessions) each hold one O_APPEND descriptor on one shared file and write
RECORDS/(2*WPH) records of 4096 bytes, then fsync. With --failover step-down the controller steps down the leaders of
both metadata groups (efs-mgmt raft-step-down) every INTERVAL s while they run. Afterwards the file is read through both
mounts. PASS: no write/fsync/close error, no write over BOUND s, every acknowledged record present exactly once, intact
and in its writer's order in both views, no other record, no zero hole, no foreign bytes, no REPORT receive timeout.

--lost-reply: the first mount's client is an EFS_FAULTS=1 build (`sources` of the cluster description) with
EFS_FAULT_APPEND_LOSE_EVERY in private_cluster.env; the second mount's writers are the peer. Then a write may fail, and
zero holes may appear, only as tests/live/append_failover.py account() allows, and at least one reply must be lost.
Requires --cold. Records are judged by identity, not by count: each carries its writer and sequence number. Every
acknowledged one must be there once, byte-exact and in order; one whose write() returned an error may be there or not
and is named in the result. The longest write() and fsync() are recorded beside the bound (a REPORT runs inside them;
the client logs no time for a REPORT under 1 s).
--cold: after the warm reads, stop both mounts and all members, start them again and read through both once more."""
import argparse, json, math, re, sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import gd_lib
from gd_lib import ssh, leaders, mgmt, finish, collect
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests' / 'live'))
from append_failover import account, client_events  # noqa: E402

WRITE = r'''
import os, sys, time, json, threading, hashlib
path, w0, nw, count = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
def rec(w, s):
    head = 'K15 W%02d S%06d ' % (w, s)
    head += hashlib.sha256(head.encode()).hexdigest()[:16] + ' '
    return (head + 'x' * (4095 - len(head))).encode() + b'\n'
res = {}
def run(w):
    r = dict(acked=[], errors=[], fsync=None, closed=False, complete=False,
             exceptions=[], max_write_s=0.0, fsync_s=None)
    res[w] = r
    fd = None
    stage = 'open'
    try:
        fd = os.open(path, os.O_WRONLY | os.O_APPEND)
        stage = 'write'
        for s in range(count):
            t0 = time.monotonic()
            try:
                n = os.write(fd, rec(w, s))
                if n != 4096: raise RuntimeError('short write %d' % n)
                r['acked'].append(s)
            except OSError as e:
                r['errors'].append((s, e.errno))
            r['max_write_s'] = max(r['max_write_s'], time.monotonic() - t0)
        stage = 'fsync'
        t0 = time.monotonic()
        os.fsync(fd)
        r['fsync_s'] = time.monotonic() - t0
        r['fsync'] = 0
    except Exception as e:
        r['exceptions'].append((stage, repr(e)))
    finally:
        if fd is not None:
            try:
                os.close(fd)
                r['closed'] = True
            except Exception as e:
                r['exceptions'].append(('close', repr(e)))
    r['complete'] = not r['exceptions'] and r['closed'] and r['fsync'] == 0
ts = [threading.Thread(target=run, args=(w0 + i,)) for i in range(nw)]
[t.start() for t in ts]; [t.join() for t in ts]
print(json.dumps({str(w): dict(acked=len(r['acked']), acked_seq=r['acked'], errors=r['errors'][:20], failed=[s for s, _ in r['errors']], nerr=len(r['errors']), fsync=r['fsync'], closed=r['closed'], complete=r['complete'], exceptions=r['exceptions'], max_write_s=r['max_write_s'], fsync_s=r['fsync_s']) for w, r in res.items()}))
'''

READ = r'''
import os, sys, json, hashlib, collections
data = open(sys.argv[1], 'rb').read(); seen = collections.defaultdict(collections.Counter); bad = []; holes = 0; last = {}; disorder = 0
for off in range(0, len(data), 4096):
    b = data[off:off + 4096]
    if len(b) < 4096 or b == bytes(4096): holes += 1; continue
    try:
        t = b.decode(); w, s = int(t[5:7]), int(t[9:15]); dig = t[16:32]
        ok = t[:4] == 'K15 ' and t[32] == ' ' and hashlib.sha256(t[:16].encode()).hexdigest()[:16] == dig and set(t[33:-1]) <= {'x'} and t[-1] == '\n'
    except Exception: ok = False
    if not ok: bad.append(off); continue
    seen[w][s] += 1
    disorder += s <= last.get(w, -1); last[w] = s
print(json.dumps(dict(size=len(data), sha256=hashlib.sha256(data).hexdigest(), holes=holes, bad=bad[:10], nbad=len(bad), disorder=disorder, writers={str(w): dict(distinct=len(c), dup=sum(v - 1 for v in c.values()), seqs=sorted(c)) for w, c in seen.items()})))
'''


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--cluster', required=True); ap.add_argument('--out', required=True)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument('--source', required=True); ap.add_argument('--records', type=int, default=20000)
    ap.add_argument('--wph', type=int, default=2); ap.add_argument('--failover', default='none', choices=['none', 'step-down'])
    ap.add_argument('--interval', type=float, default=4); ap.add_argument('--first-event', type=float, default=3)
    ap.add_argument('--bound', type=float, default=30)
    ap.add_argument('--lost-reply', action='store_true'); ap.add_argument('--cold', action='store_true'); a = ap.parse_args()
    if not math.isfinite(a.bound) or a.bound <= 0:
        ap.error('need a positive finite write bound')
    cl = json.loads(Path(a.cluster).read_text()); out = Path(a.out); out.mkdir(parents=True, exist_ok=True); gd_lib.use(cl)
    mounts = cl['mounts'][:2]
    if len(mounts) != 2 or a.wph <= 0 or a.records <= 0 or a.records % (2 * a.wph):
        ap.error('need two mounts and a positive whole number of records per writer')
    per = a.records // (len(mounts) * a.wph)
    if a.lost_reply and not a.cold:
        ap.error('lost-reply requires --cold for four views')
    if a.lost_reply and (a.wph != 2 or mounts[0]['host'] == mounts[1]['host']):
        ap.error('lost-reply requires two writers each on distinct lossy and peer hosts')
    name = f'gd-k15-{int(time.time())}'
    for m in mounts[:1]:
        rc, _, e = ssh(m['host'], f'touch {m["path"]}/{name}'); assert rc == 0, e
    stop = threading.Event(); events = []; results = {}

    def writer(k, m):
        results[k] = ssh(m['host'], f'python3 - {m["path"]}/{name} {k * a.wph} {a.wph} {per}', stdin=WRITE, timeout=3600)
    ths = [threading.Thread(target=writer, args=(k, m)) for k, m in enumerate(mounts)]
    [t.start() for t in ths]
    def fail_over():
        time.sleep(a.first_event)
        while not stop.is_set():
            for g, (i, addr, term) in sorted(leaders(cl, a.source).items()):
                rc, text = mgmt(cl, a.source, 'raft-step-down', addr, g)
                events.append(dict(t=time.time(), group=g, old=addr, old_term=term, rc=rc, out=text.strip()[-120:]))
            stop.wait(a.interval)
    fo = threading.Thread(target=fail_over) if a.failover == 'step-down' else None
    t0 = time.monotonic()
    if fo: fo.start()
    [t.join() for t in ths]; stop.set()
    if fo: fo.join()
    secs = round(time.monotonic() - t0, 1)
    acked, failed, bad = {}, {}, []
    outcomes = {}
    if set(results) != set(range(len(mounts))):
        bad.append('missing writer host result')
    for k, (rc, text, err) in sorted(results.items()):
        if rc:
            bad.append(f'writer host {k}: rc={rc} {err.strip()[-200:]}')
        try: r = json.loads(text.strip().splitlines()[-1])
        except Exception: bad.append(f'writer host {k}: rc={rc} output unreadable: {err.strip()[-200:]}'); continue
        if not isinstance(r, dict) or set(r) != {str(k * a.wph + i) for i in range(a.wph)}:
            bad.append(f'writer host {k}: unexpected writer set')
            continue
        for w, v in r.items():
            if not isinstance(v, dict) or not isinstance(v.get('acked_seq'), list) or not isinstance(v.get('failed'), list):
                bad.append(f'writer {w}: missing sequence evidence')
                continue
            receipt = outcomes[w] = {key: v.get(key) for key in
                ('acked', 'nerr', 'fsync', 'closed', 'complete', 'exceptions', 'max_write_s', 'fsync_s')}
            receipt.update(host=mounts[k]['host'], expected=per, partition=False)
            if (v.get('complete') is not True or v.get('closed') is not True
                    or type(v.get('fsync')) is not int or v['fsync'] != 0 or v.get('exceptions') != []):
                bad.append(f'writer {w}: incomplete or failed {v.get("exceptions")}')
            ok, errs = v['acked_seq'], v['failed']
            if (type(v.get('acked')) is not int or type(v.get('nerr')) is not int
                    or len(ok) != v['acked'] or len(errs) != v['nerr']
                    or any(type(i) is not int for i in ok + errs)
                    or sorted(ok + errs) != list(range(per))):
                bad.append(f'writer {w}: incomplete or overlapping sequence partition')
                continue
            receipt['partition'] = True
            if a.lost_reply and k == 1 and len(ok) != per:
                bad.append(f'peer writer {w}: {len(ok)} of {per} acknowledged')
            acked[int(w)] = set(v['acked_seq']); failed[int(w)] = v['failed']
            if v['fsync'] or (v['nerr'] and not a.lost_reply):
                bad.append(f'writer {w}: {v["nerr"]} write errors {v["errors"][:3]}, fsync/close {v["fsync"]}')
            for field, call in (('max_write_s', 'write'), ('fsync_s', 'fsync')):
                elapsed = v.get(field)
                if (type(elapsed) not in (float, int) or elapsed < 0
                        or (type(elapsed) is float and not math.isfinite(elapsed))):
                    receipt[field] = None
                    bad.append(f'writer {w}: invalid or missing {call} duration')
                elif elapsed >= a.bound:
                    bad.append(f'writer {w}: a {call} took {elapsed} s')
    lost, abandons = [], []
    for m in mounts:
        text = gd_lib.client_log(m)
        got_lost, got_ab = client_events(text, m['host']); lost += got_lost; abandons += got_ab
        late = re.findall(r'inode-rpc: retry type=67 .*why=recv(?!.* cut=conn ).*', text)
        if late: bad.append(f'{m["host"]}: {len(late)} REPORT receive timeouts, first: {late[0][:200]}')
    accounting = None
    if lost and not a.lost_reply:
        bad.append("unexpected reserve loss in clean arm")
    if a.lost_reply:
        if any(e['mount'] != mounts[0]['host'] for e in lost):
            bad.append('injected loss outside first mount')
        accounting = account(failed, lost, abandons)
        # The application sequence is per writer. The reserve sequence is
        # per session. Neither ordering nor matching totals connects them.
        accounting['loss_join'] = 'unavailable'
        accounting['failed_sequences'] = failed
        accounting['lost_reservations'] = lost
        bad += accounting['mismatches']
        if not lost: bad.append('no reply was lost: the fault did not run')
        if accounting['accounted_failures']:
            bad.append(f'{accounting["accounted_failures"]} write failures that are not injected losses')
    holes_max = accounting['holes_max'] if accounting else 0
    total = sum(len(s) for s in acked.values())
    views = {}
    failed_records = {}  # writer -> sequence -> the views that hold it

    def read_views(label):
        for m in mounts:
            key = f'{label} {m["host"]}'
            rc, text, err = ssh(m['host'], f'python3 - {m["path"]}/{name}', stdin=READ, timeout=1800)
            try: v = json.loads(text.strip().splitlines()[-1])
            except Exception: bad.append(f'{key}: read failed rc={rc}: {err.strip()[-200:]}'); continue
            if rc:
                bad.append(f'{key}: read exited {rc}')
            if not re.fullmatch('[0-9a-f]{64}', v.get('sha256', '')):
                bad.append(f'{key}: missing image digest')
            views[key] = dict(sha256=v.get('sha256'), size=v['size'], holes=v['holes'], nbad=v['nbad'], disorder=v['disorder'],
                              dup=sum(x['dup'] for x in v['writers'].values()))
            if v['holes'] > holes_max or v['nbad'] or v['disorder']:
                bad.append(f'{key} view: {v["holes"]} zero holes/short (allowed {holes_max}), {v["nbad"]} bad records, '
                           f'{v["disorder"]} out of order')
            visible = 0
            unknown = set(v['writers']) - {str(w) for w in acked}
            if unknown:
                bad.append(f'{key} view: records of unknown writers {sorted(unknown)}')
            for w, s in acked.items():
                got = v['writers'].get(str(w), dict(seqs=[], dup=0))
                have = set(got['seqs']); miss, extra = s - have, have - s - set(failed[w])
                for q in failed[w]:
                    seen = failed_records.setdefault(str(w), {}).setdefault(str(q), [])
                    if q in have:
                        seen.append(key); visible += 1
                if miss or extra or got['dup']:
                    bad.append(f'{key} view writer {w}: acknowledged records missing {sorted(miss)[:10]}, records never '
                               f'written {sorted(extra)[:10]}, {got["dup"]} duplicated')
            if v['size'] != 4096 * (total + visible + v['holes']):
                bad.append(f'{key} view: size {v["size"]}, want 4096 x ({total} acknowledged + {visible} failed but '
                           f'present + {v["holes"]} holes)')
    read_views('warm')
    if a.cold:
        control, g = gd_lib.control(cl)

        def step(what, rc, text):
            if rc: raise SystemExit(f'cold restart: {what} failed rc={rc}: {text[-300:]}')
        for m in mounts: step('client stop', *control.client_stop(g, m))
        step('cluster stop', *control.stop_cluster(g))
        step('cluster start', *control.start_cluster(g))
        for m in mounts: step('client start', *control.client_start(g, m))
        read_views('cold')
    if len(views) != (4 if a.cold else 2) or len({v['sha256'] for v in views.values()}) != 1:
        bad.append('missing or inconsistent file views')
    if not a.keep:
        ssh(mounts[0]['host'], f'rm -f {mounts[0]["path"]}/{name}')
    collect(cl, out)
    named = ', '.join(f'w{w} s{q} {"present" if seen else "absent"}'
                      for w, qs in sorted(failed_records.items()) for q, seen in sorted(qs.items(), key=lambda i: int(i[0])))
    times = [r[f] for r in outcomes.values() for f in ('max_write_s', 'fsync_s') if r.get(f) is not None]
    longest = max(times, default=None)
    doc = dict(summary=dict(transport=cl.get('transport'), records=a.records, writer_outcomes=outcomes, acknowledged=total, seconds=secs, failover=a.failover,
                            step_downs=len(events), step_down_failed=sum(1 for e in events if e['rc']), accounting=accounting, views=views,
                            failed_records=failed_records, longest_write_or_fsync_s=longest, bound_s=a.bound), events=events)
    finish(out, 'FAIL' if bad else 'PASS', '; '.join(bad) or f'{total} acknowledged records exact in {len(views)} views, {len(lost)} lost replies, {len(events)} step-downs, {secs} s, '
           f'longest write or fsync {longest} s (bound {a.bound} s)' + (f'; failed calls: {named}' if named else ''), doc)


main()
