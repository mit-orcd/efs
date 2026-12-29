#!/usr/bin/env python3
"""D173 refuses the version 16 seed without altering it.

Keep K398's declaration checks on a fresh seed of the current version.
"""
import os, shutil, socket, struct, subprocess, tempfile, time
from pathlib import Path
import k33_daemons as k

VERSION = 31  # EFS_PROTOCOL_VERSION
port, held = k.claim_port()
endpoint = f'127.0.0.1:{port}'


def declare(cluster):
    with socket.create_connection(('127.0.0.1', port), timeout=30) as s:
        s.sendall(struct.pack('>IB', 25, 165) + b'EFSP' + struct.pack('=IQQ', VERSION, 0, 0)[:12] + struct.pack('=Q', cluster))
        reply = b''
        while len(reply) < 21 and (more := s.recv(21 - len(reply))):
            reply += more
    assert reply[4] == 166, reply
    return struct.unpack('=iIQ', reply[5:])


k.store_root()
work = Path(tempfile.mkdtemp(prefix='efs-k398-ten-', dir=os.environ.get('TMPDIR'))).resolve()
env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
stores = k.store_dir(work / 'stores')
old = stores / 'old' / 'mdraft'
shutil.copytree(Path(__file__).resolve().parent / 'fixtures' / 'k498-10-seed', old)
before = {p.name: p.read_bytes() for p in old.iterdir()}
refused = subprocess.run([str(k.EFSD), endpoint, str(old.parent), '--writers', '2', '--discovery-port', '0'],
                         env=env, capture_output=True, text=True, timeout=30)
out = refused.stdout + refused.stderr
assert refused.returncode == 1 and 'another version (16, this build reads 18)' in out, (refused.returncode, out[-1500:])
assert {p.name: p.read_bytes() for p in old.iterdir()} == before, 'the refusal changed the old store'
assert list(old.parent.iterdir()) == [old], 'the refusal created storage files'
print('D173: version 16 refused without changing the store PASS')

subprocess.run([str(k.EFSD), '--init-cluster', endpoint, str(stores / 'n1')], check=True, env=env, timeout=30)
identity = (stores / 'n1' / 'mdraft' / 'identity.bin').read_bytes()
CLUSTER = int.from_bytes(identity[32:40], 'big')
assert CLUSTER
with open(work / 'n1.log', 'w') as log:
    p = subprocess.Popen([str(k.EFSD), endpoint, str(stores / 'n1'), '--writers', '2', '--discovery-port', '0'],
                         env=env, stdout=log, stderr=subprocess.STDOUT)
try:
    due = time.monotonic() + 30
    while True:
        try:
            rc, version, cluster = declare(0)
            break
        except OSError:
            assert p.poll() is None and time.monotonic() < due, (work / 'n1.log').read_text()[-2000:]
            time.sleep(0.1)
    assert (rc, version, cluster) == (0, VERSION, CLUSTER), (rc, version, hex(cluster))
    rc, version, cluster = declare(1 if CLUSTER != 1 else 2)
    assert rc != 0 and cluster == CLUSTER, (rc, hex(cluster))
    assert p.poll() is None
    print('K398: a current seed declares its cluster and refuses a different one PASS')
finally:
    p.kill()
    p.wait()
    held.close()
shutil.rmtree(work)
