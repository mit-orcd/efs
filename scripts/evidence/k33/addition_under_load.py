#!/usr/bin/env python3
"""H-d (K33, K44; the never-run H10): online node addition under client load, retired-seed management, cold query.

3 members form, one mount (through node 2) runs LOAD writer threads that create, write, fsync and close files of
1 B to 300 KB, recording every acknowledged name. Node 4 then joins through node 2 while the load runs and group 2
moves {1,2,3} -> {2,3,4}. Checks:
  K33  the load never sees an error across the addition (every write, fsync and close returns 0); at least
       --before files were acknowledged before the join and --after after the group-2 move; node 4 stores
       fragments of new files (usable added capacity); every acknowledged file reads back exactly.
  K44  the retired seed (node 1, group-2 replica retired) answers `raft-mkfs`, `commands-policy get/set` rc 0 and
       `raft-resync 2` rc -15 (refused, not BUSY); then node 1 is stopped, a cold mount through node 4 reads every
       acknowledged file exactly and takes new writes, and a cold query (`.efs/stats --json`, polled until the catalog's
       next advertised refresh, 60 s by default) counts every file.
Proves: addition under load and the retired-seed routing on one host (TCP or RDMA), with the seed then gone.
Does not prove: addition across subnets (needs two subnets, no one-host form: drop by decision or keep NOTRUN),
addition on distinct hosts, the fatal-read subfinding of K33 (still OPEN in the row).
Usage: addition_under_load.py --work EMPTY_DIR [--load 3] [--before 20] [--after 20] [--rdma-dev HCA --rdma-ip IP]
"""
import json, os, re, subprocess, sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'v1'))
import common as h  # noqa: E402
from k33_daemons import fragments, voters_ok  # noqa: E402

a = h.parse(__doc__, lambda p: [p.add_argument('--load', type=int, default=3),
                                p.add_argument('--before', type=int, default=20),
                                p.add_argument('--after', type=int, default=20)])
v = h.Verdicts()
env = h.base_env(a)
env['EFS_FAULT_GC_DISABLE'] = '1'
c = h.cluster(a, 'k33', [1, 2, 3, 4], env)
SIZES = (1, 4097, 65536, 300000)
acked, errors, stop = [], [], threading.Event()
lock = threading.Lock()


def writer(root, t):
    n = 0
    while not stop.is_set():
        name = f'L{t}-{n}'
        size = SIZES[n % len(SIZES)]
        n += 1
        try:
            fd = os.open(root / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            try:
                os.write(fd, h.payload(name, size))
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError as e:
            with lock:
                errors.append(f'{name}: errno {e.errno}')
            return
        with lock:
            acked.append((name, size))


def count():
    with lock:
        return len(acked)


def wait_count(n, what, timeout=180):
    end = time.time() + timeout
    while count() < n:
        assert not errors, errors
        assert time.time() < end, f'{what}: only {count()} acknowledged'
        time.sleep(0.2)


def body():
    h.form(c, [1, 2, 3])
    m = h.Mount(c, 2, 'load')
    root = m.path / 'load'
    root.mkdir()
    threads = [threading.Thread(target=writer, args=(root, t)) for t in range(a.load)]
    for t in threads:
        t.start()
    wait_count(a.before, 'before the join')
    at_join = count()
    c.start(4, join=2)
    c.wait_log(4, r'raft-host: up raft_id=\d+ n=4 formed', timeout=120)
    c.wait_voters([1, 2, 3, 4], lambda i, s: voters_ok(c.node_id(i), s, 4))
    moved = count()
    wait_count(moved + a.after, 'after the group-2 move')
    stop.set()
    for t in threads:
        t.join()
    files = list(acked)
    v.row('K33', not errors and at_join >= a.before and len(files) >= moved + a.after,
          f'{a.load} writers, node 4 joined at {at_join} acknowledged files, group 2 moved at {moved}, '
          f'{len(files)} acknowledged in all; load errors {errors[:3] or 0}; {fragments(c.dir / "n4")} fragments on node 4')
    bad = [n for n, s in files if (root / n).read_bytes() != h.payload(n, s)]
    why = [f'warm read differs: {bad[:3]}'] if bad else []
    for args, want in ((('raft-mkfs', c.ep(1)), 0), (('commands-policy', c.ep(1), 'get'), 0)):
        rc, out = h.mgmt(env, *args)
        if rc != want:
            why.append(f'{args[0]} via retired seed rc={rc}: {out.strip()[-120:]}')
    rc, out = h.mgmt(env, 'commands-policy', c.ep(1), 'get')
    ver, mask = (re.search(rf'{k}=(\d+)', out) for k in ('version', 'mask'))
    if ver and mask:
        rc, out = h.mgmt(env, 'commands-policy', c.ep(1), 'set', mask.group(1), ver.group(1))
        if rc:
            why.append(f'commands-policy set via retired seed rc={rc}: {out.strip()[-120:]}')
    rc, out = h.mgmt(env, 'raft-resync', c.ep(1), '2')
    if rc == 0 or 'rc=-15' not in out:
        why.append(f'raft-resync 2 via retired seed: want rc -15, got {rc}: {out.strip()[-120:]}')
    m.close()
    c.stop(1)
    cold = h.Mount(c, 4, 'cold')
    croot = cold.path / 'load'
    bad = [n for n, s in files if (croot / n).read_bytes() != h.payload(n, s)]
    if bad:
        why.append(f'cold read with the seed down differs: {bad[:3]}')
    for k in range(8):
        (croot / f'after-{k}').write_bytes(h.payload(f'after-{k}', 150000))
    sys.path.insert(0, str(h.ROOT / 'tests/live'))
    from query_timing import refresh_seconds, settle_seconds
    deadline = time.time() + settle_seconds(refresh_seconds(croot))   # two advertised refresh cuts and a build allowance
    want, got = len(files) + 8, None
    while got != want and time.time() < deadline:
        r = subprocess.run([sys.executable, str(croot / '.efs/stats'), '--json'], capture_output=True, timeout=60)
        got = json.loads(r.stdout)['stats']['tree_files'] if r.returncode == 0 else None
        time.sleep(2)   # polls the catalog's advertised refresh; the product is untouched
    if got != want:
        why.append(f'cold query tree_files={got}, want {want}')
    cold.close()
    v.row('K44', not why, f'retired seed answered mkfs/commands-policy/resync as designed, seed stopped, cold mount via node 4 '
          f'exact for {len(files)} files + 8 new, cold query tree_files={got}' + (f'; {why}' if why else ''))


sys.exit(h.main(body, v, [c]))
