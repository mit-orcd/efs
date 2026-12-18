#!/usr/bin/env python3
"""K133 store growth: usage: [K133_OWN=1] [K133_TAIL=s] [K133_KEEP=1] k133.py SECONDS [chunks] (devel tree, run from the tree root's scripts/evidence/task-gb/).
4 writers on 2 mounts rewrite `chunks` whole chunks at offset 0 + fsync for SECONDS (3 members, 1 GiB quota each).
Every 30 s: du -sm per member, per-member store breakdown (bytes and file counts by top-level directory), the
efs-mgmt status/gc-status counters of each member. At the end of the writers: the same accounting once more, then both
mounts unmount and the same sample every 30 s for 5 minutes. All numbers are printed as `key=value` lines.

Strict exit (Codex 501). Call: pwrite(fd, CS*chunks bytes, 0) + fsync() on a file shared by four writers on two mounts,
close(). Condition: every writer overwrites the same range, so most uploads lose the race and leave abandoned fragment bodies.
Required result (POSIX and Linux on xfs): pwrite() returns the full count, fsync() and close() return 0 -- a short write,
any errno or a writer with zero completed rewrites fails the run (exit 1). Growth budget (explicit, per member, measured
at every sample while the writers run and mounted): at most K133_PEAK_FILES fragment files under data/ (default 2000: devel measured 205 for 8 chunks in 60 s, the unfixed
build thousands and rising); after the unmount tail data/ must be back to at most K133_IDLE_FILES (default chunks+4). Exit 0 only when no
check failed; the budgets are bounds on counts of files, never on duration."""
import os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402
CS = 128 * 1024
secs = float(sys.argv[1]); nch = int(sys.argv[2]) if len(sys.argv) > 2 else 8
tail = int(os.environ.get('K133_TAIL', '300'))
PEAK_FILES = int(os.environ.get('K133_PEAK_FILES', 2000))
IDLE_FILES = int(os.environ.get('K133_IDLE_FILES', nch + 4))
peak = [0, 0, 0]
last_files = [0, 0, 0]
fails = []
work = Path(tempfile.mkdtemp(prefix='k133-', dir=os.environ['TMPDIR']))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
if os.environ.get('K133_GC_OFF'):  # control: the collector off (fault-build hook)
    env['EFS_FAULT_GC_DISABLE'] = '1'
c = k.Cluster(work, 'c', (1, 2, 3), env)
KEYS = ('data_usage_bytes', 'removed_fragments', 'reclaim_accepted', 'reclaim_deleted', 'reclaim_pending_bytes',
        'journal_records', 'pending_estimate', 'reap_seen', 'orphan_seen', 'put_orphan', 'orphan')


def du():
    out = subprocess.run(['du', '-sm'] + [str(c.dir / f'n{n}') for n in (1, 2, 3)], capture_output=True, text=True).stdout
    return [int(l.split()[0]) for l in out.splitlines()]


def layout(n):
    """bytes and files per top-level entry of member n's store, and the biggest second-level entries."""
    d = c.dir / f'n{n}'
    out = {}
    for top in sorted(os.listdir(d)):
        p = d / top
        b = f = 0
        for root, _dirs, files in os.walk(p):
            for fn in files:
                try:
                    b += os.lstat(os.path.join(root, fn)).st_size; f += 1
                except OSError:
                    pass
        out[top] = (b, f)
    return out


def counters(_n):
    out = []
    for n in (1, 2, 3):
        rc, txt = k.mgmt(c.env, 'gc-status', c.ep(n))
        for line in txt.splitlines():
            if line.startswith(('node=', 'data_usage_bytes', 'reclaim_state')) or ' sampled=1 ' in line:
                out.append(f'n{n} gc-status: ' + line.strip()[:260])
    rc, txt = k.mgmt(c.env, 'status', c.ep(1))
    out += [l.strip() for l in txt.splitlines() if 'Abandoned' in l]
    return out


def cpu():
    out = subprocess.run(['ps', '-eo', 'pid,cputime,args'], capture_output=True, text=True).stdout
    return [' '.join(l.split()[:2]) + ' ' + ('efsd-' + l.split(str(work))[1][:6].split('/')[1] if 'efsd' in l and str(work) in l and '/' in l.split(str(work))[1][:8] else 'fuse' if 'efs-fuse' in l and str(work) in l else '')
            for l in out.splitlines() if str(work) in l and ('efsd' in l or 'efs-fuse' in l)]


def sample(tag):
    print('  cpu ' + ' | '.join(cpu()), flush=True)
    print(f'## {tag} du_mb={du()}', flush=True)
    for n in (1, 2, 3):
        lay = layout(n)
        if 'data' not in lay:
            fails.append(f'member {n} has no data/ directory to count')
        peak[n - 1] = max(peak[n - 1], lay.get('data', (0, 0))[1])
        last_files[n - 1] = lay.get('data', (0, 0))[1]
        print(f'  n{n} layout ' + ' '.join(f'{t}={b}B/{f}f' for t, (b, f) in lay.items()), flush=True)
    for line in counters(1):
        print('  ' + line, flush=True)


try:
    for n in (1, 2, 3):
        c.start(n, join=None if n == 1 else 1)
    c.wait_voters((1, 2, 3), lambda n, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=15)
    mounts = [k.Mount(c, 1, 'ma'), k.Mount(c, 2, 'mb')]
    own = bool(os.environ.get('K133_OWN'))  # control: every writer rewrites its own file (no contention)
    fds = [os.open(mounts[w % 2].path / (f'f{w}' if own else 'f'), os.O_WRONLY | os.O_CREAT, 0o644) for w in range(4)]
    t0 = time.monotonic(); stop = t0 + secs
    res = [dict(ok=0, err={}) for _ in range(4)]

    def loop(w):
        while time.monotonic() < stop:
            try:
                if os.pwrite(fds[w], bytes([w + 1]) * (CS * nch), 0) != CS * nch:
                    res[w]['err']['short'] = res[w]['err'].get('short', 0) + 1
                    continue
                os.fsync(fds[w])
                res[w]['ok'] += 1
            except OSError as e:
                res[w]['err'][e.errno] = res[w]['err'].get(e.errno, 0) + 1
                time.sleep(0.05)
    th = [threading.Thread(target=loop, args=(w,)) for w in range(4)]
    [t.start() for t in th]
    print(f'tree {Path(__file__).resolve().parents[3].name} chunks {nch} secs {secs}', flush=True)
    nxt = 0; last = 0
    while time.monotonic() < stop:
        if time.monotonic() - t0 >= nxt:
            acked = sum(r['ok'] for r in res)
            print(f'## t={time.monotonic() - t0:.0f}s acked={acked} ops/s_interval={(acked - last) / 30:.1f} err={[r["err"] for r in res]}', flush=True)
            last = acked
            sample(f't={time.monotonic() - t0:.0f}s')
            nxt += 30
        time.sleep(1)
    [t.join() for t in th]
    print(f'## writers done acked={[r["ok"] for r in res]} errors={[r["err"] for r in res]}', flush=True)
    for fd in fds:
        try: os.close(fd)
        except OSError as e: print('close errno', e.errno); fails.append(f'close() errno {e.errno}')
    fails += [f'writer {w}: {r["err"]}' for w, r in enumerate(res) if r['err']]
    fails += [f'writer {w} completed no rewrite' for w, r in enumerate(res) if not r['ok']]
    sample('writers-done-mounted')   # the last mounted sample comes BEFORE the peak verdict (Codex 558)
    if max(peak) > PEAK_FILES:
        fails.append(f'growth: peak fragment files per member {peak} > {PEAK_FILES} while the mounts stayed open')
    for m in mounts:
        m.close()
    t1 = time.monotonic()
    for i in range(tail // 30):
        time.sleep(30)
        sample(f'unmounted +{time.monotonic() - t1:.0f}s')
    sample('unmounted-final')   # a tail under 30 s has no periodic sample: the idle verdict always reads a fresh one
    if max(last_files) > IDLE_FILES:
        fails.append(f'idle: fragment files per member {last_files} > {IDLE_FILES} after the {tail} s unmounted tail')
finally:
    c.stop_all()
    crashed = sys.exc_info()[0] is not None
    print('K133 growth', 'FAIL (run aborted)' if crashed else 'FAIL ' + '; '.join(fails) if fails else f'PASS peak={peak} idle={last_files}', flush=True)
    if os.environ.get('K133_KEEP'):
        print('kept', work)
    else:
        subprocess.run(['rm', '-rf', str(work)])
sys.exit(1 if fails else 0)
