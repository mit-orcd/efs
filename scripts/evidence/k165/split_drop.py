#!/usr/bin/env python3
"""K165 live run: the batched DROP of a 64-lane victim with group 2's leader on another node.

Fault build (`make tests/faults/efsd tests/faults/symlink-replay-client`), FUSE, TMPDIR on the test host. 3 loopback members (tcp):
group 0's leader is node 3 (the rename handler on the mount's node), group 2's is node 2, so every group-2 entry is a blocking round
to a remote leader. A baseline rename over a 64-lane victim is timed first and its raft entries per group counted (leader commit
index deltas). Then EFS_FAULT_RENAME_PIN_WAIT_FAIL_FILE is armed: the first rename's pin wait fails once, the handler drops its
parts and answers NOT_PRIMARY, and the client retries the rename as a new transaction. Prints `K165D {json}`: both wall times,
entries per group of both renames, the fault count, the source/target state afterwards, and (if the tree carries the scratch
`R1DROP` log line, not committed) the DROP entries proposed. Exit 1 when the retry did not complete the rename or the fault did
not fire; 2 on a setup failure.
usage: split_drop.py [--lanes 64]"""
import argparse, json, os, subprocess, sys, tempfile, time
from pathlib import Path
here = Path(__file__).resolve()
sys.path.insert(0, str(here.parents[3] / 'tests'))
sys.path.insert(0, str(here.parents[1] / 'k121'))
import k33_daemons as k  # noqa: E402
import test_k121_late_entry as le  # noqa: E402
from utimens_cost import make_file, commits  # noqa: E402

FAILHOOK = 'EFS_FAULT_RENAME_PIN_WAIT_FAIL_FILE'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--lanes', type=int, default=64)
    a = ap.parse_args()
    k.FUSE = k.root / 'tests/faults/symlink-replay-client'
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE and tests/faults/symlink-replay-client'); return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k165d-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    out, rc = {'lanes': a.lanes}, 2
    cm = lambda: {**commits(c, 3), **commits(c, 2)}   # group 0 leads on node 3, group 2 on node 2
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1, extra_env={FAILHOOK: str(work / 'failpin')})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0,), timeout=15)
        k.place_leaders(c, 2, groups=(2,), timeout=15)
        m = k.Mount(c, 1, 'renamer', env=dict(c.env))
        d = m.path / 'd'; d.mkdir()
        pairs = []
        for i in range(2):
            s = d / f's{i}'; s.write_bytes(b'S' * 10)
            t = d / f't{i}'; os.replace(make_file(d, a.lanes, f't{i}_'), t)
            pairs.append((s, t))
        def timed(s, t):
            x0 = cm(); x1 = cm(); drift = {g: x1.get(g, 0) - x0.get(g, 0) for g in x0}
            b0 = cm(); t0 = time.perf_counter()
            try: os.rename(s, t); r = 0
            except OSError as e: r = e.errno
            ms = (time.perf_counter() - t0) * 1000
            b1 = cm()
            return r, round(ms, 1), {g: b1.get(g, 0) - b0.get(g, 0) - drift.get(g, 0) for g in b0}
        out['base_rc'], out['base_ms'], out['base_entries'] = timed(*pairs[0])
        f0 = le.count(c, 'fault pin wait failed once')
        (work / 'failpin').write_text('x')
        out['fault_rc'], out['fault_ms'], out['fault_entries'] = timed(*pairs[1])
        out['fault_fired'] = le.count(c, 'fault pin wait failed once') - f0
        out['r1drop'] = [l.split('R1DROP', 1)[1].strip() for l in le.logs(c).splitlines() if 'R1DROP' in l]
        s, t = pairs[1]
        out['source_gone'] = not s.exists()
        out['target_size'] = t.stat().st_size if t.exists() else None
        t0 = time.perf_counter(); os.truncate(t, 5); out['truncate_ms'] = round((time.perf_counter() - t0) * 1000, 1)
        out['load'] = os.getloadavg()[0]
        print('K165D ' + json.dumps(out), flush=True)
        rc = 0 if out['base_rc'] == 0 and out['fault_rc'] == 0 and out['fault_fired'] == 1 and out['source_gone'] else 1
        print('K165D ' + ('PASS' if rc == 0 else 'FAIL'), flush=True)
        m.close()
    except AssertionError as e:
        print('K165D SETUP: %s; out=%s' % (e, out))
    finally:
        c.stop_all()
        if os.environ.get('K165_KEEP'): print('K165D kept', work)
        else: subprocess.run([os.path.expanduser('~/bin/edelete'), '--force', '--delete', str(work)])
    return rc


if __name__ == '__main__':
    sys.exit(main())
