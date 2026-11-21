#!/usr/bin/env python3
"""Stop admissions and prove monitor exit before owned fixture shutdown.

This gate does not unmount, stop services, or authorize raw-store deletion.
Run repeatedly until READY; preserve receipts on any error.
"""
import fcntl
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

HOSTS = ('efs1', 'efs2')


def atomic(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, indent=2) + '\n')
    os.replace(tmp, path)


def remote_drain(host, root):
    subprocess.run(['ssh', '-o', 'ConnectTimeout=6', '-o', 'ServerAliveInterval=5',
                    '-o', 'ServerAliveCountMax=1', host,
                    'sudo -n -u efs touch ' + root + '/drain.request'],
                   check=True, capture_output=True, timeout=20)


def step(directory, remote=remote_drain, now=None):
    directory = Path(directory)
    now = time.time() if now is None else now
    manifest = json.loads((directory / 'run.json').read_text())
    source, root = manifest['source'], manifest['remote_root']
    if not re.fullmatch(r'[0-9a-f]{40}', source):
        raise ValueError('invalid source')
    if not re.fullmatch(r'/data1/efs/evidence/mac-continuous-[a-zA-Z0-9-]+', root):
        raise ValueError('invalid continuous owned root')
    if manifest.get('mode') != 'continuous' or manifest.get('end') is not None:
        raise ValueError('not a continuous manifest')
    # Serialize invocations, including stop-marker writes and receipt inspection.
    with (directory / 'closure.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        (directory / 'monitor.stop').touch()
        drains = {}
        for host in HOSTS:
            try:
                remote(host, root)
                drains[host] = True
            except Exception:
                drains[host] = False
        result = dict(source=source, remote_root=root, time=now,
                      drain_requested=drains, state='WAIT_MONITOR', fixture_closed=False)
        receipt_path = directory / 'monitor-complete.json'
        if receipt_path.exists():
            receipt = json.loads(receipt_path.read_text())
            if receipt.get('source') != source or receipt.get('remote_root') != root:
                raise ValueError('foreign monitor receipt')
            revoked = receipt.get('leases_revoked')
            if not isinstance(revoked, dict) or set(revoked) != set(HOSTS) or any(type(v) is not bool for v in revoked.values()):
                raise ValueError('invalid revocation receipt')
            deadline = receipt.get('safe_after')
            if type(deadline) not in (int, float) or not math.isfinite(deadline):
                raise ValueError('invalid expiry bound')
            # Receipt is written before monitor releases its lifetime lock.
            with (directory / 'monitor.lock').open('a') as monitor_lock:
                try:
                    fcntl.flock(monitor_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    pass
                else:
                    result['state'] = ('WAIT_EXPIRY' if now < deadline else
                                       'WAIT_DRAIN_REQUEST' if not all(drains.values()) else 'READY')
                    result['safe_after'] = deadline
        atomic(directory / 'closure-gate.json', result)
        return result


if __name__ == '__main__':
    print(json.dumps(step(sys.argv[1])))
