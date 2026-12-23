#!/usr/bin/env python3
"""Run the clean arm of K109 with three already-launched private members."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests/live'))
from k109_stalled_member_unmount import CLEAN_MS, STALL_LOG, fill, stalled  # noqa: E402
from k33_daemons import Cluster, mgmt, payload, place_leaders  # noqa: E402


class Fixture:
    """Adapt the existing K109 load and leader-placement methods to shared logs."""

    poll_max = 0.5
    leader_placement = Cluster.leader_placement

    def __init__(self, work, endpoints, hosts):
        self.work = work
        self.ports = dict(enumerate(endpoints, 1))
        self.hosts = dict(enumerate(hosts, 1))
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_TEST_')}
        self.env['EFS_TRANSPORT'] = 'tcp'

    def ep(self, member):
        return self.ports[member]

    def log(self, member):
        return (self.work / (self.hosts[member] + '.log')).read_text(errors='replace')

    def node_id(self, member):
        ids = re.findall(r'node (\d+) listening on ', self.log(member))
        if not ids:
            raise RuntimeError(f'member {member} did not report its node ID')
        return int(ids[-1])

    def check_alive(self):
        for host in self.hosts.values():
            if (self.work / (host + '.rc')).exists():
                raise RuntimeError(f'{host} exited before clients stopped')

    def wait_log(self, member, pattern, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.check_alive()
            if re.search(pattern, self.log(member)):
                return
            time.sleep(self.poll_max)
        raise RuntimeError(f'member {member} never logged {pattern!r}')


def run_mount(fixture, mount, index):
    log = fixture.work / f'mount-{index}.log'
    mount.mkdir()
    with log.open('x') as output:
        client = subprocess.Popen(
            [str(ROOT / 'efs-fuse'), fixture.ep(1), str(mount), '-f', '-ofsname=none,subtype=efs-fuse'],
            env=fixture.env, stdout=output, stderr=subprocess.STDOUT,
        )
        (fixture.work / f'mount-{index}.pid').write_text(f'{client.pid}\n')
        try:
            until = time.monotonic() + 30
            while not mount.is_mount():
                if client.poll() is not None or time.monotonic() >= until:
                    raise RuntimeError(f'foreground client failed readiness: {log}')
                time.sleep(0.1)
            if index == 1:
                settings_rc, settings = mgmt(fixture.env, 'settings', '--mount', str(mount))
                (fixture.work / 'mount-settings.log').write_text(settings)
                if settings_rc:
                    raise RuntimeError('mounted client settings could not be read')
            for file_index in range(4):
                name = f'm{index}-f{file_index}'
                data = payload(name, 65536 + file_index * 4099)
                with (mount / name).open('xb', buffering=0) as file:
                    if file.write(data) != len(data):
                        raise RuntimeError(f'short write on {name}')
                    os.fsync(file.fileno())
            rc, status = mgmt(fixture.env, 'raft-status', fixture.ep(3))
            (fixture.work / f'stalled-before-stop-{index}.log').write_text(status)
            if rc or not stalled(fixture, 3):
                raise RuntimeError(f'member 3 not reachable and apply-deferred before stop {index}')
        finally:
            # Preserve the same normal stop path even if the write or pre-stop oracle fails.
            began = time.monotonic()
            stop = subprocess.run(
                [str(ROOT / 'scripts/client.sh'), 'stop', str(mount)],
                cwd=ROOT, env=fixture.env, capture_output=True, text=True, timeout=300,
            )
            elapsed = time.monotonic() - began
            (fixture.work / f'stop-{index}.log').write_text(stop.stdout + stop.stderr)
            rc = client.wait(timeout=120)
            if stop.returncode or rc or client_alive_at_mount(mount):
                raise RuntimeError(f'normal stop failed: stop_rc={stop.returncode}, client_rc={rc}, {mount}')
    revokes = [line for line in log.read_text().splitlines() if 'session revoked at unmount' in line]
    revoke = revokes[-1] if revokes else ''
    ms = re.search(r'\bms=(\d+)', revoke)
    good = (ms and re.search(r'\brc=0\b', revoke) and
            int(ms[1]) < CLEAN_MS and elapsed * 1000 < CLEAN_MS)
    print(f'run={index} stop_rc={stop.returncode} client_rc={rc} stop_s={elapsed:.3f} ok={int(bool(good))} {revoke}',
          flush=True)
    if not good:
        raise RuntimeError(f'run {index} lacked successful revoke under {CLEAN_MS} ms')


def client_alive_at_mount(mount):
    # The table still lists a mount if a FUSE connection died (ENOTCONN).
    return any(line.split()[1] == str(mount) for line in Path('/proc/mounts').read_text().splitlines())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('work', type=Path)
    parser.add_argument('mount_root', type=Path)
    parser.add_argument('--endpoints', nargs=3, required=True)
    parser.add_argument('--hosts', nargs=3, required=True)
    parser.add_argument('--runs', type=int, default=3)
    args = parser.parse_args()
    fixture = Fixture(args.work.resolve(), args.endpoints, args.hosts)
    args.mount_root.mkdir()
    marker = fixture.work / 'compact.armed'
    ready_deadline = time.monotonic() + 120
    while len({fixture.node_id(i) for i in (1, 2, 3) if 'raft-host: formed: 3 members' in fixture.log(i)}) != 3:
        fixture.check_alive()
        if time.monotonic() >= ready_deadline:
            raise RuntimeError('three distinct members did not form')
        time.sleep(fixture.poll_max)
    print(f'leaders={place_leaders(fixture, 1)}', flush=True)
    marker.touch(exist_ok=False)
    try:
        fill(fixture, [3], deadline=900)
        fixture.wait_log(3, STALL_LOG, timeout=30)
        for index in range(1, args.runs + 1):
            run_mount(fixture, args.mount_root / f'm{index}', index)
        # Both groups are on the seed. A late reply can be logged after the
        # client already finished on the sealed majority.
        victim = fixture.node_id(3)
        disputed = rf'storage-fence: member={victim} floor=\d+ check=0 rc=-\d+.*'
        fixture.wait_log(1, disputed, timeout=30)
        print(re.search(disputed, fixture.log(1))[0], flush=True)
        print(f'PASS {args.runs}/{args.runs}', flush=True)
    finally:
        # Keep the marker, but move it away from the path the fault hook checks.
        marker.rename(fixture.work / 'compact.released')
        fixture.wait_log(3, 'kv-fault: compactor released', timeout=30)


if __name__ == '__main__':
    main()
