#!/usr/bin/env python3
"""K510 handler-level cell: the second copy of a truncate, after its first copy committed and lost its reply, is answered
from the receipt even while a staged publication pins the file.

Three private members (tests/k33_daemons.py, fault build: tests/faults/efsd and efs-fuse). Arm R:
  1. EFS_FAULT_TRUNCATE_DROP_REPLY_FILE holds 6000 ms: the first copy of the truncate commits, then its reply is dropped
     for 6 s (the daemon answers BUSY after the delay); the client resends the same operation identity.
  2. While the reply is held, EFS_FAULT_PUBLICATION_APPLY_FILE is created and a write is made on mount 2: its publication is
     staged and its apply is refused, so the file is pinned (a staged publication between the commit and the second copy).
  3. The second copy reaches the handler: the receipt answers it first (before any pin or entry), the log prints
     "raft-host: truncate answered from receipt", and truncate(2) returns 0 with the file empty.
Without the receipt block in host_truncate_lazy the second copy meets the pin and is refused (BUSY) until the publication
gate is lifted; this cell then reports the missing line (FAIL), which is its red.
Exit 0 on pass; NOTRUN is 77 (no fuse, no fault build).
"""
import os, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

ROOT = Path(__file__).resolve().parents[1]
PIN_HOLD_S = 12
ANSWER_LINE = 'raft-host: truncate answered from receipt'


def main():
    if not k.fuse_ok() or not (ROOT / 'tests/faults/efsd').exists():
        print('NOTRUN: needs FUSE and the fault build (tests/faults/efsd, efs-fuse)')
        return 77
    work = Path(tempfile.mkdtemp(prefix='efs-k510-handler-', dir=os.environ.get('TMPDIR')))
    drop = work / 'drop-reply'
    park = work / 'park-publication-apply'
    env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env['EFS_FAULT_TRUNCATE_DROP_REPLY_FILE'] = str(drop)
    env['EFS_FAULT_PUBLICATION_APPLY_FILE'] = str(park)
    c = k.Cluster(work, 'h', [1, 2, 3], env)
    m1 = m2 = None
    try:
        c.start(1)
        c.start(2, join=1)
        c.start(3, join=1)
        c.wait_members([1, 2, 3], 3)
        m1 = k.Mount(c, 1, 'one')
        m2 = k.Mount(c, 2, 'two')
        f = m1.path / 'h'
        f.write_bytes(b'H' * 65536)

        drop.write_text('6000')
        result = {}

        def truncate():
            try:
                os.truncate(f, 0)
                result['rc'] = 0
            except OSError as e:
                result['err'] = e
        t = threading.Thread(target=truncate, daemon=True)
        t.start()
        # the first copy committed and its reply is held (the daemon logs it once the commit is in)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and not any('fault truncate' in c.log(i) for i in (1, 2, 3)):
            time.sleep(0.05)
        assert any('fault truncate' in c.log(i) for i in (1, 2, 3)), 'the first copy never committed under the fault'
        # the staged publication between the commit and the second copy: its apply is refused, the file stays pinned
        park.write_text('1')
        w = threading.Thread(target=lambda: open(m2.path / 'h', 'ab').write(b'P' * 4096), daemon=True)
        w.start()
        # The publication stays staged while the gate exists (its apply is refused), so the file stays pinned. The second copy
        # must be answered while the gate still exists: the truncate returns before the gate is lifted. Without the receipt the
        # second copy would meet the pin and wait for the lift (this is the red). No member line shows the pin itself.
        t.join(PIN_HOLD_S)
        returned_under_gate = not t.is_alive()
        park.unlink(missing_ok=True)
        t.join(60)
        w.join(30)
        assert result, 'truncate never returned'
        assert 'err' not in result, f"truncate failed: {result['err']}"
        answered = sum(c.log(i).count(ANSWER_LINE) for i in (1, 2, 3))
        assert answered >= 1, f'no "{ANSWER_LINE}" line: the second copy was not answered from the receipt'
        assert returned_under_gate, 'the truncate waited for the publication gate to lift: the second copy met the pin (no receipt answer)'
        # the write was issued after the first copy committed, so its 4096 bytes may land after the truncate: 0 or 4096
        assert f.stat().st_size in (0, 4096), f'size {f.stat().st_size} after the truncate and the write'
        assert not w.is_alive(), 'the write never returned'
        print(f'handler cell: first copy committed, reply held; publication staged and pinned; second copy answered from the '
              f'receipt ({answered} line(s)); truncate returned 0; size {f.stat().st_size} PASS', flush=True)
        return 0
    finally:
        park.unlink(missing_ok=True)
        if m2 is not None:
            m2.close()
        if m1 is not None:
            m1.close()
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
