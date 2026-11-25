#!/usr/bin/env python3
"""K159 step 2, review question: a pid that got ESTALE on open and then only stats keeps a pin (an open lease).
When is that lease released, and is another client's rename, unlink or truncate of the file blocked meanwhile?

Three loopback daemons (tests/k33_daemons.py), mount A on node 1 (the other client), mount B on node 2 (the pinned one).
Phase 1: A churns `d/f` (write tmp, rename over f, unlink f), B runs PIDS short-lived readers: each opens f until
`SECS` have passed and its last open failed ENOENT, stating `d/g` after every ENOENT (an armed pid's LOOKUP of a regular
file takes the pin), then exits. Phase 2 (the pins as left): lease count (kind 15) on every member and group; A renames
over, truncates and unlinks `d/g` with a 20 s alarm each, timed. Phase 3: the count every 5 s for IDLE seconds with no
open on B (the pin's age limit passes); then ONE open of d/g on B; the count again. The mount B log needs `-d` and the
K159P lines of scripts/evidence/k159/trace_patch.py (run it on the tree first, `wait-free` makes ESTALE common); without
them only the counts and timings are reported.
Run from the tree under test:  python3 scripts/evidence/k159/unconsumed_pin.py  -> one `UNCONSUMED-PIN {json}` line.
Env: K159_PIDS (60), K159_SECS (2), K159_IDLE (40), K159_KEEP=1 keeps the work dir. TMPDIR on the test host."""
import json, os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

PIDS = int(os.environ.get('K159_PIDS', '60'))
SECS = float(os.environ.get('K159_SECS', '2'))
IDLE = int(os.environ.get('K159_IDLE', '40'))
READER = r'''
import os, sys, time, errno
d, secs = sys.argv[1], float(sys.argv[2]); end = time.time() + secs
while True:
    try:
        fd = os.open(d + '/f', os.O_RDONLY); os.read(fd, 8); os.close(fd)
        if time.time() > end: break
    except OSError as e:
        try: os.stat(d + '/g')
        except OSError: pass
        if e.errno == errno.ENOENT and time.time() > end: break
time.sleep(0.2)
'''


def leases(c):
    """{node: {group: (leases, lease_edges)}} from kvdigest on every member and group."""
    out = {}
    for n in (1, 2, 3):
        for g in (0, 2):
            rc, txt = k.mgmt(c.env, 'kvdigest', c.ep(n), str(g))
            m = {int(a): int(b) for a, b in re.findall(r'^kind (\d+) count=(\d+)', txt, re.M)}
            out.setdefault(n, {})[g] = (m.get(15, 0), m.get(32, 0)) if rc == 0 else None
    return out


def total(l):
    return sum(v[0] for n in l.values() for v in n.values() if v)


def timed(fn, limit=20):
    t0 = time.monotonic(); res = 'ok'
    box = []

    def run():
        try: fn()
        except OSError as e: box.append(f'errno {e.errno}')
    th = threading.Thread(target=run, daemon=True); th.start(); th.join(limit)
    if th.is_alive(): res = 'BLOCKED > %ds' % limit
    elif box: res = box[0]
    return dict(op_seconds=round(time.monotonic() - t0, 3), result=res)


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE'); return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k159up-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    r = dict(pids=PIDS, secs=SECS, idle=IDLE)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        a = k.Mount(c, 1, 'mntA'); b = k.Mount(c, 2, 'mntB')
        da, db = a.path / 'd', b.path / 'd'
        da.mkdir(); (da / 'g').write_bytes(b'g' * 4096)
        r['leases_before'] = total(leases(c))
        stop = threading.Event()

        def churn():
            i = 0
            while not stop.is_set():
                i += 1
                (da / 'tmp').write_bytes(b'%06d' % i * 600); os.rename(da / 'tmp', da / 'f')
                try: os.unlink(da / 'f')
                except OSError: pass
        th = threading.Thread(target=churn); th.start()
        t0 = time.monotonic()
        for _ in range(PIDS):
            subprocess.run([sys.executable, '-c', READER, str(db), str(SECS)], timeout=120)
        stop.set(); th.join()
        r['phase1_seconds'] = round(time.monotonic() - t0, 1)
        (da / 'f').write_bytes(b'f')  # leave a file for the probe open later
        r['leases_after_readers'] = total(l1 := leases(c)); r['leases_after_readers_detail'] = l1
        r['a_rename_over_g'] = timed(lambda: (((da / 'tmp').write_bytes(b't' * 4096)), os.rename(da / 'tmp', da / 'g')))
        r['a_truncate_g'] = timed(lambda: os.truncate(da / 'g', 0))
        r['a_unlink_g'] = timed(lambda: os.unlink(da / 'g'))
        r['leases_after_a_ops'] = total(leases(c))
        (da / 'g').write_bytes(b'g' * 4096)
        series = []
        for s in range(0, IDLE + 1, 5):
            series.append((s, total(leases(c)))); time.sleep(5)
        r['idle_series'] = series
        fd = os.open(db / 'g', os.O_RDONLY); os.close(fd)  # the one open on B
        time.sleep(1)
        r['leases_after_probe_open'] = total(leases(c))
        log = b.text()
        r['k159p'] = {w: len(re.findall(w, log)) for w in ('K159P open_done pid=\\d+ rc=-116', 'K159P armed-lookup', 'K159P release')}
        if os.environ.get('K159_KEEP'):
            print('kept', work)
    finally:
        c.stop_all()
        print('UNCONSUMED-PIN ' + json.dumps(r), flush=True)
        # Pass: the other mount's rename, truncate and unlink of a pinned name were not blocked or refused. The lease counts are reported, not asserted.
        bad = [k for k in ('a_rename_over_g', 'a_truncate_g', 'a_unlink_g') if r.get(k, {}).get('result') != 'ok']
        print('VERDICT K159 ' + ('FAIL ' + ','.join(bad) if bad or 'a_unlink_g' not in r else 'PASS'), flush=True)
    if not os.environ.get('K159_KEEP'):
        ed = Path.home() / 'bin' / 'edelete'
        if ed.exists(): subprocess.run([str(ed), '--force', '--delete', str(work)])
        else: print('kept (no ~/bin/edelete)', work)
    return 1 if bad or 'a_unlink_g' not in r else 0


if __name__ == '__main__':
    sys.exit(main())
