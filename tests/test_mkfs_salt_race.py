#!/usr/bin/env python3
"""raft-mkfs requests against automatic formation: both run the formation, on different threads of one member.

Three nodes start. Once a member thread has begun to form the cluster by itself, four requesters send raft-mkfs to that
member without pause until each had three successful replies. (Requests sent from the first listen usually form the
cluster before any member thread does; one sent to another, still unformed member waits there for 20 s.) Every
successful reply must carry the one committed salt that raft-status shows. Under ThreadSanitizer
(tests/sanitizer_check.sh tsan, entry mkfs_salt_race) an unordered access to what two formations share is a report: the
member's salt was one.
"""
import os, re, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, EFSD, MGMT, mgmt  # noqa: E402

for b in (EFSD, MGMT):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
work = Path(tempfile.mkdtemp(prefix='efs-mkfs-salt-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
REQUESTERS, WANT = 4, 3
t0 = time.time()
c = Cluster(work, 'salt', [1, 2, 3], env)
replies, errors = [], []


def ask(node):
    """raft-mkfs until WANT successes. A refusal before formation (or before the first election) is retried."""
    try:
        got, end = 0, time.time() + 60
        while got < WANT:
            rc, out = mgmt(c.env, 'raft-mkfs', c.ep(node))
            m = re.search(r'raft-mkfs rc=(-?\d+) .*salt=(\d+)', out)
            if m and rc == 0:
                got += 1
                replies.append((node, int(m.group(2))))
            else:
                assert time.time() < end, (node, got, out)
                c.check_alive()
    except BaseException as e:  # reported by the main thread
        errors.append(e)


try:
    c.start(1)
    c.wait_log(1, r'node 1 listening on ')
    c.start(2, join=1)
    c.start(3, join=1)
    end = time.time() + 60
    node = None
    while node is None:
        c.check_alive()
        assert time.time() < end, ('no automatic formation', c.log(1)[-2000:])
        time.sleep(0.02)
        node = next((i for i in c.procs if 'raft-host: forming automatically' in c.log(i)), None)
    threads = [threading.Thread(target=ask, args=(node,)) for _ in range(REQUESTERS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, errors
    rc, status = mgmt(c.env, 'raft-status', c.ep(node))
    committed = int(re.search(r'root=1 salt=(\d+)', status).group(1))
    wrong = [r for r in replies if r[1] != committed]
    assert not wrong, ('a successful reply carried another salt', committed, wrong)
finally:
    c.stop_all()
print(f'mkfs salt race: PASS ({len(replies)} successful replies from the forming member, one salt) in {time.time() - t0:.1f} s')
