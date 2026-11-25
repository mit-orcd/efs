#!/usr/bin/env python3
"""K163 live reproducer: SIGKILL the leader of group 0 or 2 right after a PUT ticket is
admitted and run `efs-mgmt raft-session fence` ONCE through a survivor, no retry wrapper
(the K54 test repeats the command on phase=begin/cleanup). Prints one line per round:
  round N victim=<node> group=<g> rc=<exit> status=<raft-session status> phase=<..> primary=<..>
Usage: live_fence.py TREE ROUNDS   (four formed efsd on private ports, one cluster for all rounds;
run several copies in parallel for load). Raw output belongs outside Git.
Pass (K163 Invariant: with one member down a session fence completes): exit 0 and `VERDICT K163 PASS` when every round's fence
exits 0; exit 1 and `VERDICT K163 FAIL` when any fence exits non-zero; an exception also exits non-zero."""
import os, re, signal, subprocess, sys, tempfile, time
from pathlib import Path
root = Path(sys.argv[1]).resolve()
rounds = int(sys.argv[2])
sys.path.insert(0, str(root / 'tests/live'))
import ticket_put  # noqa: E402


def leaders(cluster, via):
    out = subprocess.run([str(root / 'efs-mgmt'), 'status', f'127.0.0.1:{cluster.base + via}'], env=cluster.env,
                         capture_output=True, text=True, timeout=30).stdout
    led = {}
    for nid, rest in re.findall(r'^\s+node (\d+): leads (.*)$', out, re.M):
        for g in re.findall(r'group (\d+) \(term \d+\)', rest):
            led[int(g)] = int(nid)
    return led


def settled(cluster, via, tries=100):
    for _ in range(tries):
        try:
            led = leaders(cluster, via)
        except subprocess.TimeoutExpired:
            led = {}
        if 0 in led and 2 in led:
            return led
        time.sleep(.2)
    raise AssertionError('leaders never settled')


failed = []
with tempfile.TemporaryDirectory(prefix='efs-k163-', dir=os.environ.get('TMPDIR')) as d:
    work = Path(d)
    cluster = ticket_put.Cluster(root, work, members=4, extra=['--quota', '1G'], env=os.environ)
    kw = dict(members=4, env=cluster.env)
    try:
        cluster.form()
        helper = ticket_put.build_helper(root, work / 'client-put-ticket')
        for n in range(1, rounds + 1):
            led = settled(cluster, min(cluster.procs))
            group = (0, 2)[n % 2]
            victim = led[group] - 1
            ino = ticket_put.create(helper, cluster.base, f'f{n}', **kw)
            rc, t = ticket_put.admit(helper, cluster.base, ino, work / f'f{n}.bin', **kw)
            assert rc == 0, rc
            p = cluster.procs.pop(victim)
            p.send_signal(signal.SIGKILL)
            p.wait(timeout=60)
            via = min(cluster.procs)
            t0 = time.time()
            r = subprocess.run([str(root / 'efs-mgmt'), 'raft-session', f'127.0.0.1:{cluster.base + via}', 'fence',
                                t.wire[:16].hex()], env=cluster.env, capture_output=True, text=True, timeout=120)
            text = r.stdout + r.stderr
            ph = re.search(r'phase=(\S+)', text)
            st = re.search(r'status=(\d+)', text)
            pr = re.search(r'primary=(\d+)', text)
            ir = re.search(r'incomplete: phase=\S+ epoch=\d+ rc=(-?\d+)', text)
            rs = re.search(r'reason=(\S+)', text)
            print(f'round {n} victim={victim + 1} group={group} rc={r.returncode} status={st and st.group(1)} '
                  f'phase={ph and ph.group(1)} primary={pr and pr.group(1)} '
                  f'inner_rc={ir and ir.group(1)} reason={rs and rs.group(1)} secs={time.time() - t0:.1f}', flush=True)
            if r.returncode:
                failed.append(n)
            if r.returncode:  # who leads each group right after a failed fence (survivors only)
                try:
                    print('  leaders after failure:', leaders(cluster, via), flush=True)
                except Exception as e:  # noqa: BLE001
                    print('  leaders after failure: unavailable', type(e).__name__, flush=True)
            cluster.start(victim)
            settled(cluster, via)
    finally:
        cluster.close()
print(f'VERDICT K163 {"FAIL" if failed else "PASS"} rounds={rounds} failed={len(failed)}', flush=True)
sys.exit(1 if failed else 0)
