#!/usr/bin/env python3
"""K42 owed cell: one shard's append cleanup held BUSY through the whole 20 s
budget on a healthy quorum. The unmount must fail closed: exit 1, rc=-13 in
the cleanup phase, the held shard and reason=append-open-by-other-session,
one refused shard, after about the budget; the data stays, and the cluster
serves a new mount.

The hold is tests/faults/efsd's EFS_FAULT_APPEND_HOLD_FILE with "cleanup N"
(certified BUSY, nothing proposed). Round 0 holds every shard only to learn a
shard the client's unmount visits for this file; the cell then holds only that
one. Needs FUSE and `make tests/faults/efsd`.

Usage: python3 tests/test_k42_busy_budget.py [--port-base N] [--keep]
"""
import argparse, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402

BUDGET_MS = 20000


def stop(c, node, name):
    """Append to one kept file, unmount; return (exit, revoke line fields, log)."""
    m = Mount(c, node, name)
    fd = os.open(m.path / 'kept', os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, f'{name}\n'.encode())
    finally:
        os.close(fd)
    subprocess.run(['fusermount3', '-u', str(m.path)], check=True)
    rc = m.p.wait(timeout=120)
    m.log.close()
    log = m.logp.read_text(errors='replace')
    rev = [l for l in log.splitlines() if 'session revoked at unmount' in l]
    return rc, dict(re.findall(r'(\w+)=(\S+)', rev[-1])) if rev else {}, log


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port-base', type=int, default=0)
    ap.add_argument('--keep', action='store_true')
    a = ap.parse_args()
    if not fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k42-busy-', dir=os.environ.get('TMPDIR')))
    hold = work / 'hold'
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_TEST_')}
    env['EFS_FAULT_APPEND_HOLD_FILE'] = str(hold)
    ids = [1, 2, 3]
    c = Cluster(work, 'c', ids, env, disc_port=a.port_base + 99 if a.port_base else 0)
    if a.port_base:
        for h in c.held:
            h.close()
        c.held = []
        c.ports = {i: a.port_base + i for i in ids}
    ok = False
    try:
        c.start(1)
        for i in ids[1:]:
            c.start(i, join=1)
        for i in ids:
            c.wait_log(i, r'(formed: 3 members|n=3 formed|membership revision \d+: 3 members)',
                       timeout=120, run=False)
        hold.write_text('cleanup')
        rc, f, log = stop(c, 1, 'find')
        assert rc != 0 and f.get('shard'), f'discovery round: exit={rc} {f}\n{log[-1500:]}'
        shard = f['shard']
        hold.write_text(f'cleanup {shard}')
        rc, f, log = stop(c, 2, 'cell')
        ms = int(f.get('cleanup_ms', 0))
        print(f'exit={rc} revoke_rc={f.get("rc")} phase={f.get("phase")} shard={f.get("shard")} held={shard} '
              f'reason={f.get("reason")} refused={f.get("refused")} unfinished={f.get("unfinished")} '
              f'cleanup_ms={ms} ms={f.get("ms")}', flush=True)
        assert rc == 1, f'exit {rc}'
        assert (f.get('rc'), f.get('phase'), f.get('shard'), f.get('reason'), f.get('refused')) == \
               ('-13', 'cleanup', shard, 'append-open-by-other-session', '1'), log[-1500:]
        assert BUDGET_MS - 1000 <= ms < BUDGET_MS + 10000, f'cleanup_ms {ms}'
        hold.unlink()
        m = Mount(c, 3, 'after')
        data = (m.path / 'kept').read_text()
        assert data == 'find\ncell\n', repr(data)
        rc, f, log = stop(c, 3, 'clean')
        assert rc == 0 and f.get('rc') == '0', f'after the hold: exit={rc} {f}'
        ok = True
    finally:
        c.stop_all()
        print('PASS' if ok else 'FAIL', flush=True)
        if a.keep or not ok:
            print(f'kept {work}', flush=True)
        else:
            shutil.rmtree(work, ignore_errors=True)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
