#!/usr/bin/env python3
"""H10 (K33) on distinct hosts, TCP or RDMA: three members, one mount host, then a fourth member joins under load.

Runs on the driver machine; every host is reached as `--ssh HOST 'bash -s'`. The source tree (built, seen at the
same path by all hosts) is --src, daemons come from --bin. Members 1-3 form, the client mounts through member 2 and
runs `stage2_helpers.py load` (writers that fsync and read back every file, SHA-256 manifest); member 4 then joins
through member 2 and group 2 moves {1,2,3} -> {2,3,4}. PASS needs: no errno and no call over the load's deadline,
files acknowledged both before the join and after the move, fragments on member 4, and, after the retired seed
answers mkfs/commands-policy/resync and is stopped, a new mount through member 4 reading every file with equal
size, mode, mtime and SHA-256.
Usage: h10_distinct_hosts.py --ssh PROG --src DIR --bin DIR --run NAME --out NEW_DIR
           --member HOST=IP (x3) --joiner HOST=IP --client HOST [--store-root /data1/01] [--port 21501]
           [--transport tcp|rdma] [--rdma-dev HCA]
With rdma the IPs must be the HCA's own, and every member and mount must log `transport rdma: rdma on HCA`.
"""
import argparse, json, shlex, subprocess, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from qualify import mask, parse_raft  # noqa: E402

p = argparse.ArgumentParser(description=__doc__)
for name in ('--ssh', '--src', '--bin', '--run', '--joiner', '--client'):
    p.add_argument(name, required=True)
p.add_argument('--out', type=Path, required=True)
p.add_argument('--member', action='append', required=True)
p.add_argument('--store-root', default='/data1/01')
p.add_argument('--port', type=int, default=21501)
p.add_argument('--transport', choices=('tcp', 'rdma'), default='tcp')
p.add_argument('--rdma-dev')
a = p.parse_args()
assert len(a.member) == 3 and 21000 <= a.port <= 21999
assert (a.transport == 'rdma') == bool(a.rdma_dev), '--rdma-dev goes with --transport rdma'
nodes = [m.split('=') for m in a.member + [a.joiner]]
hosts = [h for h, _ in nodes]
eps = [f'{ip}:{a.port}' for _, ip in nodes]
store = f'{a.store_root}/{a.run}'
logs = f'/tmp/efs/logs/{Path(a.bin).name}/{a.run}'
mnt = f'/tmp/efs/mounts/{a.run}'
src = a.src
a.out.mkdir(parents=True, exist_ok=False)
result = dict(run=a.run, members=dict(zip(hosts, eps)), client=a.client)


def sh(host, cmd, timeout=120, check=True, stdin_json=None):
    """cmd on host; its stdout. stdin_json is written to a file there and fed to cmd."""
    script = f'export EFS_TRANSPORT={a.transport}\n'
    if a.rdma_dev:
        script += f'export EFS_RDMA_DEV={shlex.quote(a.rdma_dev)}\n'
    if stdin_json is not None:
        script += f'cat >{logs}/stdin.json <<\'EFS_EOF\'\n{stdin_json}\nEFS_EOF\n'
        cmd += f' <{logs}/stdin.json'
    r = subprocess.run([a.ssh, host, 'bash -s'], input=script + cmd + '\n', capture_output=True, text=True,
                       timeout=timeout)
    if check and r.returncode:
        raise RuntimeError(f'{host} rc={r.returncode}: {cmd[:200]}\n{r.stdout[-1500:]}\n{r.stderr[-800:]}')
    return (r.returncode, r.stdout) if not check else r.stdout


def mgmt(*args, check=False):
    return sh(hosts[1], ' '.join([f'{a.bin}/efs-mgmt', *args]) + ' 2>&1', 60, check=check)


def until(what, fn, timeout=120):
    end = time.monotonic() + timeout
    while True:
        got = fn()
        if got:
            return got
        assert time.monotonic() < end, f'timeout: {what}'
        time.sleep(1)


def start(i, join=None):
    argv = f'--join {join} --listen {eps[i]}' if join else eps[i]
    sh(hosts[i], f'mkdir -p {logs} && mkdir {store} && cd {logs} && {{ setsid nohup {a.bin}/efsd {argv} {store} '
                 f'--quota 20G --discovery-port 0 >{logs}/efsd.log 2>&1 </dev/null & echo $! >{logs}/efsd.pid; }}')
    until(f'member {i + 1} listens', lambda: sh(hosts[i], f'ss -ltnH | grep -c "{eps[i]} "', check=False)[0] == 0, 60)


def stop(i):
    return sh(hosts[i], f'pid=$(cat {logs}/efsd.pid) || exit 0\n'
                        f'[ "$(readlink /proc/$pid/exe)" = {a.bin}/efsd ] || exit 0\n'
                        f'kill $pid; for n in $(seq 600); do [ -d /proc/$pid ] || {{ echo exited; exit 0; }}; '
                        f'sleep 0.2; done; echo ignored-SIGTERM; kill -9 $pid; exit 1', 180, check=False)


def voters(i):
    rc, text = mgmt('raft-status', eps[i])
    return parse_raft(text)[1] if rc == 0 else {}


def moved():
    v = [voters(i) for i in (1, 2, 3)]
    return all(x.get(2, {}).get('voters') == mask({2, 3, 4}) and not x[2]['joint'] for x in v) \
        and all(x.get(0, {}).get('voters') == mask({1, 2, 3}) for x in v[:2])


def acked():
    return int(sh(a.client, f'find {mnt}/load -type f 2>/dev/null | wc -l').strip())


def mount(seed):
    sh(a.client, f'mkdir -p {mnt} && cd {logs} && EFS_FUSE_LOG={logs}/fuse.log {src}/scripts/client.sh {seed} {mnt} >{logs}/mount.log 2>&1', 120)


def unmount():
    return sh(a.client, f'{src}/scripts/client.sh stop {mnt} >>{logs}/mount.log 2>&1; rc=$?; '
                        f'mountpoint -q {mnt} && rc=1; exit $rc', 180, check=False)[0]


def transport_shown():
    if a.transport != 'rdma':
        return
    want = f'transport rdma: rdma on {a.rdma_dev}'
    for host, name in [(h, 'efsd') for h in hosts] + [(a.client, 'fuse')]:
        if sh(host, f'grep -c {shlex.quote(want)} {logs}/{name}.log', check=False)[0]:
            why.append(f'{host}: {name}.log does not show `{want}`')


why, started = [], []
try:
    sh(a.client, f'mkdir -p {logs}')
    for i in range(3):
        start(i, eps[0] if i else None)
        started.append(i)
    until('formation at 3', lambda: all(voters(i).get(2, {}).get('voters') == mask({1, 2, 3}) for i in range(3)))
    mount(eps[1])
    sh(a.client, f'cd {logs} && {{ setsid nohup python3 {src}/scripts/stage2_helpers.py load --dir {mnt}/load '
                 f'--stop {logs}/stop --seed {a.run} --threads 4 --max-s 240 >{logs}/load.json 2>{logs}/load.err '
                 f'</dev/null & }}')
    until('200 files before the join', lambda: acked() >= 200)
    result['files_at_join'] = acked()
    t = time.monotonic()
    start(3, eps[1])
    started.append(3)
    until('group 2 on {2,3,4}', moved)
    result['join_s'] = round(time.monotonic() - t, 1)
    result['files_at_move'] = n = acked()
    until('200 files after the move', lambda: acked() >= n + 200)
    sh(a.client, f'touch {logs}/stop')
    load = json.loads(until('load report', lambda: sh(a.client, f'cat {logs}/load.json').strip(), 90))
    result['load'] = {k: v for k, v in load.items() if k not in ('files', 'failed')}
    if load['nerrors'] or load['nover']:
        why.append(f'load: {load["nerrors"]} errno, {load["nover"]} over deadline')
    result['fragments_member4'] = int(sh(hosts[3], f'find {store} -type f | grep -Ev "/(mdraft|meta)/" | '
                                                   f'grep -Ec "/[0-9]+\\.[0-9]+\\.[0-9]+$" || true').strip())
    if not result['fragments_member4']:
        why.append('no fragments on member 4')
    seed_rc = {}
    for label, args, want in (('mkfs', ('raft-mkfs', eps[0]), 'ok'), ('policy-get', ('commands-policy', eps[0], 'get'), 'ok'),
                              ('resync', ('raft-resync', eps[0], '2'), 'refused')):
        rc, out = mgmt(*args)
        seed_rc[label] = [rc, out.strip()[-160:]]
        if (rc != 0) if want == 'ok' else (rc == 0 or 'rc=-15' not in out):
            why.append(f'retired seed {label}: rc={rc} {out.strip()[-160:]}')
    result['retired_seed'] = seed_rc
    rc, status = mgmt('status', eps[1])
    result['status'] = status.strip()
    if unmount():
        why.append('unmount after load failed')
    transport_shown()
    result['seed_stop'] = stop(0)[1].strip()
    mount(eps[3])
    rc, out = sh(a.client, f'python3 {src}/scripts/qualify.py _manifest verify', 240, check=False,
                 stdin_json=json.dumps(dict(dir=load['dir'], files=load['files'],
                                            errors=[dict(name=x) for x in load['failed']])))
    result['cold_verify'] = json.loads(out.strip().splitlines()[-1])
    if rc:
        why.append(f'cold verify failed: {out[-600:]}')
    transport_shown()  # the second mount appended to the same log
    if unmount():
        why.append('unmount after cold read failed')
except BaseException as exc:
    why.append(f'{type(exc).__name__}: {exc}')
finally:
    try:
        sh(a.client, f'touch {logs}/stop', check=False)
        if unmount_left := sh(a.client, f'mountpoint -q {mnt} && echo mounted', check=False)[1].strip():
            unmount()
        result['stops'] = {hosts[i]: stop(i)[1].strip() for i in started if i or 'seed_stop' not in result}
    except BaseException as exc:
        why.append(f'cleanup: {exc}')
    result['verdict'], result['why'] = 'FAIL' if why else 'PASS', why
    (a.out / 'result.json').write_text(json.dumps(result, indent=1) + '\n')
    print(json.dumps(result, indent=1))
sys.exit(1 if why else 0)
