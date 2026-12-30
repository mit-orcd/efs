#!/usr/bin/env python3
"""K664: a REPORT unit judged from a store an image import touched is not published from that judgement.

    python3 scripts/evidence/k664/report_unit_cell.py

Fault build (EFS_FAULT_PUB_STAMP_MOVED_FILE), FUSE, EFS_STORE_ROOT and TMPDIR on the data volume, 3 loopback members,
two mounts. A file of several chunks is written and fsync()ed while the second unit's look says the store moved: fsync()
returns 0, the other mount reads every byte and the size, and no record is published twice (the records before the
one refused are committed, and the resend under the publication id stores none of them again). The resend reaches the
same member; one that reaches another is not exercised. Exit 1 FAIL, 2 NOTRUN."""
import errno, os, re, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

HOOK = 'EFS_FAULT_PUB_STAMP_MOVED_FILE'


def main():
    k.FUSE = k.root / 'tests/faults/symlink-replay-client'
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE and tests/faults/symlink-replay-client: not a pass'); return 2
    work = Path(tempfile.mkdtemp(prefix='efs-k664r-', dir=os.environ.get('TMPDIR')))
    gate = work / 'moved'
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1', **{HOOK: str(gate)})
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    fired = lambda: ''.join(c.last_run(i) for i in (1, 2, 3)).count("unit's stamp moved")
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        m, o = k.Mount(c, 1, 'a'), k.Mount(c, 2, 'b')
        data = os.urandom(8 << 20)
        fd = os.open(m.path / 'f', os.O_CREAT | os.O_WRONLY, 0o644)
        time.sleep(1)
        gate.write_bytes(b'')
        start, rc = time.monotonic(), 0
        try:
            for at in range(0, len(data), 128 << 10): # one write() per chunk: separate records, not one unit
                os.write(fd, data[at:at + (128 << 10)])
            os.fsync(fd)
            os.close(fd)
        except OSError as e:
            rc = errno.errorcode.get(e.errno, e.errno)
        took = time.monotonic() - start
        got = (o.path / 'f').read_bytes()
        log = ''.join(c.last_run(i) for i in (1, 2, 3))
        put = {}
        for ci in re.findall(r'report pub ino=\d+ ci=(\d+) sz=\d+ rc=0 clen=[1-9]', log):
            put[ci] = put.get(ci, 0) + 1
        later = [int(n) for n in re.findall(r"stamp moved rec=(\d+)", log)]
        ok = rc == 0 and fired() == 1 and got == data and later and later[0] > 0 and put and set(put.values()) == {1}
        print('K664 report unit rec=%s records=%d published-twice=%d' % (later, len(put), sum(v > 1 for v in put.values())))
        print('K664 report unit fired=%d fsync=%s size=%d bytes=%s %.1fs %s' %
              (fired(), rc, len(got), got == data, took, 'PASS' if ok else 'FAIL' if fired() else 'NOTRUN'), flush=True)
        m.close(); o.close()
        return 0 if ok else 1 if fired() else 2
    finally:
        c.stop_all()
        print('logs:', work)


if __name__ == '__main__':
    sys.exit(main())
