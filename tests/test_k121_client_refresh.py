#!/usr/bin/env python3
"""K121 client refresh: another client extends the file between A's look and A's truncate.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), two mounts (A on node 1, B on node 2), leaders on node 3.
  1. a file of 200000 bytes is written;
  2. A's truncate to 50000 bytes is sent and held on node 3 (EFS_FAULT_HOLD_REQUEST_FILE) after A's getattr;
  3. B writes 60000 bytes past the end and closes (260000 bytes);
  4. the held truncate is released: node 3 refuses it (state moved: `truncate refused` line, nothing proposed);
  5. A looks again and resends under a NEW identity within its deadline: the truncate succeeds.
Expected: A's os.truncate returns normally, the file has the size A asked (50000, bytes intact), node 3 refused exactly one
copy and applied exactly one truncate (the first identity left no receipt). Exit 1 otherwise."""
import os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402
from test_k121_late_truncate import layout  # noqa: E402

HOLD_NODE = 3


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k121r-', dir=os.environ.get('TMPDIR')))
    typ, off, mask = layout(work)
    hold, fifo = work / 'hold', work / 'release'
    os.mkfifo(fifo)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env['EFS_RAFT_DBG'] = '1'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    ok = False
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1,
                    extra_env={'EFS_FAULT_HOLD_REQUEST_FILE': str(hold)} if i == HOLD_NODE else None)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, HOLD_NODE, groups=(0, 2), timeout=15)
        a = k.Mount(c, 1, 'mntA')
        b = k.Mount(c, 2, 'mntB')
        (a.path / 'd').mkdir()
        fa = a.path / 'd' / 'f'
        fa.write_bytes(b'A' * 200000)
        hold.write_text(f'{typ} {off} {mask} {fifo}\n')
        r = {}

        def body():
            t0 = time.monotonic()
            try:
                os.truncate(fa, 50000)
                r['value'] = 'ok'
            except OSError as e:
                r['error'] = repr(e)
            r['seconds'] = time.monotonic() - t0
        t = threading.Thread(target=body)
        t.start()
        c.wait_log(HOLD_NODE, r'EFS_FAULT_HOLD_REQUEST_FILE holds type=')
        fb = b.path / 'd' / 'f'
        deadline = time.monotonic() + 30
        while not fb.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        with open(fb, 'r+b') as h:
            h.seek(200000)
            h.write(b'Z' * 60000)
        assert fb.stat().st_size == 260000
        fd = os.open(fifo, os.O_WRONLY)
        os.close(fd)
        t.join(timeout=60)
        assert not t.is_alive(), 'A\'s truncate did not return'
        print(f'A truncate: {r}', flush=True)
        assert r.get('value') == 'ok', r
        chk = k.Mount(c, 1, 'chk')
        q = chk.path / 'd' / 'f'
        got = q.read_bytes()
        print(f'file after: {len(got)} bytes, intact: {got == b"A" * 50000}', flush=True)
        assert got == b'A' * 50000
        log = c.last_run(HOLD_NODE)
        refused = len(re.findall(r'truncate refused: state moved', log))
        applied = len(re.findall(r'applied truncate-lazy .*size=50000 .*rc=0', log))
        print(f'node 3: refused={refused} applied={applied}', flush=True)
        assert refused == 1 and applied == 1, (refused, applied)
        ok = True
        print('K121 client refresh: PASS (one refusal, one refresh, one effect)', flush=True)
    finally:
        try:
            fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
        except OSError:
            pass
        c.stop_all()
        if ok and not os.environ.get('K121_KEEP'):
            subprocess.run(['rm', '-rf', str(work)])
        else:
            print(f'kept {work}', flush=True)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
