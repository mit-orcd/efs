#!/usr/bin/env python3
"""Run original selected cases on fresh private TCP clusters."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
import sys
import time

ROOT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as k

k.EFSD = ROOT / 'efsd'
k.FUSE = ROOT / 'efs-fuse'
ENV = {key: val for key, val in os.environ.items() if not key.startswith(('EFS_', 'POSIX_'))}
ENV['EFS_TRANSPORT'] = 'tcp'
OUT.mkdir(exist_ok=False)
BASIC = ('mtime_monotonic_many_writes', 'dir_many_files', 'dir_deep_nesting',
         'names_crazy_dirs', 'fcntl_lock_basic')
PERSIST = 'many_files_in_one_dir'


def interrupted(signum, frame):
    raise SystemExit(128 + signum)


def process_identity(proc):
    path = Path('/proc') / str(proc.pid)
    stat = (path / 'stat').read_text()
    return dict(pid=proc.pid, start_ticks=int(stat.rsplit(')', 1)[1].split()[19]),
                exe=os.readlink(path / 'exe'), argv=proc.args)


def run_case(mount, case, out, profile, phase=None):
    stem = case if phase is None else phase
    args = ['--timeout-s', '15', '--jobs', '1'] if phase is None else [
        '--phase', phase, '--timeout-s', '60']
    suite = 'posix_suite.py' if phase is None else 'posix_persist.py'
    cmd = [sys.executable, str(ROOT / 'tests/posix' / suite), str(mount.path),
           '--filter', case, '--tag', 'focus', '--keep', '--results',
           str(out / (stem + '.tsv')), *args]
    env = ENV.copy()
    traced = profile and phase is None
    receiver = None
    if traced:
        # Short pathname for sockaddr_un. The directory itself is private.
        address = str(mount.path.parent / 'markers.sock')
        receiver = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        receiver.bind(address)
        receiver.setblocking(False)
        env.update(EFS_POSIX_PHASE_SOCKET=address, EFS_POSIX_PHASE_CLIENT='focus')
    start = time.monotonic()
    limit = {'dir_many_files': 100, PERSIST: 85}.get(case, 40)
    records = []
    dropped = 0
    timeout = False
    proc = None
    with (out / (stem + '.log')).open('x') as log:
        try:
            proc = subprocess.Popen(cmd, env=env, stdout=log, stderr=log,
                                    start_new_session=True)
            while True:
                if receiver is not None:
                    ready, _, _ = select.select([receiver], [], [], .04)
                    if ready:
                        try:
                            record = receiver.recv(512).decode().strip()
                            if len(records) < 1024:
                                records.append(record)
                            else:
                                dropped += 1
                            continue
                        except BlockingIOError:
                            pass
                if proc.poll() is not None:
                    break
                if time.monotonic() - start > limit:
                    timeout = True
                    break
                if receiver is None:
                    time.sleep(.04)
        finally:
            if proc is not None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait(timeout=5)
            if receiver is not None:
                receiver.close()
                Path(address).unlink()
                (out / (stem + '.markers')).write_text('\n'.join(records) + '\n')
            result = dict(cmd=cmd, rc=None if proc is None else proc.returncode,
                          outer_timeout=timeout, elapsed_s=time.monotonic()-start,
                          receiver_overflow=dropped, records=len(records))
            (out / (stem + '.execution.json')).write_text(json.dumps(result, indent=2))


def scenario(mode, case, index):
    out = OUT / (mode + '-' + case)
    out.mkdir()
    # Keep cluster stores on the evidence filesystem, as in the earlier run.
    cluster = k.Cluster(out, 'cluster', [1, 2, 3], ENV)
    store_dir = cluster.dir
    mounts = ROOT / ('m%d' % index)
    mounts.mkdir()
    mounted = []
    procs = []
    identity = []
    profile = mode == 'profile'
    env = dict(ENV, EFS_RPC_PROF='1') if profile else ENV
    try:
        for i in (1, 2, 3):
            procs.append(cluster.start(i, join=1 if i != 1 else None, quota='2G',
                                       extra_env={'EFS_WRITE_PROF': '1'} if profile else None))
        cluster.wait_members([1, 2, 3], 3)
        cluster.wait_log(1, r'raft-host: formed: 3 members')
        k.place_leaders(cluster, 1, groups=(0,))
        k.place_leaders(cluster, 2, groups=(2,))
        cluster.dir = mounts
        mount = k.Mount(cluster, 1, 'client', env)
        mounted.append(mount)
        procs.append(mount.p)
        identity.extend(process_identity(p) for p in procs)
        (out / 'identity.json').write_text(json.dumps(dict(
            processes=identity, ports=cluster.ports,
            clock_epoch_ns=time.time_ns(), clock_mono_ns=time.monotonic_ns(),
            clock_ticks=os.sysconf('SC_CLK_TCK')), indent=2))
        if case != PERSIST:
            run_case(mount, case, out, profile)
        else:
            run_case(mount, case, out, profile, 'prepare')
            mount.close()
            if mount.p.returncode != 0 or mount.mounted():
                raise RuntimeError('persistence prepare mount did not stop cleanly')
            mount = k.Mount(cluster, 1, 'verify-client', env)
            mounted.append(mount)
            procs.append(mount.p)
            identity.append(process_identity(mount.p))
            (out / 'verify-identity.json').write_text(json.dumps(identity[-1], indent=2))
            run_case(mount, case, out, profile, 'verify')
    finally:
        try:
            for mount in list(cluster.mounts):
                mount.close()
        finally:
            cluster.dir = store_dir
            cluster.stop_all()
        for log in mounts.glob('*.log'):
            (out / log.name).write_bytes(log.read_bytes())
        closed = dict(process_exits={p.pid: p.poll() for p in procs},
                      mounted=[str(m.path) for m in mounted if m.mounted()],
                      notes=cluster.notes)
        (out / 'closure.json').write_text(json.dumps(closed, indent=2))
        if closed['mounted'] or any(code != 0 for code in closed['process_exits'].values()):
            raise RuntimeError('nonclean stop')


def pressure():
    cluster = k.Cluster(OUT, 'cluster', [1, 2, 3], ENV)
    store_dir = cluster.dir
    mounts = ROOT / 'pressure-mounts'
    mounts.mkdir()
    products = []
    mounted = []
    backgrounds = []
    try:
        for i in (1, 2, 3):
            products.append(cluster.start(i, join=1 if i != 1 else None, quota='2G'))
        cluster.wait_members([1, 2, 3], 3)
        cluster.wait_log(1, r'raft-host: formed: 3 members')
        k.place_leaders(cluster, 1, groups=(0,))
        k.place_leaders(cluster, 2, groups=(2,))
        cluster.dir = mounts

        def mount(node, name):
            item = k.Mount(cluster, node, name, ENV)
            mounted.append(item)
            products.append(item.p)
            return item

        clients = [mount(node, name) for node, name in [
            (1, 'a0'), (2, 'b0'), (2, 'a1'), (1, 'b1')]]
        prep = mount(1, 'persist-prepare')
        (OUT / 'identity.json').write_text(json.dumps(
            [process_identity(p) for p in products], indent=2))
        start = time.time()
        (OUT / 'lease.json').write_text(json.dumps(
            dict(valid_until=start + 120, allow_write=True)))
        for index in (0, 1):
            cmd = [sys.executable, str(ROOT / 'scripts/soak/workload.py'), 'run',
                   str(clients[index * 2].path), str(clients[index * 2 + 1].path),
                   'pressure%d' % index, str(OUT / ('background%d' % index)),
                   str(start), '120']
            with (OUT / ('background%d.log' % index)).open('x') as log:
                backgrounds.append(subprocess.Popen(
                    cmd, env=ENV, stdout=log, stderr=log, start_new_session=True))

        def basic(index):
            out = OUT / ('basic%d' % index)
            out.mkdir()
            for case in BASIC:
                run_case(clients[index * 2], case, out, False)

        with ThreadPoolExecutor(max_workers=3) as pool:
            lanes = [pool.submit(basic, index) for index in (0, 1)]
            persist = OUT / 'persist'
            persist.mkdir()
            run_case(prep, PERSIST, persist, False, 'prepare')
            prep.close()
            if prep.p.returncode == 0 and not prep.mounted():
                verify = mount(1, 'persist-verify')
                (persist / 'verify-identity.json').write_text(
                    json.dumps(process_identity(verify.p), indent=2))
                run_case(verify, PERSIST, persist, False, 'verify')
            for lane in lanes:
                lane.result()
    finally:
        (OUT / 'drain.request').touch()
        for bg in backgrounds:
            try:
                bg.wait(timeout=52)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(bg.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                bg.wait(timeout=5)
        try:
            for item in list(cluster.mounts):
                item.close()
        finally:
            cluster.dir = store_dir
            cluster.stop_all()
        for log in mounts.glob('*.log'):
            (OUT / log.name).write_bytes(log.read_bytes())
        (OUT / 'closure.json').write_text(json.dumps(dict(
            products={p.pid: p.poll() for p in products},
            backgrounds={p.pid: p.poll() for p in backgrounds},
            mounted=[str(m.path) for m in mounted if m.mounted()],
            notes=cluster.notes), indent=2))

signal.signal(signal.SIGTERM, interrupted)
with (OUT / 'host-before.txt').open('x') as out:
    subprocess.run(['sh', '-c', 'date --iso-8601=ns; uname -a; uptime; cat /proc/loadavg; '
                    'findmnt -T /data1/efs -o SOURCE,FSTYPE,OPTIONS; '
                    'ps -eo pid,comm,pcpu --sort=-pcpu | head -25'], stdout=out, check=True)
if len(sys.argv) > 3 and sys.argv[3] == 'pressure':
    pressure()
else:
    for index, (mode, case) in enumerate(
        [('quiet', case) for case in (*BASIC, PERSIST)] +
        [('profile', case) for case in BASIC[:2]]
    ):
        try:
            scenario(mode, case, index)
        except Exception as exc:
            print(mode, case, repr(exc), flush=True)
            raise
        print(mode, case, 'finished', flush=True)
