#!/usr/bin/env python3
"""K126 client refresh: another client changes the victim between A's look and A's unlink (or rename over it).

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), two mounts (A on node 1, B on node 2), leaders on node 3.
Argument: unlink | rename.
  1. B writes d/f (200000 bytes); A looks at d/f;
  2. A's unlink(d/f) (rename: rename(d/s, d/f), s holding 'S') is sent and held on node 3 (EFS_FAULT_HOLD_REQUEST_FILE) after
     A named the victim it saw;
  3. B appends 60000 bytes and closes (the victim's revision moves);
  4. the held request is released: node 3 refuses it (`victim refused` line, nothing proposed);
  5. A looks again and resends under a NEW identity within its deadline: the call succeeds.
Expected: A's call returns normally, d/f is gone (rename: d/f holds 'S', d/s is gone), node 3 refused exactly one request.
Exit 1 otherwise."""
import os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

root = Path(__file__).resolve().parents[1]
MODE = sys.argv[1] if len(sys.argv) > 1 else 'unlink'
assert MODE in ('unlink', 'rename'), MODE
HOLD_NODE = 3


def msg_type(work):
    src = work / 'ty.c'
    src.write_text('#include <stdio.h>\n#include "efs/protocol.h"\nint main(void){printf("%u",(unsigned)'
                   + ('EFS_MSG_INODE_UNLINK' if MODE == 'unlink' else 'EFS_MSG_INODE_RENAME_AT') + ');return 0;}\n')
    subprocess.run(['cc', '-std=gnu11', '-I' + str(root / 'include'), str(src), '-o', str(work / 'ty')], check=True)
    return subprocess.run([str(work / 'ty')], check=True, capture_output=True, text=True).stdout.strip()


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k126r-', dir=os.environ.get('TMPDIR')))
    typ = msg_type(work)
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
        (b.path / 'd').mkdir()
        fb = b.path / 'd' / 'f'
        fb.write_bytes(b'A' * 200000)
        fa, sa = a.path / 'd' / 'f', a.path / 'd' / 's'
        if MODE == 'rename':
            sa.write_bytes(b'S')
        assert fa.stat().st_size == 200000
        hold.write_text(f'{typ} -1 0 {fifo}\n')
        r = {}

        def body():
            t0 = time.monotonic()
            try:
                os.unlink(fa) if MODE == 'unlink' else os.rename(sa, fa)
                r['value'] = 'ok'
            except OSError as e:
                r['error'] = repr(e)
            r['seconds'] = time.monotonic() - t0
        t = threading.Thread(target=body)
        t.start()
        c.wait_log(HOLD_NODE, r'EFS_FAULT_HOLD_REQUEST_FILE holds type=')
        with open(fb, 'ab') as h:
            h.write(b'Z' * 60000)
            h.flush()
            os.fsync(h.fileno())
        os.close(os.open(fifo, os.O_WRONLY))
        t.join(timeout=60)
        assert not t.is_alive(), "A's call did not return"
        print(f'A {MODE}: {r}', flush=True)
        assert r.get('value') == 'ok', r
        chk = k.Mount(c, 1, 'chk')
        q, qs = chk.path / 'd' / 'f', chk.path / 'd' / 's'
        if MODE == 'unlink':
            assert not q.exists(), 'f still there'
        else:
            assert q.read_bytes() == b'S' and not qs.exists(), (q.exists(), qs.exists())
        refused = len(re.findall(r'victim refused: moved', c.last_run(HOLD_NODE)))
        print(f'node 3: refused={refused}', flush=True)
        assert refused == 1, refused
        ok = True
        print(f'K126 client refresh {MODE}: PASS (one refusal, one refresh, one effect)', flush=True)
    finally:
        try:
            os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
        except OSError:
            pass
        c.stop_all()
        if ok and not os.environ.get('K126_KEEP'):
            subprocess.run(['rm', '-rf', str(work)])
        else:
            print(f'kept {work}', flush=True)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
