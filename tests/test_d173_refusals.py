#!/usr/bin/env python3
"""D173: three refusals a user or operator meets, against real metadata-only members.

1. efs-fuse against a metadata-only cluster exits 1, says why, and leaves nothing mounted.
2. A data request from a raw client is answered MODE_REFUSED and the connection stays usable.
3. A full efsd started with --join at a metadata-only cluster: "refused by ...: member mode mismatch" in its own log,
   "member mode mismatch: refused" in the seed's.
"""
import contextlib
import os
from pathlib import Path
import socket
import subprocess
import sys
from fixture_work import fixture_work
import tempfile

from k33_daemons import claim_port
from sanitize_env import cflags, libefs
from store_root import mount_path, store_dir

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'tests/live'))
import d173_cluster  # noqa: E402


class Cluster(d173_cluster.Cluster):
    def __init__(self, work, ports):
        self.ports = ports
        super().__init__(work, self.ports[0])

    def ep(self, i):
        return f'127.0.0.1:{self.ports[i - 1]}'

    def listening(self, i):  # the base probes base+i-1; these ports are not consecutive
        def probe():
            try:
                socket.create_connection(('127.0.0.1', self.ports[i - 1]), timeout=1).close()
                return True
            except OSError:
                return False
        self.wait(f'member {i} listening', probe)

    def log(self, i):
        return (self.work / f'n{i}.log').read_text(errors='replace')


def main(work, held):
    def endpoint_port():
        port, sock = claim_port('127.0.0.1')
        held.enter_context(contextlib.closing(sock))
        return port

    os.environ['EFS_TRANSPORT'] = 'tcp'
    c = other = None
    try:
        c = Cluster(work / 'c', [endpoint_port() for _ in range(3)])
        if '--no-mount' in sys.argv:
            print('1. mount refusal NOTRUN (--no-mount)', flush=True)
        else:
            mnt = mount_path(work / 'mnt')
            mnt.mkdir(parents=True)
            out = subprocess.run([str(REPO / 'efs-fuse'), c.ep(1), str(mnt), '-f'], capture_output=True, text=True,
                                 timeout=120)
            assert out.returncode == 1 and 'metadata-only cluster cannot be mounted' in out.stdout + out.stderr, \
                (out.returncode, out.stdout + out.stderr)
            assert str(mnt.resolve()) not in Path('/proc/mounts').read_text().split(), 'the refused mount is mounted'
            print('1. efs-fuse refused, nothing mounted PASS', flush=True)

        client = work / 'refusal-client'
        subprocess.run([os.environ.get('CC', 'cc'), *cflags(), '-I', 'include', 'tests/live/d173_refusal_client.c', str(libefs()),
                        '-pthread', '-lm', '-ldl', '-libverbs', '-o', str(client)], cwd=REPO, check=True, timeout=300)
        subprocess.run([str(client), str(c.ports[0])], check=True, timeout=60)
        print('2. a raw data request is refused and the connection stays usable PASS', flush=True)

        store = work / 'full'
        store.mkdir()
        full = f'127.0.0.1:{endpoint_port()}'
        joiner_log = work / 'full.log'
        with joiner_log.open('w') as log:
            other = subprocess.Popen([str(REPO / 'efsd'), '--join', c.ep(1), '--listen', full, str(store), '--quota', '1G',
                                      '--discovery-port', '0'], stdout=log, stderr=subprocess.STDOUT)
        # A joining store names no cluster, so the mode check answers it, not the cluster check (K398).
        dialed = f'refused by {c.ep(1)}: member mode mismatch (this member: full, cluster: metadata-only)'
        c.wait('the dialing side names the refusal', lambda: dialed in joiner_log.read_text(errors='replace'))
        refused = f'member mode mismatch: refused {full} (full member; this cluster is metadata-only)'
        c.wait('the refusing side names it', lambda: refused in c.log(1))
        print('3. both sides name the mode mismatch PASS', flush=True)
    finally:
        for p in [*(c.members.values() if c else []), other]:
            if p and p.poll() is None:
                p.kill()
                p.wait()


if __name__ == '__main__':
    if sys.platform != 'linux':
        print('D173 refusals: NOTRUN (needs Linux)')
        sys.exit(0)
    with fixture_work(prefix='d173-refusals-') as tmp, contextlib.ExitStack() as held:
        main(store_dir(Path(tmp) / 'w'), held)
