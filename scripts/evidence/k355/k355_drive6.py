#!/usr/bin/env python3
"""K355/K356 round driver, runs on the mount host (fcstor005). Fills 96 GiB-class sets through the mount with random
bytes using WRITERS threads, frees by CELL (unlink | truncate | overwrite) with WRITERS threads, and samples each member's
own gc-status every 0.5 s until the journal reports empty. Writes OUTDIR/calls_end (marker, read by the orchestrator for
the restart arm), gc.csv, summary.json and done.
Usage: k355_drive.py RUN CELL NFILES SIZE_MIB WRITERS MEMBERS(a,b,c) MNT OUTDIR"""
import json, os, re, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor

RUN, CELL, NFILES, SIZE_MIB, WRITERS, MEMBERS, MNT, OUTDIR = sys.argv[1:9]
NFILES = int(NFILES); SIZE = int(SIZE_MIB) << 20; WRITERS = int(WRITERS)
MEMBERS = MEMBERS.split(',')
MGMT = os.path.expanduser('~/k355/efs-mgmt')
CH = 8 << 20
FIELDS = ['reclaim_deleted', 'journal_records', 'reclaim_pending_bytes', 'reclaim_credited_bytes']
os.makedirs(OUTDIR, exist_ok=True)
rows = []; stop = threading.Event()

def gc(m):
    out = subprocess.run([MGMT, 'gc-status', m], capture_output=True, text=True, timeout=20).stdout
    d = {}
    for f in FIELDS:
        mm = re.search(r'\b' + f + r'=(\d+)', out)
        d[f] = int(mm.group(1)) if mm else None
    return d

def sampler():
    while not stop.is_set():
        t = time.time()
        for m in MEMBERS:
            try:
                v = gc(m)
            except Exception:
                v = {f: None for f in FIELDS}
            rows.append((t, m, v))
        stop.wait(0.5)

HOSTOF = {'10.1.223.61': 'fcstor007', '10.1.223.62': 'fcstor008', '10.1.223.66': 'fcstor012'}
def settle():
    """Hold the first call until every member's own df counts (its sampler file, on the shared home) are unchanged
    for 10 s. Writes OUTDIR/settled with the flat values and the wait."""
    t0 = time.time(); flat = {}
    while time.time() - t0 < 900:
        ok = True
        for m in MEMBERS:
            f = os.path.expanduser(f"~/k355/out/{RUN}.sample.{HOSTOF[m.split(':')[0]]}.csv")
            try:
                rows = [l.split(',') for l in open(f).read().splitlines()[1:]]
            except OSError:
                ok = False; break
            rows = [r for r in rows if len(r) >= 3]
            now = time.time()
            last10 = [r for r in rows if now - float(r[0]) <= 10.0]
            if len(last10) < 15 or float(last10[0][0]) > now - 9.5 or len({(r[1], r[2]) for r in last10}) != 1:
                ok = False; break
            flat[m] = {'inodes_used': int(last10[-1][1]), 'bytes_used': int(last10[-1][2])}
        if ok:
            break
        time.sleep(1)
    with open(os.path.join(OUTDIR, 'settled'), 'w') as fh:
        fh.write(json.dumps({'settle_wait_s': round(time.time() - t0, 1), 'settled_ok': ok, 'flat': flat}) + '\n')

def flat_wait(tce):
    """Wait until every member's sampler file shows unchanged used inodes for 10 s after the calls; cap 900 s."""
    t0 = time.time()
    while time.time() - t0 < 900:
        ok = True
        now = time.time()
        for m in MEMBERS:
            f = os.path.expanduser(f"~/k355/out/{RUN}.sample.{HOSTOF[m.split(':')[0]]}.csv")
            try:
                rows = [l.split(',') for l in open(f).read().splitlines()[1:]]
            except OSError:
                ok = False; break
            rows = [r for r in rows if len(r) >= 3 and float(r[0]) >= tce]
            last10 = [r for r in rows if now - float(r[0]) <= 10.0]
            if len(last10) < 15 or float(last10[0][0]) > now - 9.5 or len({r[1] for r in last10}) != 1:
                ok = False; break
        if ok:
            break
        time.sleep(1)
    with open(os.path.join(OUTDIR, 'drained'), 'w') as fh:
        fh.write(json.dumps({'flat_wait_s': round(time.time() - t0, 1), 'flat_ok': ok}) + '\n')
    return time.time()

def write_one(i):
    p = os.path.join(DIR, f'f{i:06d}')
    with open(p, 'wb') as fh:
        left = SIZE
        while left:
            n = min(CH, left)
            fh.write(os.urandom(n)); left -= n

def free_one(p):
    if CELL == 'unlink':
        os.unlink(p)
    elif CELL == 'truncate':
        os.truncate(p, 0)
    elif CELL == 'overwrite':
        with open(p, 'r+b') as fh:
            left = SIZE
            while left:
                n = min(CH, left)
                fh.write(os.urandom(n)); left -= n
    else:
        raise SystemExit('bad cell')

DIR = os.path.join(MNT, f'k355-{RUN}')

def main():
    os.makedirs(DIR, exist_ok=True)
    t0 = time.time()
    with ThreadPoolExecutor(WRITERS) as ex:
        list(ex.map(write_one, range(NFILES)))
    t_fill = time.time() - t0
    if os.environ.get('SETTLE') == '1':
        settle()
        if os.environ.get('DIRPAUSE'):  # directory-count runs: hold the calls so the stores can be counted first
            time.sleep(float(os.environ['DIRPAUSE']))
    else:
        time.sleep(3)  # quiet time so the pre-free baseline is flat
    th = threading.Thread(target=sampler, daemon=True); th.start()
    time.sleep(2)
    n_unlink = int(os.environ.get('UNLINK_N') or NFILES)
    paths = [os.path.join(DIR, f'f{i:06d}') for i in range(n_unlink)]
    call_log = []
    first = {}
    def timed_free(p):
        s = time.time()
        free_one(p)
        e = time.time()
        call_log.append((s, e))
        first.setdefault('start', s); first.setdefault('end', e)
        return e
    t_before = time.time()
    with ThreadPoolExecutor(WRITERS) as ex:
        ends = list(ex.map(timed_free, paths))
    t_calls_end = time.time()
    with open(os.path.join(OUTDIR, 'calls.csv'), 'w') as fh:
        for a, b in sorted(call_log): fh.write(f'{a:.6f},{b:.6f}\n')
    with open(os.path.join(OUTDIR, 'calls_end'), 'w') as fh:
        fh.write(json.dumps({'t_before_calls': t_before, 't_calls_end': t_calls_end}) + '\n')
    # drain: every member's journal empty and pending zero for 5 consecutive 0.5 s groups, cap 600 s
    consec = 0; t_drain = None; deadline = time.time() + 600
    while time.time() < deadline:
        time.sleep(0.5)
        last = rows[-len(MEMBERS):]
        if len(last) < len(MEMBERS) or any(r[2]['journal_records'] is None for r in last):
            consec = 0; continue
        if all(r[2]['journal_records'] == 0 and r[2]['reclaim_pending_bytes'] == 0 for r in last):
            consec += 1
            if consec >= 5:
                t_drain = last[0][0]; break
        else:
            consec = 0
    # drain end by the members' own df counts: flat for 10 s on every member (journal-empty comes first, files trail it)
    t_flat = flat_wait(t_calls_end)
    time.sleep(5)
    stop.set(); th.join(timeout=5)
    summary = {'run': RUN, 'cell': CELL, 'nfiles': NFILES, 'size_mib': int(SIZE_MIB),
               'bytes_total': NFILES * SIZE, 'writers': WRITERS, 'members': MEMBERS,
               'fill_s': round(t_fill, 1), 'settle': os.environ.get('SETTLE') == '1', 'deleters': os.environ.get('DELETERS', ''), 'commit': os.environ.get('COMMIT', ''), 'calls_s': round(t_calls_end - t_before, 3),
               'first_call_end_s': round(min(ends) - t_before, 3),
               't_before_calls': t_before, 't_calls_end': t_calls_end,
               't_journal_empty': t_drain,
               'drain_s_journal_after_calls': round(t_drain - t_calls_end, 2) if t_drain else None}
    with open(os.path.join(OUTDIR, 'gc.csv'), 'w') as fh:
        fh.write('t,member,' + ','.join(FIELDS) + '\n')
        for t, m, v in rows:
            fh.write(f'{t:.3f},{m},' + ','.join('' if v[f] is None else str(v[f]) for f in FIELDS) + '\n')
    with open(os.path.join(OUTDIR, 'summary.json'), 'w') as fh:
        fh.write(json.dumps(summary, indent=1) + '\n')
    print(json.dumps(summary))

if __name__ == '__main__':
    main()
    open(os.path.join(OUTDIR, 'done'), 'w').write('ok\n')
