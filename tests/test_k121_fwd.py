#!/usr/bin/env python3
"""K121 forwarded-entry hole, closed by the guard (stage 3; it failed 3 of 3 before, see docs/status/2026-11/k121-late-truncate-20261111.md). Wired: exit 0 on RESULT B.
Review probe: the K121 check runs on a NON-leader member, which then forwards the entry to the leader.
Leaders on node 3; the truncate is held on node 3 before dispatch; leaders move to node 2; the held request is released:
node 3 (now a follower) runs the check (state unchanged: passes) and forwards the TRUNCATE entry to node 2, where the
forwarded submit is held. The caller's 8 s bound passes (error). The application overwrites 100000 bytes inside the file
and reads them back. The forwarded submit is released. RESULT A: the acknowledged overwrite is cut. RESULT B: it stands."""
import os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402
from test_k121_late_truncate import layout  # noqa: E402

root = Path(__file__).resolve().parents[1]


def consts(work):
    src = work / 'cst.c'
    src.write_text('#include <stdio.h>\n#include "efs/protocol.h"\n#include "efs/meta_cmd.h"\n'
                   'int main(void){printf("%u %u",(unsigned)EFS_MSG_RAFT_MKFS,(unsigned)EFS_MD_CMD_TRUNCATE);return 0;}\n')
    subprocess.run(['cc', '-std=gnu11', '-I' + str(root / 'include'), str(src), '-o', str(work / 'cst')], check=True)
    return subprocess.run([str(work / 'cst')], check=True, capture_output=True, text=True).stdout.split()


def main():
    work = Path(tempfile.mkdtemp(prefix='rv-fwd-', dir=os.environ['TMPDIR']))
    typ, off, mask = layout(work)
    mkfs, trunc = consts(work)
    hold3, fifo3, hold2, fifo2 = work / 'hold3', work / 'rel3', work / 'hold2', work / 'rel2'
    os.mkfifo(fifo3)
    os.mkfifo(fifo2)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env['EFS_RAFT_DBG'] = '1'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    res = None
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1,
                    extra_env={'EFS_FAULT_HOLD_REQUEST_FILE': str({2: hold2, 3: hold3}[i])} if i != 1 else None)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'mnt')
        d = m.path / 'd'
        d.mkdir()
        f = d / 'f'
        f.write_bytes(b'A' * 200000)
        assert f.stat().st_size == 200000
        hold3.write_text(f'{typ} {off} {mask} {fifo3}\n')
        r = {}

        def body():
            t0 = time.monotonic()
            try:
                os.truncate(f, 50000)
                r['value'] = 'ok'
            except OSError as e:
                r['error'] = repr(e)
            r['seconds'] = time.monotonic() - t0
        t = threading.Thread(target=body)
        t.start()
        c.wait_log(3, r'EFS_FAULT_HOLD_REQUEST_FILE holds type=')
        k.place_leaders(c, 2, groups=(0, 2), timeout=30)
        print('leaders moved to node 2 while the truncate is in flight on node 3', flush=True)
        hold2.write_text(f'{mkfs} 1 {trunc} {fifo2}\n')
        os.close(os.open(fifo3, os.O_WRONLY))
        c.wait_log(2, r'EFS_FAULT_HOLD_REQUEST_FILE holds type=')
        n3 = c.last_run(3)
        print(f"node 3 ran the check as a follower: refusal line: {bool(re.search(r'truncate refused', n3))}; "
              f"forwarded submit held on node 2", flush=True)
        t.join(timeout=120)
        assert not t.is_alive()
        print(f'truncate returned {r}', flush=True)
        # K510: a repaired client's second copy may apply the cut at about 8 s (order a: 50000 bytes); the old order
        # is the call's error with 200000 bytes. Either way the caller's overwrite is written after the call ended.
        if r.get('value') == 'ok':
            assert r['seconds'] < 20, r
            size0, o0, n0 = 50000, 10000, 20000
        else:
            assert 'error' in r, r
            size0, o0, n0 = 200000, 60000, 100000
        assert f.stat().st_size == size0
        with open(f, 'r+b') as h:
            h.seek(o0)
            h.write(b'Y' * n0)
            h.flush()
            os.fsync(h.fileno())
        want = b'A' * o0 + b'Y' * n0 + b'A' * (size0 - o0 - n0)
        chk = k.Mount(c, 1, 'chk')
        assert (chk.path / 'd' / 'f').read_bytes() == want
        print(f'after the call: {n0} bytes overwritten, fsync ok, read back whole through a fresh mount', flush=True)
        os.close(os.open(fifo2, os.O_WRONLY))
        c.wait_log(2, r'EFS_FAULT_HOLD_REQUEST_FILE dispatched type=')
        c.wait_log(2, r'applied truncate-lazy index=')
        m2 = k.Mount(c, 1, 'fresh')
        got = (m2.path / 'd' / 'f').read_bytes()
        applied = re.findall(r'applied truncate-lazy[^\n]*', c.last_run(2) + c.last_run(3))
        print(f'apply lines: {applied[-2:]}', flush=True)
        k.assert_replicas_identical(c)   # K136: the guarded applies read pins and decision rows of their own group only
        res = 'B' if got == want else 'A'
        print(f'after the forwarded entry was released: size {len(got)}, bytes equal: {got == want}', flush=True)
        print(f'K121 forwarded truncate: RESULT {res} ' + ('(late copy refused, overwrite stands)' if res == 'B' else '(acknowledged overwrite CUT by a truncate whose caller got an error)'), flush=True)
    finally:
        for ff in (fifo2, fifo3):
            try:
                os.close(os.open(ff, os.O_WRONLY | os.O_NONBLOCK))
            except OSError:
                pass
        c.stop_all()
        subprocess.run(['rm', '-rf', str(work)])
    return 0 if res == 'B' else 1


if __name__ == '__main__':
    sys.exit(main())
