#!/usr/bin/env python3
"""K398: a store a 1.0 server wrote is a member's at the first start of 1.0.1, and of 1.0.2 (D219: not told apart).

tests/fixtures/k498-10-seed was written by v1.0.0-alpha (seed at 127.0.0.1:18111, cluster 1c1f232398438619). The
daemon names that cluster in its declaration reply from the stored identity alone, and refuses another one.
"""
import os, shutil, socket, struct, subprocess, sys, tempfile, time
from pathlib import Path
import k33_daemons as k

CLUSTER = 0x1c1f232398438619
VERSION = 32  # EFS_PROTOCOL_VERSION


def declare(cluster):
    with socket.create_connection(('127.0.0.1', 18111), timeout=30) as s:
        s.sendall(struct.pack('>IB', 25, 165) + b'EFSP' + struct.pack('=IQQ', VERSION, 0, 0)[:12] + struct.pack('=Q', cluster))
        reply = b''
        while len(reply) < 21 and (more := s.recv(21 - len(reply))):
            reply += more
    assert reply[4] == 166, reply
    return struct.unpack('=iIQ', reply[5:])


k.store_root()
work = Path(tempfile.mkdtemp(prefix='efs-k398-ten-', dir=os.environ.get('TMPDIR'))).resolve()
shutil.copytree(Path(__file__).resolve().parent / 'fixtures' / 'k498-10-seed', work / 'n1' / 'mdraft')
env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
with open(work / 'n1.log', 'w') as log:
    p = subprocess.Popen([str(k.EFSD), '127.0.0.1:18111', str(work / 'n1'), '--writers', '2', '--discovery-port', '0'],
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
    rc, version, cluster = declare(CLUSTER + 1)
    assert rc != 0 and cluster == CLUSTER, (rc, hex(cluster))
    assert p.poll() is None
    print('K398: a 1.0 store starts as a member of its cluster PASS')
finally:
    p.kill()
    p.wait()
shutil.rmtree(work)
