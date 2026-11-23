#!/usr/bin/env python3
"""K151 reproduction: five loopback members, production packer settings, the D4 small-file load
(scripts/d4_progress.py), and the packer's own log lines kept for the lag analysis.

    TMPDIR=<work>/tmp python3 scripts/evidence/k151/run_lag.py OUT [LOAD_S] [THREADS] [QUOTA] [MEMBERS]

Needs a built tree (make all efsd tests/faults/efsd), /dev/fuse and efs-fuse. Writes OUT/d4-result.json,
OUT/d4-samples.json, OUT/n<i>.log (daemon logs, with `packer:` lines), OUT/uptime.txt, OUT/cpu.tsv (every 5 s per member: epoch s, member, process and efs-packer thread CPU ticks;
100 ticks = 1 CPU second). Analyse with
scripts/evidence/k151/analyse.py OUT.
"""
import os, shutil, sys, tempfile, threading, time
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
sys.path.insert(0, str(root / 'scripts'))
from k33_daemons import Cluster, MGMT, Mount  # noqa: E402
import d4_progress  # noqa: E402

out = Path(sys.argv[1]).resolve()
load_s = sys.argv[2] if len(sys.argv) > 2 else '180'
threads = sys.argv[3] if len(sys.argv) > 3 else '16'
quota = sys.argv[4] if len(sys.argv) > 4 else '4G'
out.mkdir(parents=True, exist_ok=True)
work = Path(tempfile.mkdtemp(prefix='efs-k151-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_') and not k.startswith('EFS_TEST_')}
env['EFS_QUERY_REFRESH_MS'] = '2000'
members = int(sys.argv[5]) if len(sys.argv) > 5 else 5
ids = list(range(1, members + 1))
c = Cluster(work, 'k151', ids, env)
mounts = []
rc = 1
cpu_rows, cpu_stop = [], threading.Event()


def ticks(path):
    f = open(path).read()
    x = f[f.rindex(')') + 2:].split()
    return int(x[11]) + int(x[12])


def sample_cpu(t0):
    while not cpu_stop.wait(5):
        for i, p in list(c.procs.items()):
            try:
                pk = sum(ticks(f'/proc/{p.pid}/task/{t}/stat') for t in os.listdir(f'/proc/{p.pid}/task')
                         if open(f'/proc/{p.pid}/task/{t}/comm').read().strip() == 'efs-packer')
                cpu_rows.append(f'{time.time():.0f}\t{i}\t{ticks(f"/proc/{p.pid}/stat")}\t{pk}')
            except (OSError, ValueError):
                pass
try:
    c.start(1, quota=quota)
    for i in ids[1:]:
        c.start(i, join=1, quota=quota)
    for i in ids:
        c.wait_log(i, rf'raft-host: formed: {members} members', timeout=90)
    c.wait_members(ids, members)
    (out / 'uptime.txt').write_text(open('/proc/loadavg').read())
    threading.Thread(target=sample_cpu, args=(time.time(),), daemon=True).start()
    load, fg = Mount(c, 1, 'mnt-l'), Mount(c, 2, 'mnt-f')
    mounts += [load, fg]
    rc = d4_progress.main(['--mount', str(load.path), '--fg-mount', str(fg.path), '--seed', c.ep(1),
        '--mgmt', str(MGMT), '--out', str(out), '--load-s', load_s, '--threads', threads,
        '--drain-s', '600', '--stall-s', '60', '--pack-backlog', '5000000', '--index-age-s', '300'])
    with open(out / 'uptime.txt', 'a') as f:
        f.write(open('/proc/loadavg').read())
finally:
    cpu_stop.set()
    (out / 'cpu.tsv').write_text('\n'.join(cpu_rows) + '\n')
    for m in mounts:
        m.close()
    c.stop_all()
    for i in ids:
        try: shutil.copy(work / 'k151' / f'n{i}.log', out / f'n{i}.log')
        except OSError:
            for p in work.rglob(f'n{i}.log'): shutil.copy(p, out / f'n{i}.log'); break
    shutil.rmtree(work, ignore_errors=True)
print('d4 rc', rc)
sys.exit(rc)
