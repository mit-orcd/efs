#!/usr/bin/env python3
"""Where a 20 s `efs-mgmt raft-mkfs` goes: form 3 members, send raft-mkfs to the
seed at an offset after the third member starts, and report every call.

Run from a built tree, in a private network namespace (no host ports):
  unshare -rn sh -c 'ip link set lo up && python3 .../mkfs_probe.py TRIALS [storm]'
storm: one request to each member every 20 ms while the cluster forms, without
waiting for replies; reports each request that took over 5 s.
"""
import os, re, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import Cluster, MGMT  # noqa: E402

env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
trials = int(sys.argv[1]) if len(sys.argv) > 1 else 20
for t in range(trials):
    work = Path(tempfile.mkdtemp(prefix='mkfs-probe-', dir=os.environ.get('TMPDIR')))
    c = Cluster(work, 'p', [1, 2, 3], env)
    offset = (t % 10) * 0.05
    try:
        c.start(1)
        c.wait_log(1, r'node 1 listening on ')
        c.start(2, join=1)
        c.start(3, join=1)
        t0 = time.monotonic()
        time.sleep(offset)  # measurement: where in the formation the request lands
        if sys.argv[2:] == ['storm']:
            live = []
            while time.monotonic() - t0 < 4:
                for i in (1, 2, 3):
                    live.append((i, time.monotonic() - t0, subprocess.Popen(
                        [str(MGMT), 'raft-mkfs', c.ep(i)], env=c.env, text=True,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)))
                time.sleep(.02)  # measurement: request spacing
            done, pending = [], list(live)
            while pending:
                for x in list(pending):
                    if x[2].poll() is not None:
                        out = x[2].communicate()[0]
                        done.append((x[0], x[1], time.monotonic() - t0 - x[1], re.findall(r'raft-mkfs rc=(-?\d+)', out)))
                        pending.remove(x)
                time.sleep(.01)  # measurement: reply polling
            formed = re.findall(r'raft-host: formed: 3 members', c.last_run(1))
            slow = [d for d in done if d[2] > 5]
            print('trial %d storm requests %d formed-logged %s over5s %d %s' % (t, len(done), bool(formed), len(slow),
                  ['node %d sent +%.2f took %.1f rc %s' % (a, b, c_, r) for a, b, c_, r in slow[:4]]), flush=True)
            continue
        calls = []
        while time.monotonic() - t0 < 60:
            s = time.monotonic()
            p = subprocess.run([str(MGMT), 'raft-mkfs', c.ep(1)], env=c.env, capture_output=True, text=True, timeout=60)
            m = re.search(r'raft-mkfs rc=(-?\d+)', p.stdout + p.stderr)
            calls.append('+%.2f rc=%s %.2fs' % (s - t0, m.group(1) if m else '?', time.monotonic() - s))
            if p.returncode == 0:
                break
            time.sleep(0.1)
        log = c.last_run(1)
        waits = re.findall(r'raft-mkfs refused[^\n]*', log)
        print('trial %d offset %.2f formed-logged %s total %.2fs calls %s%s' % (
            t, offset, bool(re.search(r'raft-host: formed: 3 members', log)), time.monotonic() - t0,
            '; '.join(calls[:3] + (['...%d more' % (len(calls) - 6)] if len(calls) > 6 else []) + calls[3:][-3:]),
            ' | seed log: ' + waits[0][:160] if waits else ''), flush=True)
    finally:
        c.stop_all()
        subprocess.run(['rm', '-rf', str(work)])
