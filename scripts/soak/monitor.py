#!/usr/bin/env python3
"""Mac watchdog: fixed guards and leases, bounded observations, explicit stop.

A monitor-complete receipt acknowledges monitor shutdown, not fixture closure.
The controller must drain workers and verify owned mounts/processes separately.
If lease revocation fails, its safe_after bound is the earliest conservative
lease-expiry time; never treat an SSH error as successful revocation.
"""
import concurrent.futures
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time
from snapshot_ring import record as record_ring

HOSTS = ('efs1', 'efs2', 'efs3')
CLIENTS = HOSTS[:2]
LEASE_SECONDS = 90


def ssh(host, command, data=None):
    p = subprocess.run(['ssh', '-o', 'ConnectTimeout=6', '-o',
        'ServerAliveInterval=5', '-o', 'ServerAliveCountMax=1', host, command],
        input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
    if p.returncode:
        raise RuntimeError(p.stderr.decode()[-200:])
    return p.stdout


def write(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value))
    os.replace(tmp, path)


REMOTE='''import json,shutil,pathlib,subprocess
r=pathlib.Path(REMOTE_ROOT)
d={"free":shutil.disk_usage(r).free,"os_free":shutil.disk_usage("/").free}
d["mem_available_kib"]=int(next(l.split()[1] for l in pathlib.Path("/proc/meminfo").read_text().splitlines() if l.startswith("MemAvailable:")))
d["store_bytes"]=store_bytes(r/"store")
for name in ("node-metrics-run.json","client-a.json","client-b.json","workload/status.json","coverage-state.json"):
 try:d[name]=json.loads((r/name).read_text())
 except Exception:pass
print(json.dumps(d))
'''


class Monitor:
    def __init__(self, root, remote=ssh, clock=time.time):
        self.root = Path(root)
        self.manifest = json.loads((self.root / 'run.json').read_text())
        self.remote_root = self.manifest['remote_root']
        r = self.remote_root
        assert r.startswith('/data1/efs/evidence/') and all(c.isalnum() or c in '/-_' for c in r)
        assert len(Path(r).parts) == 5 and Path(r).name not in ('.', '..')
        self.start = self.manifest['start']
        self.end = self.manifest.get('end')
        self.continuous = self.manifest.get('mode') == 'continuous'
        assert (self.continuous and self.end is None) or (not self.continuous and self.end is not None)
        self.usage = (self.root / 'store_usage.py').read_text()
        self.remote, self.clock = remote, clock
        self.stopping = False
        self.recorded = set()
        try:
            deadline = json.loads((self.root / 'lease-deadline.json').read_text())
            assert deadline['source'] == self.manifest['source']
            self.grant_until = deadline['valid_until']
        except FileNotFoundError:
            self.grant_until = 0

    def stop_requested(self):
        self.stopping = self.stopping or (self.root / 'monitor.stop').exists() or (self.root / 'monitor-complete.json').exists()
        return self.stopping

    def inspect(self, host):
        try:
            code = 'REMOTE_ROOT=' + repr(self.remote_root) + '\n' + self.usage + '\n' + REMOTE
            return json.loads(self.remote(host, 'sudo -n -u efs python3 -', code.encode()))
        except Exception as e:
            return {'inspection_error': str(e)[:256]}

    def lease(self, host, allowed, until):
        r = self.remote_root
        if allowed:
            # Persist before SSH: a timeout may still have installed the
            # lease. Keep the bound across restart or wall-clock rollback.
            self.grant_until = max(self.grant_until, until)
            write(self.root / 'lease-deadline.json',
                  dict(source=self.manifest['source'], valid_until=self.grant_until))
        self.remote(host, f'sudo -n -u efs python3 {r}/lease_writer.py {r}/lease.json',
                    json.dumps(dict(valid_until=until, allow_write=allowed)).encode())

    def tick(self, hosts=None, free=None):
        now = self.clock()
        if self.stop_requested():
            return False
        if not self.continuous and now >= self.end + LEASE_SECONDS:
            return False
        if free is None:
            free = shutil.disk_usage('/System/Volumes/Data').free
        if hosts is None:
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                hosts = dict(zip(HOSTS, pool.map(self.inspect, HOSTS)))
        allow = free > 100*1024**3 and all(
            'inspection_error' not in d and d['free'] > 5*1024**3 and
            d['os_free'] > 1024**3 and d['mem_available_kib'] > 200*1024 and
            d['store_bytes'] < 6*1024**3 for d in hosts.values())
        allow = allow and (self.continuous or now < self.end)
        lease_results = {}
        for host in CLIENTS:
            # A stop during inspection or an earlier SSH call cannot renew
            # another lease. shutdown() revokes any earlier in-flight grant.
            allowed = allow and not self.stop_requested()
            try:
                self.lease(host, allowed, now + LEASE_SECONDS if allowed else 0)
                lease_results[host] = 'granted' if allowed else 'denied'
            except Exception as e:
                lease_results[host] = 'error: ' + str(e)[:200]
        snap = dict(time=now, elapsed=now-self.start, mac_free=free,
                    allow_write=allow and not self.stop_requested(), hosts=hosts,
                    lease_results=lease_results)
        write(self.root / 'latest.json', snap)
        if self.continuous:
            record_ring(self.root, (now-self.start)/60, dict(snap, source=self.manifest['source']))
        else:
            minute = int((now-self.start)//60)
            if minute % 5 == 0 and not (self.root / f'minute-{minute:04d}.json').exists():
                write(self.root / f'minute-{minute:04d}.json', snap)
            for m in [5, 10, 20, 40] + list(range(80, 1441, 80)):
                if now >= self.start + m*60 and m not in self.recorded:
                    write(self.root / f'checkpoint-{m:04d}.json', snap)
                    self.recorded.add(m)
        return not self.stop_requested()

    def shutdown(self, reason):
        self.stopping = True
        # Persist the latch before attempting network revocation.
        write(self.root / 'monitor.stop', dict(time=self.clock(), reason=reason))
        revoked = {}
        for host in CLIENTS:
            try:
                self.lease(host, False, 0)
                revoked[host] = True
            except Exception:
                revoked[host] = False
        now = self.clock()
        receipt = dict(time=now, reason=reason, source=self.manifest['source'],
                       remote_root=self.remote_root, leases_revoked=revoked,
                       safe_after=now if all(revoked.values()) else max(now+LEASE_SECONDS, self.grant_until),
                       fixture_closed=False)
        write(self.root / 'monitor-complete.json', receipt)
        return receipt


def main(root):
    root = Path(root)
    with (root / 'monitor.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        monitor = Monitor(root)
        def stop(*args):
            monitor.stopping = True
        old = signal.signal(signal.SIGTERM, stop)
        reason = 'stop requested or finite monitoring window ended'
        try:
            while monitor.tick():
                for _ in range(15):
                    if monitor.stop_requested():
                        break
                    time.sleep(1)
        except BaseException:
            reason = 'monitor exception; inspect before restarting'
            raise
        finally:
            monitor.shutdown(reason)
            signal.signal(signal.SIGTERM, old)


if __name__ == '__main__':
    main(Path(__file__).parent)
